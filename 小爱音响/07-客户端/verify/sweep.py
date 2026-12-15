"""参数/模型扫描：同一段录音，换不同配置复算，横向比较唤醒率和误唤醒。

用法:
    python sweep.py --session data/20261123-203253-quiet-near-vc
    python sweep.py --session data/... --thresholds 0.25,0.15,0.10 --scores 1.5,1.0
    python sweep.py --session data/... --models wenetspeech,zh-en

只写 offline-*.csv 到会话目录，报告直接打印，不覆盖会话原有的 report.json。
"""

import argparse
import os
import sys

import analyze
import eval_offline as eo

HERE = os.path.dirname(os.path.abspath(__file__))
MODELS = os.path.abspath(os.path.join(HERE, "..", "models"))
KEYWORDS = os.path.abspath(os.path.join(HERE, "..", "device-files", "keywords.txt"))

ALIAS = {
    "wenetspeech": "sherpa-onnx-kws-zipformer-wenetspeech-3.3M-2024-01-01-mobile",
    "zh-en": "sherpa-onnx-kws-zipformer-zh-en-3M-2025-12-20",
}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--session", required=True)
    ap.add_argument("--models", default="wenetspeech")
    ap.add_argument("--thresholds", default="0.25")
    ap.add_argument("--scores", default="1.5")
    ap.add_argument("--blanks", default="2")
    ap.add_argument("--keywords", default=KEYWORDS)
    ap.add_argument("--anchor", default="auto")
    args = ap.parse_args()

    wav = os.path.join(args.session, "session.wav")
    samples, sr = eo.read_wav(wav)
    if sr != 16000:
        raise SystemExit(f"采样率 {sr}，需要 16k")

    models = [m.strip() for m in args.models.split(",") if m.strip()]
    thrs = [float(x) for x in args.thresholds.split(",") if x.strip()]
    scores = [float(x) for x in args.scores.split(",") if x.strip()]
    blanks = [int(x) for x in args.blanks.split(",") if x.strip()]

    print(f"会话: {os.path.basename(args.session)}   音频 {len(samples)/16000:.1f}s")
    print(f"{'模型':<14}{'score':>7}{'thr':>7}{'bk':>4}   {'唤醒率':>7}{'命中':>8}"
          f"{'误唤醒':>7}{'延迟ms':>8}   分音色")
    print("-" * 118)

    rows = []
    for m in models:
        mdir = os.path.join(MODELS, ALIAS.get(m, m))
        if not os.path.isdir(mdir):
            print(f"跳过 {m}: 模型目录不存在 {mdir}")
            continue
        for sc in scores:
            for th in thrs:
                for bk in blanks:
                    dets = eo.spot(samples, mdir, args.keywords, sc, th, bk)
                    tag = f"{os.path.basename(mdir)[-12:]}-s{sc}-t{th}-b{bk}"
                    csv = eo.write_csv(args.session, dets, tag)
                    r = analyze.analyze(wav, csv, anchor=args.anchor)
                    per = "  ".join(f"{c}:{v['hit']}/{v['n']}"
                                    for c, v in sorted(r["per_clip"].items()))
                    print(f"{m:<14}{sc:>7.2f}{th:>7.2f}{bk:>4d}   "
                          f"{r['rate']*100:>6.1f}%{r['hits']:>4}/{r['trials']:<3}"
                          f"{r['false_detects']:>7}{(r['latency_mean_ms'] or 0):>8.0f}   {per}")
                    rows.append({**r, "model": m, "score": sc, "threshold": th, "blanks": bk,
                                 "tag": tag})

    if rows:
        best = max(rows, key=lambda x: (x["rate"], -x["false_detects"]))
        print("-" * 118)
        print(f"最佳: {best['model']} score={best['score']} thr={best['threshold']} "
              f"blanks={best['blanks']} → {best['rate']*100:.1f}%, "
              f"误唤醒 {best['false_detects']}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
