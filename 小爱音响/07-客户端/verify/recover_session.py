"""事后恢复：把设备上一次测试的录音和事件拉回来，并重建试次信息再分析。

用于 run_trials.py 中途出错、manifest.json 没写成的情况（例如远场测试拔线后
脚本没等到插回线就退出）。设备上 CSV/WAV 是完整的，只要知道播放节奏就能复原判定。

因为当时没记下每轮播放的电脑时间戳，这里改用「设备内时间」推算：
客户端就绪后固定等 1.2 秒才开始第一次播放，之后每 interval 毫秒一次。
这点误差在分析阶段会被 analyze.py 的中位数校正吃掉。

用法:
    python recover_session.py --session data/20261123-204210-far2m-vc --trials 30
"""

import argparse
import json
import os
import sys

import analyze
import run_trials as rt


def estimate_offset(onsets, trials, interval_ms, duration_ms):
    """用「每 interval 一次」的梳状栅格去对齐录音里的发声起点，估出第一次播放的时刻。

    只拿比较响的起点当参照，避免被空调、风扇这类周期噪声带偏。
    """
    if not onsets:
        return None, 0
    peaks = sorted(p for _, p in onsets)
    strong_cut = peaks[len(peaks) // 2] if peaks else 0.0
    strong = [t for t, p in onsets if p >= strong_cut * 0.8]
    span = trials * interval_ms
    best = (0, None)
    for off in range(0, max(1, int(duration_ms) - span), 50):
        cnt = 0
        for i in range(trials):
            g = off + i * interval_ms
            if any(abs(t - g) <= 400 for t in strong):
                cnt += 1
        if cnt > best[0] or (cnt == best[0] and best[1] is None):
            best = (cnt, off)
    return best[1], best[0]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--session", required=True)
    ap.add_argument("--trials", type=int, required=True)
    ap.add_argument("--interval-ms", type=int, default=5000)
    ap.add_argument("--start-offset-ms", type=int, default=None,
                    help="就绪后到第一次播放的等待时间；不给就自动估计")
    ap.add_argument("--condition", default=None)
    ap.add_argument("--src", default="vc", choices=["mic", "vr", "vc"])
    ap.add_argument("--anchor", default="expected")
    ap.add_argument("--clips", default=None)
    args = ap.parse_args()

    rt.ensure_device()
    session = os.path.abspath(args.session)
    os.makedirs(session, exist_ok=True)
    base_name = os.path.basename(session)
    stamp = base_name[:15] if "-" in base_name[:15] else None
    csv_name, wav_name = rt.pull_results(session, stamp)
    print(f"已拉回: {csv_name} / {wav_name}")

    csv_path = os.path.join(session, "session.csv")
    events = analyze.parse_csv(csv_path)
    start_epoch = capture_t = None
    for t, kind, detail in events:
        d = analyze.kv(detail)
        if kind == "START" and "epoch" in d:
            start_epoch = int(d["epoch"])
        if kind == "CAPTURE_START" and capture_t is None:
            capture_t = t
    if start_epoch is None or capture_t is None:
        raise SystemExit("CSV 里缺少 START / CAPTURE_START，无法复原")

    if args.clips:
        cycle = [c.strip() for c in args.clips.split(",") if c.strip()]
    else:
        cycle = sorted(os.path.splitext(f)[0]
                       for f in os.listdir(os.path.join(os.path.dirname(__file__), "clips"))
                       if f.endswith(".wav"))

    wav_path = os.path.join(session, "session.wav")
    start_offset = args.start_offset_ms
    if start_offset is None:
        samples, sr = analyze.read_wav(wav_path)
        onsets = analyze.find_onsets(samples, sr, analyze.noise_floor(samples, sr))
        start_offset, matched = estimate_offset(
            onsets, args.trials, args.interval_ms, len(samples) / sr * 1000.0)
        if start_offset is None:
            raise SystemExit("自动对齐失败，请用 --start-offset-ms 手动指定")
        print(f"自动对齐：首次播放约在录音 {start_offset / 1000:.2f}s 处"
              f"（{matched}/{args.trials} 个栅格点命中发声段）")

    base = start_epoch + capture_t + start_offset
    manifest = {
        "condition": args.condition or os.path.basename(session),
        "src": args.src,
        "trials": args.trials,
        "interval": args.interval_ms / 1000.0,
        "recovered": True,
        "anchor": args.anchor,
        "device_noise": None,
        "noise": None,
        "clock_offset_ms_start": 0,
        "clock_offset_ms_end": 0,
        "pc_epoch_ms_start": 0,
        "pc_epoch_ms_end": 1,
        "clip_pool": cycle,
        "play_order": [f"{cycle[i % len(cycle)]}.wav" for i in range(args.trials)],
        "trials_detail": [
            {"n": i + 1,
             "clip": f"{cycle[i % len(cycle)]}.wav",
             "pc_t": round(i * args.interval_ms / 1000.0, 3),
             "pc_epoch_ms": base + i * args.interval_ms}
            for i in range(args.trials)
        ],
    }
    with open(os.path.join(session, "manifest.json"), "w", encoding="utf-8") as f:
        json.dump(manifest, f, ensure_ascii=False, indent=2)

    print(f"试次已复原（{args.trials} 次，起点偏移 {start_offset}ms，判定锚点 {args.anchor}）\n")
    analyze.report(os.path.join(session, "session.wav"), csv_path,
                   title=f"{manifest['condition']} (恢复)", anchor=args.anchor)
    return 0


if __name__ == "__main__":
    sys.exit(main())
