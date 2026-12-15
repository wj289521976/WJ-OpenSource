"""生成唤醒词测试音频。

用 edge-tts 合成「小宸小宸」，转成 16k 单声道 16bit WAV，做静音裁剪和响度归一化，
让不同音色的素材在声压级上尽量一致（否则唤醒率差异会混进音量因素）。

用法:
    python gen_clips.py                 # 生成全部
    python gen_clips.py --list          # 只列出计划生成的素材
"""

import argparse
import asyncio
import io
import os
import sys
import wave

import edge_tts
import miniaudio

HERE = os.path.dirname(os.path.abspath(__file__))
CLIP_DIR = os.path.join(HERE, "clips")
RAW_DIR = os.path.join(HERE, "_raw")

TARGET_RATE = 16000
TARGET_RMS = 2200          # 归一化后的 RMS（int16 满幅 32767）
PEAK_LIMIT = 30000
LEAD_SILENCE_MS = 200
TAIL_SILENCE_MS = 400

# (id, voice, text, rate, pitch)
# rate/pitch 用 edge-tts 的 SSML 参数，"±NHz" 可以把成年人声音往童声方向抬
PLAN = [
    ("xiaoxiao", "zh-CN-XiaoxiaoNeural", "小宸小宸", "+0%", "+0Hz"),
    ("xiaoyi", "zh-CN-XiaoyiNeural", "小宸小宸", "+0%", "+0Hz"),
    ("yunxi", "zh-CN-YunxiNeural", "小宸小宸", "+0%", "+0Hz"),
    ("yunjian", "zh-CN-YunjianNeural", "小宸小宸", "+0%", "+0Hz"),
    ("xiaobei", "zh-CN-liaoning-XiaobeiNeural", "小宸小宸", "+0%", "+0Hz"),
    ("xiaoni", "zh-CN-shaanxi-XiaoniNeural", "小宸小宸", "+0%", "+0Hz"),
    ("child-xiaoyi", "zh-CN-XiaoyiNeural", "小宸小宸", "+6%", "+45Hz"),
    ("child-yunxi", "zh-CN-YunxiNeural", "小宸小宸", "+6%", "+45Hz"),
    ("slow-xiaoxiao", "zh-CN-XiaoxiaoNeural", "小宸小宸", "-15%", "+0Hz"),
]


def synth(voice, text, rate, pitch) -> bytes:
    async def _run():
        comm = edge_tts.Communicate(text, voice, rate=rate, pitch=pitch)
        buf = bytearray()
        async for chunk in comm.stream():
            if chunk["type"] == "audio":
                buf.extend(chunk["data"])
        return bytes(buf)

    return asyncio.run(_run())


def decode_to_pcm(mp3_bytes: bytes):
    decoded = miniaudio.decode(
        mp3_bytes,
        output_format=miniaudio.SampleFormat.SIGNED16,
        nchannels=1,
        sample_rate=TARGET_RATE,
    )
    return decoded.samples.tobytes()


def trim_and_normalize(pcm: bytes) -> bytes:
    """裁掉首尾静音，再按 RMS 归一化。"""
    import array
    s = array.array("h")
    s.frombytes(pcm)
    if not s:
        return pcm

    peak = max(abs(x) for x in s) or 1
    gate = peak * 0.06
    start, end = 0, len(s)
    for i, v in enumerate(s):
        if abs(v) > gate:
            start = i
            break
    for i in range(len(s) - 1, -1, -1):
        if abs(s[i]) > gate:
            end = i + 1
            break
    s = s[start:end]

    rms = (sum(float(v) * v for v in s) / len(s)) ** 0.5 or 1.0
    gain = TARGET_RMS / rms
    out = array.array("h", (max(-PEAK_LIMIT, min(PEAK_LIMIT, int(v * gain))) for v in s))
    return out.tobytes()


def write_wav(path: str, pcm: bytes):
    lead = b"\x00\x00" * (TARGET_RATE * LEAD_SILENCE_MS // 1000)
    tail = b"\x00\x00" * (TARGET_RATE * TAIL_SILENCE_MS // 1000)
    data = lead + pcm + tail
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with wave.open(path, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(TARGET_RATE)
        w.writeframes(data)
    return len(data) / 2 / TARGET_RATE


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--list", action="store_true")
    ap.add_argument("--only", default=None, help="只生成指定 id，逗号分隔")
    args = ap.parse_args()

    wanted = set(args.only.split(",")) if args.only else None
    if args.list:
        for cid, voice, text, rate, pitch in PLAN:
            print(f"{cid:16s} {voice:34s} {text} {rate} {pitch}")
        return

    os.makedirs(RAW_DIR, exist_ok=True)
    ok, fail = 0, 0
    for cid, voice, text, rate, pitch in PLAN:
        if wanted and cid not in wanted:
            continue
        try:
            mp3 = synth(voice, text, rate, pitch)
            if not mp3:
                raise RuntimeError("TTS 返回空数据")
            pcm = decode_to_pcm(mp3)
            pcm = trim_and_normalize(pcm)
            out = os.path.join(CLIP_DIR, f"{cid}.wav")
            dur = write_wav(out, pcm)
            print(f"[ok]   {cid:16s} {dur:.2f}s  {os.path.getsize(out)} bytes")
            ok += 1
        except Exception as e:  # noqa: BLE001
            print(f"[fail] {cid:16s} {type(e).__name__}: {e}", file=sys.stderr)
            fail += 1
    print(f"\n完成: 成功 {ok}，失败 {fail}")
    return 1 if fail else 0


if __name__ == "__main__":
    sys.exit(main())
