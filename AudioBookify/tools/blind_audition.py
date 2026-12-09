"""生成最终盲听包：多家音色、同一段文字、编号打乱、不写厂家。

用法：
    .venv\\Scripts\\python tools\\blind_audition.py "资料库\\...\\你的书.txt"

输出：
    输出\\盲听\\01.mp3 ……    只写编号
    输出\\盲听-对照表.csv     听完再看，写了每个编号是哪家哪个音色
"""

import argparse
import asyncio
import csv
import random
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from speakbook.providers.aliyun import AliyunProvider  # noqa: E402
from speakbook.providers.edge import EdgeProvider  # noqa: E402
from speakbook.providers.tencent import TencentProvider  # noqa: E402
from speakbook.segments import split_sentences  # noqa: E402
from speakbook.textbook import read_text  # noqa: E402

CANDIDATES = [
    (EdgeProvider, "zh-CN-YunjianNeural", "Edge 云健（免费，免费）"),
    (AliyunProvider, "Cherry", "阿里 Cherry（0.8 元/万字符）"),
    (AliyunProvider, "Serena", "阿里 Serena（0.8 元/万字符）"),
    (AliyunProvider, "Ethan", "阿里 Ethan（0.8 元/万字符）"),
    (AliyunProvider, "Chelsie", "阿里 Chelsie（0.8 元/万字符）"),
    (TencentProvider, "1001", "腾讯 精品 1001（0.3 元/万字符）"),
    (TencentProvider, "1002", "腾讯 精品 1002（0.3 元/万字符）"),
    (TencentProvider, "101001", "腾讯 大模型 101001（1.2 元/万字符）"),
    (TencentProvider, "101002", "腾讯 大模型 101002（1.2 元/万字符）"),
    (TencentProvider, "301030", "腾讯 超自然2.0 301030（2.5 元/万字符）"),
    (TencentProvider, "301031", "腾讯 超自然2.0 301031（2.5 元/万字符）"),
]


def pick_sample(paragraphs: list[str], chars: int) -> str:
    out, total = [], 0
    for p in paragraphs:
        for s in split_sentences(p):
            out.append(s)
            total += len(s)
            if total >= chars:
                return "".join(out)
    return "".join(out)


async def run(text_file: str, chars: int, out_dir: str, seed: int) -> None:
    text, enc = read_text(text_file)
    paragraphs = [line.strip() for line in text.splitlines() if line.strip()]
    body = [p for p in paragraphs if not re.match(r"^第\d{1,4}章", p)]
    sample = pick_sample(body, chars)
    print(f"编码 {enc}，取样 {len(sample)} 字")

    rng = random.Random(seed)
    order = list(range(len(CANDIDATES)))
    rng.shuffle(order)

    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    rows = []
    for n, idx in enumerate(order, 1):
        cls, voice, label = CANDIDATES[idx]
        provider = cls()
        if not provider.available():
            print(f"跳过 {label}：没配密钥")
            continue
        print(f"生成 {n:02d} …")
        path = await provider.synthesize(sample, voice, out / f"{n:02d}.mp3")
        rows.append([path.name, label])

    csv_path = out.parent / "盲听-对照表.csv"
    with open(csv_path, "w", newline="", encoding="utf-8-sig") as f:
        w = csv.writer(f)
        w.writerow(["编号", "厂家和音色（听完再看）"])
        w.writerows(rows)
    print(f"完成：{len(rows)} 段，在 {out}；对照表 {csv_path}")


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("text_file")
    ap.add_argument("--chars", type=int, default=400)
    ap.add_argument("--out", default=str(Path("输出") / "盲听"))
    ap.add_argument("--seed", type=int, default=20261203)
    args = ap.parse_args()
    asyncio.run(run(args.text_file, args.chars, args.out, args.seed))


if __name__ == "__main__":
    main()
