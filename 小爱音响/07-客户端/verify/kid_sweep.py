"""在真人录音上扫 KWS 参数，看召回还能不能提。

基准来自 ASR 转写（asr.txt），不是估计值。
扫的是 keywords_score / keywords_threshold —— 之前用合成音测过这两项没影响，
但真人儿童语音是另一回事，值得实测。
"""

import io
import os
import re
import sys

import numpy as np

import analyze
import eval_offline as eo
import score_kid as sk

HERE = os.path.dirname(os.path.abspath(__file__))
KEYWORDS = os.path.abspath(os.path.join(HERE, "..", "device-files", "keywords.txt"))
MODEL = os.path.abspath(os.path.join(
    HERE, "..", "models", "sherpa-onnx-kws-zipformer-wenetspeech-3.3M-2024-01-01-mobile"))


def score(wake, dets, tol_ms=1500):
    used, hit = set(), 0
    for b, e, _ in wake:
        lo, hi = b * 1000, e * 1000 + tol_ms
        cand = [(abs(lt - e * 1000), j) for j, lt in enumerate(dets) if lo <= lt <= hi and j not in used]
        if cand:
            cand.sort()
            used.add(cand[0][1])
            hit += 1
    return hit, len(dets) - len(used)


def main():
    sessions = sys.argv[1:]
    if not sessions:
        raise SystemExit("用法: python kid_sweep.py <会话目录> [更多会话...]")

    datas = []
    for d in sessions:
        sents = sk.parse_transcript(os.path.join(d, "asr.txt"))
        wake = [s for s in sents if sk.WAKE_RE.search(s[2]) and (s[1] - s[0]) <= 3.0]
        samples, sr = analyze.read_wav(os.path.join(d, "session.wav"))
        audio = np.asarray(samples, dtype=np.float32) / 32768.0
        datas.append((d, audio, wake))

    print(f"{'score':>6}{'thr':>7}{'召回':>10}{'误触发':>8}   明细")
    print("-" * 62)
    for sc in (1.5, 1.0, 0.5):
        for th in (0.25, 0.15, 0.10):
            tot_hit = tot_all = tot_fa = 0
            detail = []
            for d, audio, wake in datas:
                dets = [t for t, _ in eo.spot(audio, MODEL, KEYWORDS, sc, th, 2,
                                              max_active_paths=4, num_threads=4, cooldown_ms=2500)]
                h, fa = score(wake, dets)
                tot_hit += h
                tot_all += len(wake)
                tot_fa += fa
                detail.append(f"{h}/{len(wake)}")
            print(f"{sc:>6.1f}{th:>7.2f}{tot_hit:>6}/{tot_all:<3}"
                  f"{tot_fa:>8}   {' + '.join(detail)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
