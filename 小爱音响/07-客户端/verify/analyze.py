"""分析一次唤醒测试的结果。

方法：
  1. 录音/检测事件都在设备端同一单调时钟上；每次 DETECT 还额外记了设备墙钟 epoch。
  2. 测试前后各测一次「设备墙钟 - 电脑墙钟」偏移，取线性插值，把 DETECT 换算到电脑时间轴。
  3. 于是每轮播放都能直接对上「播放后 0~2.5 秒内有没有一次检测」，不靠录音里猜语音段。
  4. 录音只用来量化这一次的声音有多大（峰值 RMS、相对本底的 SNR），不参与判定。

这样延迟就是真实的「开口 → 唤醒」时间（唤醒词本身约 1.3 秒）。

用法:
    python analyze.py data/20261123-201500-near/session.wav data/20261123-201500-near/session.csv
"""

import argparse
import json
import math
import os
import struct
import sys
import wave

FRAME_MS = 25
HOP_MS = 10
HIT_WINDOW_MS = (0, 2500)
PRE_ROLL_MS = 500


# ----------------------------------------------------------------- 基础读取

def read_wav(path):
    with wave.open(path, "rb") as w:
        sr = w.getframerate()
        nch = w.getnchannels()
        width = w.getsampwidth()
        raw = w.readframes(w.getnframes())
    if width != 2:
        raise SystemExit(f"只支持 16bit PCM，当前 {width * 8}bit")
    n = len(raw) // 2
    samples = struct.unpack("<%dh" % n, raw[:n * 2])
    if nch == 2:
        samples = samples[::2]
    return samples, sr


def parse_csv(path):
    """返回 [(t_ms, kind, detail)]，detail 是 'k=v k=v' 形式。"""
    events = []
    with open(path, "r", encoding="utf-8", errors="ignore") as f:
        for line in f:
            parts = line.rstrip("\n").split("\t")
            if len(parts) < 3:
                continue
            try:
                t = int(parts[0])
            except ValueError:
                continue
            events.append((t, parts[1], parts[2]))
    return events


def kv(detail):
    out = {}
    for token in detail.split():
        if "=" in token:
            k, v = token.split("=", 1)
            out[k] = v
    return out


def load_manifest(dirname):
    p = os.path.join(dirname, "manifest.json")
    if not os.path.exists(p):
        return None
    with open(p, encoding="utf-8") as f:
        return json.load(f)


def db(x):
    return 20.0 * math.log10(x) if x > 0 else -120.0


# ----------------------------------------------------------------- 声音强度

def window_peak_rms(samples, sr, start_ms, end_ms):
    """取某段时间窗内的峰值帧 RMS。"""
    win = int(sr * FRAME_MS / 1000)
    hop = int(sr * HOP_MS / 1000)
    a = max(0, int(start_ms / 1000 * sr))
    b = min(len(samples), int(end_ms / 1000 * sr))
    best = 0.0
    for i in range(a, max(a + 1, b - win), hop):
        block = samples[i:i + win]
        if not block:
            continue
        acc = 0
        for v in block:
            acc += v * v
        r = (acc / len(block)) ** 0.5
        if r > best:
            best = r
    return best


def noise_floor(samples, sr):
    """本底噪声：取全段帧 RMS 的 20 分位。"""
    win = int(sr * FRAME_MS / 1000)
    hop = int(sr * HOP_MS / 1000) * 4      # 本底估算不需要 10ms 精度
    vals = []
    for i in range(0, max(1, len(samples) - win), hop):
        block = samples[i:i + win]
        if not block:
            continue
        acc = 0
        for v in block:
            acc += v * v
        vals.append((acc / len(block)) ** 0.5)
    if not vals:
        return 0.0
    vals.sort()
    return vals[max(0, int(len(vals) * 0.20))]


def find_onsets(samples, sr, floor, refractory_ms=1800):
    """扫出整段录音里所有「开始有声」的时刻，返回 [(毫秒, 峰值RMS)]。

    同一次发声只保留一个起点（默认 1.8 秒内不重复），这样一句话不会被拆成几个。
    """
    win = int(sr * FRAME_MS / 1000)
    hop = int(sr * HOP_MS / 1000)
    thr_hi = max(floor * 3.0, 60.0)
    thr_lo = max(floor * 1.8, 35.0)
    frames = []
    for i in range(0, max(1, len(samples) - win), hop):
        block = samples[i:i + win]
        if not block:
            continue
        acc = 0
        for v in block:
            acc += v * v
        frames.append((i / float(sr) * 1000.0, (acc / len(block)) ** 0.5))

    out = []
    last = -1e9
    for j, (t, r) in enumerate(frames):
        if r < thr_hi or t - last < refractory_ms:
            continue
        tail = frames[j:j + 12]
        if not all(fr[1] >= thr_lo for fr in tail):
            continue
        peak = max((fr[1] for fr in frames[j:j + 150]), default=r)
        out.append((t, peak))
        last = t
    return out


def nearest_onset(onsets, center_ms, tol_ms=1500.0):
    """取离预期位置最近的那个起点——比「取最响的」稳，因为响度会被隔壁的尾巴干扰。"""
    if center_ms is None:
        return None, 0.0
    best = None
    for t, p in onsets:
        dist = abs(t - center_ms)
        if dist <= tol_ms and (best is None or dist < best[0]):
            best = (dist, t, p)
    return (best[1], best[2]) if best else (None, 0.0)


# ----------------------------------------------------------------- 主分析

def analyze(wav_path, csv_path, manifest_path=None, anchor="auto"):
    """anchor:
        auto     — 安静环境用录音里的真实起点（延迟更准），有干扰时用播放时间
        onset    — 强制用录音起点
        expected — 强制用「播放时间 + 校正偏差」，适合噪音档（录音里分不清哪段是唤醒词）
    """
    session_dir = os.path.dirname(os.path.abspath(wav_path))
    manifest = None
    if manifest_path and os.path.exists(manifest_path):
        with open(manifest_path, encoding="utf-8") as f:
            manifest = json.load(f)
    else:
        manifest = load_manifest(session_dir)
    if manifest is None:
        raise SystemExit(
            "缺少 manifest.json（播放清单和时钟偏移都在里面）。"
            "用 run_trials.py 跑测试会自动生成。")
    # manifest 里可以指定判定锚点（恢复出来的会话就是这么标定的）
    if anchor == "auto" and manifest.get("anchor"):
        anchor = manifest["anchor"]

    events = parse_csv(csv_path)

    start_epoch = None
    capture_t = None
    for t, kind, detail in events:
        d = kv(detail)
        if kind == "START" and "epoch" in d:
            start_epoch = int(d["epoch"])
        if kind == "CAPTURE_START" and capture_t is None:
            capture_t = t

    dets = []
    for t, kind, detail in events:
        if kind == "DETECT":
            d = kv(detail)
            dets.append({
                "t_dev_ms": t,
                "epoch_ms": int(d.get("epoch", 0)),
                "kw": d.get("kw", ""),
                "rms": int(d.get("rms", 0)),
            })
    dets.sort(key=lambda x: x["t_dev_ms"])

    rtf = []
    for t, kind, detail in events:
        if kind == "PERF" and "rtf=" in detail:
            try:
                rtf.append(float(detail.split("rtf=")[1].split()[0]))
            except (IndexError, ValueError):
                pass

    samples, sr = read_wav(wav_path)
    floor = noise_floor(samples, sr)

    # 时钟：用测试前后的两次偏移做线性插值，只用来给「声音起点」一个搜索中心
    off0 = manifest.get("clock_offset_ms_start")
    off1 = manifest.get("clock_offset_ms_end")
    pc0_ms = manifest.get("pc_epoch_ms_start", 0)
    pc1_ms = manifest.get("pc_epoch_ms_end", 0)

    def pc_epoch_to_wav(epoch_pc_ms):
        if off0 is None or start_epoch is None or capture_t is None:
            return None
        if off1 is None or pc1_ms <= pc0_ms:
            off = off0
        else:
            frac = (epoch_pc_ms - pc0_ms) / float(pc1_ms - pc0_ms)
            off = off0 + (off1 - off0) * min(1.0, max(0.0, frac))
        return (epoch_pc_ms + off) - start_epoch - capture_t

    # 检测事件换算到录音时间轴；之后所有判定都在设备自己的时钟上做
    for det in dets:
        det["wav_ms"] = det["t_dev_ms"] - (capture_t or 0) if capture_t is not None else None

    onsets = find_onsets(samples, sr, floor)
    trials_detail = manifest.get("trials_detail", [])
    expected_list = [pc_epoch_to_wav(tr["pc_epoch_ms"]) if "pc_epoch_ms" in tr else None
                     for tr in trials_detail]

    # 第一遍粗配，估出固定的系统性偏差（Windows 播放器启动 + 时钟偏移残差）
    deltas = []
    for e in expected_list:
        if e is None:
            continue
        t, _ = nearest_onset(onsets, e)
        if t is not None:
            deltas.append(t - e)
    deltas.sort()
    bias = deltas[len(deltas) // 2] if deltas else 0.0

    trials = []
    used = set()
    noisy = bool(manifest.get("device_noise") or manifest.get("noise"))
    use_expected = (anchor == "expected") or (anchor == "auto" and noisy)
    for tr, expected in zip(trials_detail, expected_list):
        clip = os.path.splitext(tr["clip"])[0]
        center = (expected + bias) if expected is not None else None
        onset_ms, peak = nearest_onset(onsets, center)
        if use_expected:
            # 有干扰时录音里的起点是靠不住的（故事本身也在说话），
            # 直接用播放时间定位，误差只剩时钟偏移的残差。
            ref = center
            peak = window_peak_rms(samples, sr, ref, ref + 2500) if ref is not None else 0.0
            onset_ms = ref
        else:
            ref = onset_ms if onset_ms is not None else center

        hit = None
        if ref is not None:
            lo = ref + HIT_WINDOW_MS[0] - PRE_ROLL_MS
            hi = ref + HIT_WINDOW_MS[1]
            for idx, det in enumerate(dets):
                if idx in used or det["wav_ms"] is None:
                    continue
                if lo <= det["wav_ms"] <= hi:
                    hit = (det, det["wav_ms"])
                    used.add(idx)
                    break

        if not peak and ref is not None:
            peak = window_peak_rms(samples, sr, ref, ref + 2500)
            onset_ms = ref

        trials.append({
            "n": tr["n"],
            "clip": clip,
            "anchor": "expected" if use_expected else "onset",
            "onset_found": onset_ms is not None,
            "expected_ms": round(expected, 1) if expected is not None else None,
            "onset_ms": round(onset_ms, 1) if onset_ms is not None else None,
            "onset_delta_ms": (round(onset_ms - expected, 1)
                               if (onset_ms is not None and expected is not None) else None),
            "hit": hit is not None,
            "latency_ms": round(hit[1] - onset_ms, 1) if (hit and onset_ms is not None) else None,
            "kw": hit[0]["kw"] if hit else None,
            "level_peak_rms": round(peak, 1),
            "snr_db": round(db(peak / floor), 1) if floor else None,
        })

    unmatched = [d for i, d in enumerate(dets) if i not in used]
    hits = sum(1 for t in trials if t["hit"])
    total = len(trials)
    lat = [t["latency_ms"] for t in trials if t["latency_ms"] is not None]

    per_clip = {}
    for t in trials:
        d = per_clip.setdefault(t["clip"], {"n": 0, "hit": 0})
        d["n"] += 1
        d["hit"] += 1 if t["hit"] else 0
    for d in per_clip.values():
        d["rate"] = round(d["hit"] / d["n"], 3)

    lv = [t["level_peak_rms"] for t in trials if t["level_peak_rms"]]
    sn = [t["snr_db"] for t in trials if t["snr_db"] is not None]

    return {
        "wav": os.path.basename(wav_path),
        "csv": os.path.basename(csv_path),
        "condition": manifest.get("condition"),
        "audio_sec": round(len(samples) / float(sr), 2),
        "noise_floor_rms": round(floor, 2),
        "onsets_found": len(onsets),
        "sync_bias_ms": round(bias, 1),
        "level_mean_rms": round(sum(lv) / len(lv), 1) if lv else None,
        "snr_mean_db": round(sum(sn) / len(sn), 1) if sn else None,
        "trials": total,
        "hits": hits,
        "rate": round(hits / total, 4) if total else 0.0,
        "misses": [t["clip"] for t in trials if not t["hit"]],
        "false_detects": len(unmatched),
        "false_detail": unmatched,
        "latency_mean_ms": round(sum(lat) / len(lat), 1) if lat else None,
        "latency_min_ms": min(lat) if lat else None,
        "latency_max_ms": max(lat) if lat else None,
        "rtf_mean": round(sum(rtf) / len(rtf), 3) if rtf else None,
        "rtf_min": min(rtf) if rtf else None,
        "per_clip": per_clip,
        "trial_detail": trials,
    }


def report(wav_path, csv_path, title="", manifest_path=None, anchor="auto"):
    if not os.path.exists(wav_path):
        raise FileNotFoundError(wav_path)
    if not os.path.exists(csv_path):
        raise FileNotFoundError(csv_path)
    r = analyze(wav_path, csv_path, manifest_path, anchor)

    print("\n" + "=" * 68)
    if title:
        print(f"  {title}")
    else:
        print(f"  {r['condition']}")
    print("-" * 68)
    print(f"  试次        : {r['trials']}")
    print(f"  唤醒成功    : {r['hits']} / {r['trials']}   →   唤醒率 {r['rate'] * 100:.1f}%")
    if r["latency_mean_ms"] is not None:
        print(f"  唤醒延迟    : 平均 {r['latency_mean_ms']} ms"
              f"（{r['latency_min_ms']} ~ {r['latency_max_ms']}）")
    print(f"  误唤醒      : {r['false_detects']} 次")
    print(f"  设备侧电平  : 本底 RMS {r['noise_floor_rms']}"
          + (f"，语音峰值均值 {r['level_mean_rms']}" if r["level_mean_rms"] else "")
          + (f"，SNR≈{r['snr_mean_db']} dB" if r["snr_mean_db"] is not None else ""))
    if r["rtf_mean"] is not None:
        print(f"  实时率      : 平均 {r['rtf_mean']}，最低 {r['rtf_min']}（>1 表示跟不上）")
    if r["per_clip"]:
        print("  分音色      : " + "   ".join(
            f"{c} {v['hit']}/{v['n']}" for c, v in sorted(r["per_clip"].items())))
    deltas = [abs(t["onset_delta_ms"] - r["sync_bias_ms"]) for t in r["trial_detail"]
              if t.get("onset_delta_ms") is not None]
    if deltas:
        worst = max(deltas)
        flag = "  ← 偏大，可能有个别片段没对准" if worst > 500 else ""
        print(f"  起点对齐    : 校正后最大残差 {worst:.0f} ms"
              f"（检出 {r['onsets_found']} 个发声段 / {r['trials']} 次播放）{flag}")
    if r["misses"]:
        print("  漏检        : " + ", ".join(r["misses"]))
    print("=" * 68)

    out = os.path.join(os.path.dirname(wav_path), "report.json")
    with open(out, "w", encoding="utf-8") as f:
        json.dump(r, f, ensure_ascii=False, indent=2)
    print(f"  明细: {out}\n")
    return r


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("wav")
    ap.add_argument("csv")
    ap.add_argument("--title", default="")
    args = ap.parse_args()
    report(args.wav, args.csv, args.title)
    return 0


if __name__ == "__main__":
    sys.exit(main())
