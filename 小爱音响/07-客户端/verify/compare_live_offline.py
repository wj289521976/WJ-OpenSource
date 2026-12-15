"""对整段「孩子真人录音」做离线复算，并与设备端实时检测逐条对比。

为什么不按能量切句算唤醒率：孩子不是机械重复 15 遍，中间混着别的声音，
按能量切出来的段数远多于实际遍数，分母不可信。

这里改成：同一段音频，用同一套模型和参数离线再跑一遍，
然后对比「离线找到几次」vs「设备端实时找到几次」，以及两者的时间是否对得上。
离线跑得动、实时跑不动，说明是设备端算力/调度问题；两边都少，说明是模型对这声音不敏感。

用法:
    python compare_live_offline.py data/20261128-kid-rec-mic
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
    # 必须转成 float32 数组：analyze.read_wav 给的是 int16 元组，直接喂 sherpa 会得到垃圾结果
    audio = np.asarray(samples, dtype=np.float32) / 32768.0
    print(f"录音 {len(audio)/sr:.1f} 秒，本底 RMS {analyze.noise_floor(samples, sr):.1f}")
    print(f"设备端实时检测: {len(live)} 次")

    print("离线复算中（同一模型、同参数、冷却 2.5 秒）…")
    off = [t for t, _ in eo.spot(audio, MODEL, KEYWORDS, 1.5, 0.25, 2,
                                 max_active_paths=4, num_threads=4, cooldown_ms=2500)]
    print(f"离线复算检测: {len(off)} 次")

    print("\n设备端时间点(秒):", [round(t / 1000, 1) for t in live])
    print("离线时间点(秒)  :", [round(t / 1000, 1) for t in off])

    # 互为匹配：1.5 秒内算同一次
    tol = 1500
    matched_live, matched_off = set(), set()
    for i, lt in enumerate(live):
        for j, ot in enumerate(off):
            if j in matched_off:
                continue
            if abs(lt - ot) <= tol:
                matched_live.add(i)
                matched_off.add(j)
                break

    print(f"\n两边都检到: {len(matched_live)} 次")
    miss_by_live = [off[j] for j in range(len(off)) if j not in matched_off]
    print(f"离线检到、设备端漏了: {len(miss_by_live)} 次"
          + (f"  → {[round(t/1000,1) for t in miss_by_live]}" if miss_by_live else ""))
    only_live = [live[i] for i in range(len(live)) if i not in matched_live]
    print(f"设备端检到、离线没有: {len(only_live)} 次"
          + (f"  → {[round(t/1000,1) for t in only_live]}" if only_live else ""))

    lat = []
    for i, lt in enumerate(live):
        for j, ot in enumerate(off):
            if abs(lt - ot) <= tol:
                lat.append(lt - ot)
                break
    if lat:
        lat.sort()
        print(f"时间偏差: 中位 {lat[len(lat)//2]:.0f} ms，范围 {lat[0]:.0f}~{lat[-1]:.0f} ms")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
