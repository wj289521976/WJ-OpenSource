"""分析「孩子真人录音」这一会话：他说了几次、模型认出了几次。

和设备端 CSV 对齐：CSV 里的 DETECT 时刻是设备单调时钟，录音 WAV 从 CAPTURE_START 开始，
所以两者减一下就在同一条时间轴上了。

用法:
    python analyze_kid.py data/20261128-kid-rec-mic
"""

import io
import os
import sys

import analyze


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

    dets = sorted((t - capture_t, detail) for t, kind, detail in events if kind == "DETECT")

    samples, sr = analyze.read_wav(wav)
    floor = analyze.noise_floor(samples, sr)
    dur = len(samples) / float(sr)
    print(f"录音 {dur:.1f} 秒，本底 RMS {floor:.1f}，模板检测到 {len(dets)} 次")

    # 孩子一遍遍说，间隔 1~2 秒，所以起点间隔阈值取 0.8 秒（比播放测试的 1.8 秒短）
    onsets = analyze.find_onsets(samples, sr, floor, refractory_ms=800)
    print(f"按能量切出 {len(onsets)} 段发声\n")

    used = set()
    rows = []
    for t_ms, peak in onsets:
        hit = None
        for i, (dt, detail) in enumerate(dets):
            if i in used:
                continue
            if t_ms - 400 <= dt <= t_ms + 2500:
                hit = (dt, detail)
                used.add(i)
                break
        rows.append((t_ms, peak, hit))

    hits = sum(1 for _, _, h in rows if h)
    print(f"{'#':>3}{'起点s':>8}{'峰值RMS':>10}   结果")
    print("-" * 52)
    for i, (t_ms, peak, hit) in enumerate(rows, 1):
        if hit:
            print(f"{i:>3}{t_ms/1000:>8.2f}{peak:>10.0f}   ✅ 命中  延迟 {hit[0]-t_ms:>5.0f} ms")
        else:
            print(f"{i:>3}{t_ms/1000:>8.2f}{peak:>10.0f}   ❌ 未命中")
    print("-" * 52)
    if rows:
        print(f"命中 {hits}/{len(rows)}  →  {hits/len(rows)*100:.1f}%")
    unused = [dets[i] for i in range(len(dets)) if i not in used]
    print(f"未被任何发声段匹配的检测（可能误唤醒）: {len(unused)} 次")
    for dt, _ in unused[:8]:
        print(f"   @{dt/1000:.2f}s")

    lat = [h[0] - t for t, _, h in rows if h]
    if lat:
        lat.sort()
        print(f"延迟: 中位 {lat[len(lat)//2]:.0f} ms，范围 {lat[0]:.0f}~{lat[-1]:.0f} ms")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
