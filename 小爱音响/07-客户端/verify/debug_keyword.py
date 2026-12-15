"""扫描：到底是参数太严，还是「小宸小宸」这个词模型学不会。

做法是拿同一段干净 TTS 音频，扫不同 keywords_score / keywords_threshold，
同时用「小爱同学」这种常见词做对照（这个词在模型自带的 keywords.txt 里，
如果它能被检出而同音长结构的小宸不行，那就是词语本身的问题）。
"""

import asyncio
import io
import os
import sys
import wave

import edge_tts
import miniaudio
import numpy as np
import sherpa_onnx

HERE = os.path.dirname(os.path.abspath(__file__))
MODELS = os.path.abspath(os.path.join(HERE, "..", "models"))
M = os.path.join(MODELS, "sherpa-onnx-kws-zipformer-wenetspeech-3.3M-2024-01-01-mobile")
TMP = os.path.join(HERE, "_tmp")
BASE = "epoch-12-avg-2-chunk-16-left-64"


def tts(text, voice="zh-CN-XiaoxiaoNeural", rate="+0%"):
    async def run():
        c = edge_tts.Communicate(text, voice, rate=rate)
        buf = bytearray()
        async for ch in c.stream():
            if ch["type"] == "audio":
                buf.extend(ch["data"])
        return bytes(buf)

    mp3 = asyncio.run(run())
    d = miniaudio.decode(mp3, output_format=miniaudio.SampleFormat.SIGNED16,
                         nchannels=1, sample_rate=16000)
    a = np.frombuffer(d.samples.tobytes(), dtype="<i2").astype(np.float32) / 32768.0
    peak = float(np.abs(a).max()) or 1.0
    return a / peak * 0.9


def build(keywords_file, score, threshold, blanks=2):
    return sherpa_onnx.KeywordSpotter(
        tokens=os.path.join(M, "tokens.txt"),
        encoder=os.path.join(M, f"encoder-{BASE}.int8.onnx"),
        decoder=os.path.join(M, f"decoder-{BASE}.onnx"),
        joiner=os.path.join(M, f"joiner-{BASE}.int8.onnx"),
        keywords_file=keywords_file,
        num_threads=1, sample_rate=16000, feature_dim=80,
        max_active_paths=4, keywords_score=score,
        keywords_threshold=threshold, num_trailing_blanks=blanks,
        provider="cpu",
    )


def run(kws, samples):
    stream = kws.create_stream()
    hits = []
    for start in range(0, len(samples), 1600):
        block = samples[start:start + 1600]
        if len(block) == 0:
            break
        stream.accept_waveform(16000, block)
        g = 0
        while kws.is_ready(stream) and g < 50:
            g += 1
            kws.decode_stream(stream)
            r = kws.get_result(stream)
            if r:
                hits.append((round(len(block) / 16.0 + start / 16.0), r))
                kws.reset_stream(stream)
                break
    return hits


def main():
    os.makedirs(TMP, exist_ok=True)

    kw_ours = os.path.join(TMP, "kw_xiaochen.txt")
    with open(kw_ours, "w", encoding="utf-8") as f:
        f.write("x iǎo ch én x iǎo ch én @小宸小宸\n")
    kw_ref = os.path.join(TMP, "kw_xiaoai.txt")
    with open(kw_ref, "w", encoding="utf-8") as f:
        f.write("x iǎo ài t óng x ué @小爱同学\n")

    print("合成对照音频…")
    a_xc = tts("小宸小宸")
    a_xt = tts("小爱同学")
    print(f"  小宸小宸 {len(a_xc)/16000:.2f}s   小爱同学 {len(a_xt)/16000:.2f}s")

    print("\n阈值扫描（阈值=检测门限，越低越容易触发）")
    print(f"{'词':<10}{'score':>7}{'thresh':>8}{'blanks':>8}  结果")
    for label, audio, kwf in (("小宸小宸", a_xc, kw_ours), ("小爱同学", a_xt, kw_ref)):
        for score, thr, blanks in [
            (1.5, 0.25, 2), (1.0, 0.25, 2), (1.0, 0.10, 2),
            (0.5, 0.10, 2), (0.5, 0.05, 2), (0.0, 0.05, 2),
            (1.5, 0.25, 0), (2.0, 0.50, 2),
        ]:
            kws = build(kwf, score, thr, blanks)
            hits = run(kws, audio)
            print(f"{label:<10}{score:>7.1f}{thr:>8.2f}{blanks:>8d}  {hits}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
