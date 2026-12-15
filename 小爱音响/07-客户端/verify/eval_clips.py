"""对一批录音素材逐个跑 KWS，看模型「认不认这个声音」。

和 run_trials.py 的区别：
  - run_trials 测的是「整条声学链路」（扬声器 → 房间 → 麦克风 → AEC → KWS）
  - 这个脚本测的是「模型对音色的泛化」：音频直接喂进去，不经过任何播放和采集

所以要回答「真人儿童的声音模型认不认」这种问题，用这个脚本最干净：
把孩子的录音切成一句一个文件，直接喂进去，看每一句有没有被认出来。

用法:
    python eval_clips.py --clips "real-kid*"
    python eval_clips.py --clips xiaoxiao,yunxi,child-xiaoyi
    python eval_clips.py --clips "real-kid*" --threshold 0.15 --score 1.0
"""

import argparse
import glob
import os
import sys

import eval_offline as eo

HERE = os.path.dirname(os.path.abspath(__file__))
MODELS = os.path.abspath(os.path.join(HERE, "..", "models"))
CLIP_DIR = os.path.join(HERE, "clips")
KEYWORDS = os.path.abspath(os.path.join(HERE, "..", "device-files", "keywords.txt"))

DEFAULT_MODEL = os.path.join(
    MODELS, "sherpa-onnx-kws-zipformer-wenetspeech-3.3M-2024-01-01-mobile")


def resolve(spec):
    """支持逗号列表、通配符、目录名。"""
    names = []
    for part in spec.split(","):
        part = part.strip()
        if not part:
            continue
        p = os.path.join(CLIP_DIR, part if part.endswith(".wav") else part + ".wav")
        if os.path.exists(p):
            names.append(p)
            continue
        hits = sorted(glob.glob(os.path.join(CLIP_DIR, part + "*.wav")))
        names.extend(hits)
    # 去重保序
    seen, out = set(), []
    for n in names:
        if n not in seen:
            seen.add(n)
            out.append(n)
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--clips", required=True, help="逗号列表或通配，如 \"real-kid*\"")
    ap.add_argument("--model-dir", default=DEFAULT_MODEL)
    ap.add_argument("--keywords", default=KEYWORDS)
    ap.add_argument("--score", type=float, default=1.5)
    ap.add_argument("--threshold", type=float, default=0.25)
    ap.add_argument("--blanks", type=int, default=2)
    ap.add_argument("--cooldown-ms", type=int, default=0,
                    help="单句检测不需要冷却，默认 0")
    args = ap.parse_args()

    files = resolve(args.clips)
    if not files:
        raise SystemExit(f"没找到素材: {args.clips}")

    model_dir = os.path.abspath(args.model_dir)
    print(f"模型: {os.path.basename(model_dir)}")
    print(f"参数: score={args.score} threshold={args.threshold} blanks={args.blanks}")
    print(f"关键词: {args.keywords}\n")
    print(f"{'素材':<24}{'时长':>7}{'峰值dBFS':>10}   结果")
    print("-" * 70)

    hits = 0
    total = 0
    import math
    import numpy as np
    for f in files:
        samples, sr = eo.read_wav(f)
        if sr != 16000:
            print(f"{os.path.basename(f):<24}  跳过（{sr} Hz，需要 16k）")
            continue
        total += 1
        peak = float(np.abs(samples).max()) or 1e-9
        # 句尾补 1 秒静音：真机上是连续音频，模型要靠后面的静音才吐出关键词；
        # 这里如果让音频在词尾就断掉，会人为制造漏检。
        padded = np.concatenate([samples, np.zeros(16000, dtype=np.float32)])
        dets = eo.spot(padded, model_dir, os.path.abspath(args.keywords),
                       args.score, args.threshold, args.blanks,
                       cooldown_ms=args.cooldown_ms or 10000)
        ok = bool(dets) and dets[0][0] <= (len(samples) / 16.0 + 1000)
        hits += 1 if ok else 0
        tag = f"✅ 命中 @{dets[0][0]} ms" if ok else "❌ 未命中"
        print(f"{os.path.splitext(os.path.basename(f))[0]:<24}"
              f"{len(samples)/sr:>6.2f}s{20*math.log10(peak):>9.1f}   {tag}")

    if total:
        print("-" * 70)
        print(f"命中 {hits}/{total}   →   {hits/total*100:.1f}%")
    return 0


if __name__ == "__main__":
    sys.exit(main())
