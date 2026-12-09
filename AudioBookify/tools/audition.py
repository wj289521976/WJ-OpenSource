"""盲听样音工具：同一段文字，多个音色，编号命名，先不告诉你哪个是哪个。

用法（在项目目录下）：
    .venv\\Scripts\\python tools\\audition.py "资料库\\...\\你的书.txt" --chars 400
    .venv\\Scripts\\python tools\\audition.py "资料库\\...\\你的书.txt" --provider aliyun

生成的文件在 输出\\试听\\，编号 01、02……（自动接着已有的编号往后排），对照表在同目录的 对照表.csv。
"""

import argparse
import asyncio
import csv
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from speakbook.providers.aliyun import AliyunProvider  # noqa: E402
from speakbook.providers.edge import EdgeProvider  # noqa: E402
from speakbook.segments import split_sentences  # noqa: E402
from speakbook.textbook import read_text  # noqa: E402

PROVIDERS = {
    "edge": (EdgeProvider, [
        "zh-CN-XiaoxiaoNeural",
        "zh-CN-XiaoyiNeural",
        "zh-CN-YunxiNeural",
        "zh-CN-YunjianNeural",
    ]),
    "aliyun": (AliyunProvider, ["Cherry", "Serena", "Ethan", "Chelsie"]),
}


def pick_sample(paragraphs: list[str], chars: int) -> str:
    """从正文里取一段整句，凑够大约 chars 个字。"""
    out: list[str] = []
    total = 0
    for p in paragraphs:
        for s in split_sentences(p):
            out.append(s)
            total += len(s)
            if total >= chars:
                return "".join(out)
    return "".join(out)


def next_index(out: Path) -> int:
    """已经在目录里的最大编号 + 1。"""
    nums = [int(m.group(1)) for f in out.glob("*") if (m := re.match(r"(\d+)\.", f.name))]
    return (max(nums) + 1) if nums else 1


async def run(text_file: str, chars: int, out_dir: str, provider_name: str, voices: list[str] | None) -> None:
    text, enc = read_text(text_file)
    paragraphs = [line.strip() for line in text.splitlines() if line.strip()]
    body = [p for p in paragraphs if not (p.startswith("第") and re.match(r"^第\d{1,4}章", p))]
    sample = pick_sample(body, chars)
    print(f"编码 {enc}，取样 {len(sample)} 字")

    cls, default_voices = PROVIDERS[provider_name]
    provider = cls()
    if not provider.available():
        raise SystemExit(f"{provider_name} 还不能用：检查 .env 里的密钥")
    voices = voices or default_voices

    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    start = next_index(out)
    rows = []
    for i, voice in enumerate(voices, start):
        name = f"{i:02d}"
        print(f"生成 {name} …")
        path = await provider.synthesize(sample, voice, out / f"{name}.mp3")
        rows.append([path.name, provider.name, voice])

    csv_path = out / "对照表.csv"
    if not csv_path.exists():
        with open(csv_path, "w", newline="", encoding="utf-8-sig") as f:
            csv.writer(f).writerow(["文件", "厂家", "音色"])
    with open(csv_path, "a", newline="", encoding="utf-8") as f:
        csv.writer(f).writerows(rows)
    print(f"完成，文件在 {out}")


def main() -> None:
    ap = argparse.ArgumentParser(description="生成盲听样音")
    ap.add_argument("text_file", help="TXT 小说文件")
    ap.add_argument("--chars", type=int, default=400, help="取样字数，默认 400")
    ap.add_argument("--out", default=str(Path("输出") / "试听"), help="输出目录")
    ap.add_argument("--provider", choices=sorted(PROVIDERS), default="edge", help="用哪家语音服务")
    ap.add_argument("--voices", nargs="*", default=None, help="音色编号（不给就用这家的默认音色）")
    args = ap.parse_args()
    asyncio.run(run(args.text_file, args.chars, args.out, args.provider, args.voices))


if __name__ == "__main__":
    main()
