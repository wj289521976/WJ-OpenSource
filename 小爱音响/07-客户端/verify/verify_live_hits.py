"""逐个复核设备端检到的时刻：把那一段音频单独裁出来，重新跑模型。

用途：判断「设备端检测到、但整段离线复算没检到」到底是
  a) 离线整段跑的某个环节有问题      → 单段能检出
  b) 录音里其实没有那句唤醒词        → 单段也检不出
"""

import os
import sys

import numpy as np

import analyze
import eval_offline as eo

HERE = os.path.dirname(os.path.abspath(__file__))
KEYWORDS = os.path.abspath(os.path.join(HERE, "..", "device-files", "keywords.txt"))
MODEL = os.path.abspath(os.path.join(
    HERE, "..", "models", "sherpa-onnx-kws-zipformer-wenetspeech-3.3M-2024-01-01-mobile"))


def main():
    d = sys.argv[1] if len(sys.argv) > 1 else "."
    wav = os.path.join(d, "session.wav")
    csv = os.path.join(d, "session.csv")

    events = analyze.parse_csv(csv)
    capture_t = 0
    for t, kind, _ in events:
        if kind == "CAPTURE_START":
            capture_t = t
            break
    live = sorted(t - capture_t for t, kind, _ in events if kind == "DETECT")

    samples, sr = analyze.read_wav(wav)
    # analyze.read_wav 返回的是 int16 的 Python 元组；sherpa 要 float32 数组
    audio = np.asarray(samples, dtype=np.float32) / 32768.0
    print(f"录音 {len(audio)/sr:.1f}s，设备端检测 {len(live)} 次，逐个裁段复核：\n")
    print(f"{'设备时刻':>10}{'裁取范围':>18}{'段内峰值':>10}{'本底':>8}   复核结果")
    print("-" * 78)

    ok = 0
    for t in live:
        # 唤醒词在检测点之前约 1.7 秒，留足前沿和尾巴
        a = max(0, int((t - 2600) / 1000 * sr))
        b = min(len(audio), int((t + 600) / 1000 * sr))
        seg = audio[a:b]
        if len(seg) < sr // 2:
            continue
        peak = float(np.abs(seg).max() * 32768)
        floor = analyze.noise_floor(samples[a:b], sr)
        # 尾巴补 1 秒静音，让解码器能吐出结果
        padded = np.concatenate([seg, np.zeros(16000, dtype=np.float32)])
        dets = eo.spot(padded, MODEL, KEYWORDS, 1.5, 0.25, 2,
                       max_active_paths=4, num_threads=4, cooldown_ms=10000)
        hit = "✅ 检出 @%.2fs" % (dets[0][0] / 1000) if dets else "❌ 未检出"
        ok += 1 if dets else 0
        print(f"{t/1000:>9.1f}s{f'[{a/sr:.1f}~{b/sr:.1f}]':>18}{peak:>10.0f}{floor:>8.1f}   {hit}")

    print("-" * 78)
    print(f"复核通过 {ok}/{len(live)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
