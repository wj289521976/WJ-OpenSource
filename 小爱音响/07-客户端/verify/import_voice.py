"""把真人录音导成测试素材。

不管来源是什么格式（微信 AMR / SILK、手机 m4a、录音笔 mp3、设备端 WAV），
统一转成 16 kHz 单声道，按能量切成一句一句，挑出像唤醒词长度的片段，
再做响度归一化，直接能当 run_trials.py 的播放素材或 eval_offline.py 的离线素材。

用法:
    # 整段录音（里面说了很多遍）
    python import_voice.py --input "D:\微信语音.amr" --prefix real-child

    # 已经是一句一个文件
    python import_voice.py --input "D:\录音目录" --prefix real-child --no-split

    # 直接拿设备端会话录音（App 自己录的，同麦克风同声学路径，最推荐）
    python import_voice.py --input "data/xxx/session.wav" --prefix real-child
"""

import argparse
import glob
import math
import os
import subprocess
import sys
import tempfile
import wave

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
CLIP_DIR = os.path.join(HERE, "clips")

TARGET_RATE = 16000
TARGET_RMS = 2200          # 与 gen_clips.py 保持一致，保证播放响度可比
PEAK_LIMIT = 30000
LEAD_MS, TAIL_MS = 200, 400

MIN_DUR, MAX_DUR = 0.40, 3.00
FRAME_MS, HOP_MS = 25, 10
MERGE_GAP_MS = 250


def ffmpeg_exe():
    import imageio_ffmpeg
    return imageio_ffmpeg.get_ffmpeg_exe()


def to_wav16k(src, dst):
    """任何格式 → 16k 单声道 16bit WAV。"""
    cmd = [ffmpeg_exe(), "-y", "-loglevel", "error",
           "-i", src, "-ac", "1", "-ar", str(TARGET_RATE),
           "-c:a", "pcm_s16le", dst]
    r = subprocess.run(cmd, capture_output=True)
    if r.returncode != 0:
        raise RuntimeError(r.stderr.decode("utf-8", "ignore")[:500])
    return dst


def load(path):
    with wave.open(path, "rb") as w:
        sr = w.getframerate()
        raw = w.readframes(w.getnframes())
    return np.frombuffer(raw, dtype="<i2"), sr


def segment(samples, sr):
    """按能量切句，返回 [(起始样本, 结束样本)]。"""
    win = int(sr * FRAME_MS / 1000)
    hop = int(sr * HOP_MS / 1000)
    n = len(samples)
    frames = []
    for i in range(0, max(1, n - win), hop):
        block = samples[i:i + win].astype(np.float64)
        frames.append((i, math.sqrt((block ** 2).mean())))
    if not frames:
        return []

    vals = sorted(f[1] for f in frames)
    floor = vals[max(0, int(len(vals) * 0.20))]
    thr_hi = max(floor * 3.0, 60.0)
    thr_lo = max(floor * 1.8, 35.0)

    segs, cur = [], None
    gap = MERGE_GAP_MS / 1000.0 * sr
    for i, r in frames:
        if cur is None:
            if r >= thr_hi:
                cur = [i, i + win]
        else:
            if r >= thr_lo:
                cur[1] = i + win
            elif i - cur[1] > gap:
                segs.append(cur)
                cur = None
    if cur is not None:
        segs.append(cur)

    out = []
    for a, b in segs:
        dur = (b - a) / sr
        if MIN_DUR <= dur <= MAX_DUR:
            out.append((a, b))
    return out


def normalize(pcm):
    a = pcm.astype(np.float64)
    if len(a) == 0:
        return pcm
    peak = np.abs(a).max() or 1.0
    gate = peak * 0.06
    idx = np.nonzero(np.abs(a) > gate)[0]
    if len(idx):
        a = a[idx[0]:idx[-1] + 1]
    rms = math.sqrt((a ** 2).mean()) or 1.0
    out = np.clip(a * (TARGET_RMS / rms), -PEAK_LIMIT, PEAK_LIMIT)
    return out.astype(np.int16)


def write_clip(path, pcm, sr):
    lead = np.zeros(int(sr * LEAD_MS / 1000), dtype=np.int16)
    tail = np.zeros(int(sr * TAIL_MS / 1000), dtype=np.int16)
    data = np.concatenate([lead, pcm, tail])
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with wave.open(path, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(sr)
        w.writeframes(data.tobytes())
    return len(data) / sr


def level_str(pcm):
    rms = math.sqrt((pcm.astype(np.float64) ** 2).mean()) or 1
    peak = np.abs(pcm).max() or 1
    return f"{20*math.log10(rms/32768):6.1f} dBFS / 峰值 {20*math.log10(peak/32768):6.1f}"


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--input", required=True, help="音频文件，或包含多个音频的目录")
    ap.add_argument("--prefix", required=True, help="输出文件名前缀，如 real-child")
    ap.add_argument("--no-split", action="store_true", help="每个输入文件就是一句，不切分")
    ap.add_argument("--max", type=int, default=30, help="最多导出几段")
    args = ap.parse_args()

    src = args.input
    if os.path.isdir(src):
        files = []
        for ext in ("*.amr", "*.silk", "*.wav", "*.mp3", "*.m4a", "*.aac", "*.ogg", "*.opus", "*.mp4"):
            files += glob.glob(os.path.join(src, ext))
        files.sort()
    else:
        files = [src]
    if not files:
        raise SystemExit(f"{src} 里没找到音频文件")

    print(f"输入 {len(files)} 个文件，转 16 kHz 单声道…")
    tmpdir = tempfile.mkdtemp(prefix="xcvoice_")
    made = 0
    for fi, f in enumerate(files, 1):
        if made >= args.max:
            break
        wav = os.path.join(tmpdir, f"in{fi}.wav")
        try:
            to_wav16k(f, wav)
        except RuntimeError as e:
            print(f"[失败] {os.path.basename(f)}: {e}")
            continue

        samples, sr = load(wav)
        spans = [(0, len(samples))] if args.no_split else segment(samples, sr)
        if not spans:
            print(f"[跳过] {os.path.basename(f)}: 没切出 0.4~3 秒的语音段")
            continue
        for a, b in spans:
            if made >= args.max:
                break
            made += 1
            pcm = normalize(samples[a:b])
            out = os.path.join(CLIP_DIR, f"{args.prefix}{made:02d}.wav")
            dur = write_clip(out, pcm, sr)
            print(f"  [{made:02d}] {os.path.basename(out):22s} {dur:4.2f}s  "
                  f"{level_str(pcm)}")

    print(f"\n共导出 {made} 段到 {CLIP_DIR}")
    if made:
        print("下一步：")
        print(f"  离线测模型泛化：python eval_offline.py --session data/<会话> "
              f"--keywords ... （或直接用 sweep.py 换素材目录）")
        print(f"  物理播放测试：  python run_trials.py --condition quiet-near "
              f"--clips {args.prefix}01,{args.prefix}02,... --trials 20")
    return 0 if made else 1


if __name__ == "__main__":
    sys.exit(main())
