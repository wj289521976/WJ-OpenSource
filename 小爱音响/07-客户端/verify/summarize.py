"""汇总所有测试会话，输出一张对照表。

直接对每个会话的原始录音 + 设备 CSV 重新算一遍，保证表里的数字和报告一致
（report.json 可能被离线复算覆盖过，所以不直接读它）。

用法:
    python summarize.py
    python summarize.py --json summary.json
"""

import argparse
import json
import os
import sys

import analyze

HERE = os.path.dirname(os.path.abspath(__file__))
DATA = os.path.join(HERE, "data")

SRC_LABEL = {"mic": "MIC", "vr": "VOICE_RECOGNITION", "vc": "VOICE_COMMUNICATION"}
COND_LABEL = {
    "quiet-near": "安静 / 0.5m",
    "noise-near": "故事播放 / 0.5m",
    "far2m": "安静 / 2m",
}


def wilson_ci(hits, n, z=1.96):
    """Wilson 区间。30 次样本只报点估计不够诚实，用区间说明不确定性。"""
    if n == 0:
        return 0.0, 0.0
    p = hits / n
    denom = 1 + z * z / n
    centre = (p + z * z / (2 * n)) / denom
    half = z * ((p * (1 - p) / n + z * z / (4 * n * n)) ** 0.5) / denom
    return max(0.0, centre - half), min(1.0, centre + half)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--json", default=None)
    ap.add_argument("--markdown", action="store_true")
    args = ap.parse_args()

    rows = []
    for name in sorted(os.listdir(DATA)):
        d = os.path.join(DATA, name)
        if not os.path.isdir(d):
            continue
        wav = os.path.join(d, "session.wav")
        csv = os.path.join(d, "session.csv")
        man = os.path.join(d, "manifest.json")
        if not (os.path.exists(wav) and os.path.exists(csv) and os.path.exists(man)):
            continue
        with open(man, encoding="utf-8") as f:
            m = json.load(f)
        # 早期探索性会话没有记录播放时刻，无法做时间对齐，跳过
        if any("pc_epoch_ms" not in tr for tr in m.get("trials_detail", [])):
            print(f"[skip] {name}: 早期会话，manifest 里没有播放时刻")
            continue
        try:
            r = analyze.analyze(wav, csv, anchor="auto")
        except SystemExit as e:
            print(f"[skip] {name}: {e}")
            continue
        cond = m.get("condition", name)
        src = m.get("src", "?")
        # 只统计正式条件；早期的探索性会话（condition=near）不混进对照表
        if cond not in COND_LABEL:
            print(f"[skip] {name}: 探索性会话（condition={cond}），不进正式对照表")
            continue
        lo, hi = wilson_ci(r["hits"], r["trials"])
        rows.append({
            "session": name,
            "condition": cond,
            "condition_label": COND_LABEL.get(cond, cond),
            "src": src,
            "src_label": SRC_LABEL.get(src, src),
            "noise": m.get("device_noise") or m.get("noise"),
            "trials": r["trials"],
            "hits": r["hits"],
            "rate": r["rate"] * 100,
            "ci_low": round(lo * 100, 1),
            "ci_high": round(hi * 100, 1),
            "false": r["false_detects"],
            "latency": r["latency_mean_ms"],
            "snr": r["snr_mean_db"],
            "rtf": r["rtf_mean"],
            "recovered": bool(m.get("recovered")),
            "per_clip": r["per_clip"],
        })

    if args.markdown:
        print("| 条件 | 音源 | 试次 | 唤醒 | 唤醒率 | 95% 置信区间 | 误唤醒 | 延迟 | 备注 |")
        print("|---|---|---|---|---|---|---|---|---|")
        for x in rows:
            note = "拔线远场，事后恢复" if x["recovered"] else ""
            print(f"| {x['condition_label']} | {x['src_label']} | {x['trials']} | "
                  f"{x['hits']} | {x['rate']:.1f}% | "
                  f"{x['ci_low']:.1f}–{x['ci_high']:.1f}% | {x['false']} | "
                  f"{x['latency']:.0f} ms | {note} |")
    else:
        print(f"{'条件':<18}{'音源':<22}{'试次':>4}{'命中':>6}{'唤醒率':>8}"
              f"{'95%CI':>16}{'误唤醒':>6}{'延迟ms':>8}{'SNR':>7}")
        print("-" * 96)
        for x in rows:
            print(f"{x['condition_label']:<18}{x['src_label']:<22}{x['trials']:>4}"
                  f"{x['hits']:>6}{x['rate']:>7.1f}%"
                  f"{x['ci_low']:>8.1f}-{x['ci_high']:<6.1f}%"
                  f"{x['false']:>6}{(x['latency'] or 0):>8.0f}{(x['snr'] or 0):>7.1f}")

    # 分音色汇总（看清是「整体差」还是「某类音色差」）
    print("\n分音色命中（跨所有会话合并，仅统计同一音源的不同条件下）")
    by_src = {}
    for x in rows:
        for c, v in x["per_clip"].items():
            key = (x["src"], c)
            b = by_src.setdefault(key, [0, 0])
            b[0] += v["hit"]
            b[1] += v["n"]
    for (src, c), (h, n) in sorted(by_src.items()):
        print(f"  {SRC_LABEL.get(src, src):<22}{c:<16}{h:>3}/{n:<3}"
              f"{h / n * 100:>6.1f}%")

    if args.json:
        with open(args.json, "w", encoding="utf-8") as f:
            json.dump(rows, f, ensure_ascii=False, indent=2)
        print(f"\n已写入 {args.json}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
