"""诊断 sherpa-onnx Python 版 KWS 的调用姿势（第二版）。

两件事：
  1. 用模型自带的 test_wavs 配 test_keywords.txt（正确配对），确认 API 能检测出来；
  2. 用我们自己合成的干净 TTS 音频配自己的 keywords.txt，确认「小宸小宸」写得对。
"""

import os
import sys
import wave

import numpy as np
import sherpa_onnx

HERE = os.path.dirname(os.path.abspath(__file__))
MODELS = os.path.abspath(os.path.join(HERE, "..", "models"))
CLIPS = os.path.join(HERE, "clips")


def read_wav(path):
    with wave.open(path, "rb") as w:
        sr = w.getframerate()
        raw = w.readframes(w.getnframes())
    n = len(raw) // 2
    return np.frombuffer(raw[:n * 2], dtype="<i2").astype(np.float32) / 32768.0, sr


def run(kws, samples, sr):
    stream = kws.create_stream()
    hits = []
    chunk = 1600
    for start in range(0, len(samples), chunk):
        block = samples[start:start + chunk]
        if len(block) == 0:
            break
        stream.accept_waveform(int(sr), block)
        guard = 0
        while kws.is_ready(stream) and guard < 50:
            guard += 1
            kws.decode_stream(stream)
            r = kws.get_result(stream)
            if r:
                hits.append(round((start + len(block)) / (sr / 1000.0)))
                kws.reset_stream(stream)
                break
    return hits


def build(model_dir, keywords_file, score, threshold, blanks):
    base = "epoch-12-avg-2-chunk-16-left-64"
    return sherpa_onnx.KeywordSpotter(
        tokens=os.path.join(model_dir, "tokens.txt"),
        encoder=os.path.join(model_dir, f"encoder-{base}.int8.onnx"),
        decoder=os.path.join(model_dir, f"decoder-{base}.onnx"),
        joiner=os.path.join(model_dir, f"joiner-{base}.int8.onnx"),
        keywords_file=keywords_file,
        num_threads=1, sample_rate=16000, feature_dim=80,
        max_active_paths=4, keywords_score=score,
        keywords_threshold=threshold, num_trailing_blanks=blanks,
        provider="cpu",
    )


def main():
    m = os.path.join(MODELS, "sherpa-onnx-kws-zipformer-wenetspeech-3.3M-2024-01-01-mobile")

    print("=== 1) 官方 test_wavs + test_keywords.txt ===")
    kws = build(m, os.path.join(m, "test_wavs", "test_keywords.txt"), 1.5, 0.25, 2)
    for name in sorted(os.listdir(os.path.join(m, "test_wavs"))):
        if not name.endswith(".wav"):
            continue
        s, sr = read_wav(os.path.join(m, "test_wavs", name))
        print(f"  {name:8s} hits@{run(kws, s, sr)}")

    print("\n=== 2) 我们的 TTS 素材 + 我们的 keywords.txt ===")
    kws2 = build(m, os.path.join(m, "keywords.txt"), 1.5, 0.25, 2)
    for name in sorted(os.listdir(CLIPS)):
        if not name.endswith(".wav"):
            continue
        s, sr = read_wav(os.path.join(CLIPS, name))
        print(f"  {name:24s} hits@{run(kws2, s, sr)}")

    print("\n=== 3) 我们录的现场音频（取 8~12 秒那段，第一次播放） ===")
    sess = os.path.join(HERE, "data", "20261123-201102-near-baseline", "session.wav")
    if os.path.exists(sess):
        s, sr = read_wav(sess)
        seg = s[int(sr * 8):int(sr * 12)]
        print(f"  session 8-12s hits@{run(kws2, seg, sr)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
