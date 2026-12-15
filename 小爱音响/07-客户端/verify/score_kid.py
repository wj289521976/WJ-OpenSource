"""用 ASR 转写结果做基准，评估 KWS 在孩子真人语音上的召回与误触发。

思路：
  - ASR 给出「每句话的起止时间 + 文本」
  - 文本里出现「小陈/小城/小程/小船/陈小」这类同音变体的句子，就是一次唤醒词尝试
  - 设备端/离线各自有检测时间点；落在 [句首, 句尾+1.5s] 内算命中
这样分母（真唤醒词次数）来自转写，不靠估计。
"""

import io
import os
import re
import sys

import analyze

WAKE_RE = re.compile(r"(小[陈城程船称晨]|陈小|程小)")


def parse_transcript(path):
    sents = []
    for line in io.open(path, encoding="utf-8"):
        m = re.match(r"\[\s*([\d.]+)\s*~\s*([\d.]+)\]\s*(.*)$", line.strip())
        if m:
            sents.append((float(m.group(1)), float(m.group(2)), m.group(3).strip()))
    return sents


def main():
    d = sys.argv[1]
    wav = os.path.join(d, "session.wav")
    csv = os.path.join(d, "session.csv")
    txt = os.path.join(d, "asr.txt")

    sents = parse_transcript(txt)
    wake = [s for s in sents if WAKE_RE.search(s[2]) and (s[1] - s[0]) <= 3.0]

    events = analyze.parse_csv(csv)
    capture_t = 0
    for t, kind, _ in events:
        if kind == "CAPTURE_START":
            capture_t = t
            break
    live = sorted(t - capture_t for t, kind, _ in events if kind == "DETECT")

    # 同一段音频离线再跑一遍（离线不丢音频，只抑制输出），用来区分
    # 「模型本身认不出」和「实时冷却把音频丢了」
    import numpy as np
    import eval_offline as eo
    HERE = os.path.dirname(os.path.abspath(__file__))
    KEYWORDS = os.path.abspath(os.path.join(HERE, "..", "device-files", "keywords.txt"))
    MODEL = os.path.abspath(os.path.join(
        HERE, "..", "models", "sherpa-onnx-kws-zipformer-wenetspeech-3.3M-2024-01-01-mobile"))
    samples, sr = analyze.read_wav(wav)
    audio = np.asarray(samples, dtype=np.float32) / 32768.0
    print("离线复算中…")
    off = sorted(t for t, _ in eo.spot(audio, MODEL, KEYWORDS, 1.5, 0.25, 2,
                                       max_active_paths=4, num_threads=4, cooldown_ms=2500))

    print(f"ASR 句子 {len(sents)} 句，其中判定为唤醒词尝试 {len(wake)} 次\n")
    print(f"{'#':>3}{'起点s':>8}{'终点s':>8}  {'ASR 文本':<12}{'实时':>5}{'离线':>5}{'差ms':>8}")
    print("-" * 62)

    live_used, off_used = set(), set()
    hit_live = hit_off = 0
    for i, (b, e, t) in enumerate(wake, 1):
        lo, hi = b * 1000, e * 1000 + 1500

        def pick(lst, used):
            cand = [(abs(lt - e * 1000), j) for j, lt in enumerate(lst)
                    if lo <= lt <= hi and j not in used]
            if not cand:
                return None
            cand.sort()
            used.add(cand[0][1])
            return cand[0][1]

        jl = pick(live, live_used)
        jo = pick(off, off_used)
        hit_live += 1 if jl is not None else 0
        hit_off += 1 if jo is not None else 0
        mark = lambda j: "✅" if j is not None else "❌"
        diff = f"{live[jl] - e * 1000:.0f}" if jl is not None else "-"
        print(f"{i:>3}{b:>8.2f}{e:>8.2f}  {t[:10]:<12}{mark(jl):>5}{mark(jo):>5}{diff:>8}")

    print("-" * 62)
    print(f"实时召回: {hit_live}/{len(wake)} = {hit_live/len(wake)*100:.1f}%")
    print(f"离线召回: {hit_off}/{len(wake)} = {hit_off/len(wake)*100:.1f}%"
          f"   ← 不丢音频时模型本身的能力")
    print(f"实时检测 {len(live)} 次，其中 {len([j for j in range(len(live)) if j not in live_used])} 次无对应唤醒词句")
    print(f"离线检测 {len(off)} 次，其中 {len([j for j in range(len(off)) if j not in off_used])} 次无对应唤醒词句")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
