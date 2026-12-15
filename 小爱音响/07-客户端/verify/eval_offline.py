"""在电脑上离线复算一段已录好的测试音频。

好处：同一段真实录音可以反复喂给不同模型 / 不同阈值参数，不用再做物理实验。
它刻意模拟设备端的行为：100 毫秒一块喂进去、命中后 reset 并冷却 2.5 秒，
这样得到的检测时间轴和设备端 CSV 完全同构，可以直接交给 analyze.py 判定。

用法:
    python eval_offline.py --session data/20261123-201102-near-baseline --tag int8-default
    python eval_offline.py --session data/... --model-dir models/xxx --threshold 0.15 \
        --score 1.0 --blanks 2 --tag t015
"""

import argparse
import json
import os
import struct
import sys
import wave

import numpy as np
import sherpa_onnx

HERE = os.path.dirname(os.path.abspath(__file__))
MODELS = os.path.abspath(os.path.join(HERE, "..", "models"))
CHUNK_MS = 100
COOLDOWN_MS = 2500


def pick(model_dir, base):
    int8 = os.path.join(model_dir, base.replace(".onnx", ".int8.onnx"))
    fp32 = os.path.join(model_dir, base)
    if os.path.exists(int8):
        return int8
    if os.path.exists(fp32):
        return fp32
    raise SystemExit(f"模型目录里找不到 {base}: {model_dir}")


def read_wav(path):
    with wave.open(path, "rb") as w:
        sr = w.getframerate()
        raw = w.readframes(w.getnframes())
    n = len(raw) // 2
    samples = np.frombuffer(raw[:n * 2], dtype="<i2").astype(np.float32) / 32768.0
    return samples, sr


def model_paths(model_dir):
    zh_en = "zh-en-3M" in model_dir
    base = ("epoch-13-avg-2-chunk-16-left-64" if zh_en
            else "epoch-12-avg-2-chunk-16-left-64")
    return (pick(model_dir, f"encoder-{base}.onnx"),
            pick(model_dir, f"decoder-{base}.onnx"),
            pick(model_dir, f"joiner-{base}.onnx"))


def spot(samples, model_dir, keywords_file, score=1.5, threshold=0.25, blanks=2,
         max_active_paths=4, num_threads=2, cooldown_ms=COOLDOWN_MS):
    """对整段音频做流式关键词检测，返回 [(毫秒, 关键词)]。"""
    encoder, decoder, joiner = model_paths(model_dir)
    kws = sherpa_onnx.KeywordSpotter(
        tokens=os.path.join(model_dir, "tokens.txt"),
        encoder=encoder, decoder=decoder, joiner=joiner,
        keywords_file=keywords_file,
        num_threads=num_threads, sample_rate=16000, feature_dim=80,
        max_active_paths=max_active_paths,
        keywords_score=score, keywords_threshold=threshold,
        num_trailing_blanks=blanks, provider="cpu",
    )
    stream = kws.create_stream()
    chunk = int(16000 * CHUNK_MS / 1000)
    dets, cooldown_until = [], -1
    for start in range(0, len(samples), chunk):
        block = samples[start:start + chunk]
        if len(block) == 0:
            break
        now_ms = int((start + len(block)) / 16.0)
        stream.accept_waveform(16000, block)
        while kws.is_ready(stream):
            kws.decode_stream(stream)
            r = kws.get_result(stream)
            kw = r if isinstance(r, str) else ""
            if kw and now_ms >= cooldown_until:
                dets.append((now_ms, kw))
                cooldown_until = now_ms + cooldown_ms
                kws.reset_stream(stream)
                break
    return dets


def session_meta(session_dir):
    """从原会话 CSV 里取 epoch 与 capture_t，保证合成 CSV 的时间轴一致。"""
    epoch, capture_t = None, 0
    orig = os.path.join(session_dir, "session.csv")
    if os.path.exists(orig):
        with open(orig, encoding="utf-8", errors="ignore") as f:
            for line in f:
                parts = line.rstrip("\n").split("\t")
                if len(parts) < 3:
                    continue
                if parts[1] == "CAPTURE_START" and capture_t == 0:
                    try:
                        capture_t = int(parts[0])
                    except ValueError:
                        pass
                if parts[1] == "START" and "epoch=" in parts[2]:
                    for token in parts[2].split():
                        if token.startswith("epoch="):
                            epoch = token.split("=", 1)[1]
    return epoch, capture_t


def write_csv(session_dir, dets, tag):
    epoch, capture_t = session_meta(session_dir)
    out = os.path.join(session_dir, f"offline-{tag}.csv")
    with open(out, "w", encoding="utf-8") as f:
        if epoch:
            f.write(f"0\tSTART\tepoch={epoch} offline=1\n")
        f.write(f"{capture_t}\tCAPTURE_START\tstate=offline\n")
        for t, kw in dets:
            f.write(f"{t + capture_t}\tDETECT\tn=0 t={t + capture_t} kw={kw} rms=0\n")
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--session", required=True, help="原始测试目录（含 session.wav 与 manifest.json）")
    ap.add_argument("--model-dir", default=None)
    ap.add_argument("--keywords-file", default=None)
    ap.add_argument("--score", type=float, default=1.5)
    ap.add_argument("--threshold", type=float, default=0.25)
    ap.add_argument("--blanks", type=int, default=2)
    ap.add_argument("--max-active-paths", type=int, default=4)
    ap.add_argument("--num-threads", type=int, default=2)
    ap.add_argument("--tag", required=True)
    args = ap.parse_args()

    model_dir = args.model_dir or os.path.join(
        MODELS, "sherpa-onnx-kws-zipformer-wenetspeech-3.3M-2024-01-01-mobile")
    model_dir = os.path.abspath(model_dir)
    # 默认用我们自己的唤醒词文件（不是模型包里那 8 个示例词）
    keywords_file = args.keywords_file or os.path.join(
        os.path.abspath(os.path.join(HERE, "..")), "device-files", "keywords.txt")

    wav = os.path.join(args.session, "session.wav")
    samples, sr = read_wav(wav)
    if sr != 16000:
        raise SystemExit(f"采样率是 {sr}，需要 16k")

    print(f"模型   : {os.path.basename(model_dir)}")
    print(f"参数   : score={args.score} threshold={args.threshold} "
          f"blanks={args.blanks} paths={args.max_active_paths}")
    print(f"关键词 : {keywords_file}")

    dets = spot(samples, model_dir, keywords_file, args.score, args.threshold,
                args.blanks, args.max_active_paths, args.num_threads)
    out_csv = write_csv(args.session, dets, args.tag)

    print(f"检测   : {len(dets)} 次 → {[round(t/1000,2) for t, _ in dets]}")
    print(f"CSV    : {out_csv}\n")

    import analyze
    analyze.report(wav, out_csv, title=f"offline / {args.tag}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
