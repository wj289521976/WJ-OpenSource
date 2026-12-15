"""看一眼某次测试的录音电平时间线，排查「播放了但录音里没有」这类问题。

用法:
    python inspect_session.py data/20261123-200709-near-first
"""

import os
import struct
import sys
import wave

BIN_SEC = 0.5


def main():
    d = sys.argv[1] if len(sys.argv) > 1 else "."
    wav = os.path.join(d, "session.wav")
    csv = os.path.join(d, "session.csv")
    if not os.path.exists(wav):
        raise SystemExit(f"没有 {wav}")

    with wave.open(wav) as w:
        sr = w.getframerate()
        raw = w.readframes(w.getnframes())
    n = len(raw) // 2
    s = struct.unpack("<%dh" % n, raw[:n * 2])

    events = []
    if os.path.exists(csv):
        with open(csv, encoding="utf-8", errors="ignore") as f:
            for line in f:
                parts = line.rstrip("\n").split("\t")
                if len(parts) >= 3 and parts[1] in ("DETECT", "CAPTURE_START", "END"):
                    events.append((int(parts[0]), parts[1], parts[2]))
    offset = 0
    for t, k, _ in events:
        if k == "CAPTURE_START":
            offset = t
    dets = [((t - offset) / 1000.0, d2) for t, k, d2 in events if k == "DETECT"]

    print(f"录音 {n/sr:.1f}s @ {sr}Hz，检测事件 {len(dets)} 次")
    step = int(sr * BIN_SEC)
    print(f"\n{'时间':>7} {'RMS':>8}  波形")
    det_set = {round(t, 1) for t, _ in dets}
    for i in range(0, max(1, n - step), step):
        block = s[i:i + step]
        acc = sum(v * v for v in block)
        rms = (acc / len(block)) ** 0.5
        bar = "#" * min(60, int(rms / 40))
        t = i / sr
        mark = ""
        for dt, _ in dets:
            if t <= dt < t + BIN_SEC:
                mark = f"   <== DETECT @{dt:.2f}s"
        print(f"{t:7.1f} {rms:8.1f}  {bar}{mark}")


if __name__ == "__main__":
    main()
