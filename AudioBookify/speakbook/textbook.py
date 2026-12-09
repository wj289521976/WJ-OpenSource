"""读入小说文件：支持 TXT、Word(.docx)、文字版 PDF。

- 认编码（TXT）、认章节（"第X章"标题）、数字数。原文件只读，不改不删。
- 扫描版 PDF（整页是图片）和旧版 .doc 不支持。
"""

import re
from dataclasses import dataclass, field
from pathlib import Path

# 按顺序尝试的编码。GB18030 兼容 GBK 和 GB2312。
ENCODINGS = ("utf-8-sig", "utf-8", "gb18030", "utf-16")

CHAPTER_RE = re.compile(r"^第(\d{1,4})章")

# 中文句末标点：PDF 重拼段落时，行尾有这些才算一段结束
SENTENCE_ENDS = "。！？…；”』」"


@dataclass
class Chapter:
    number: int
    title: str
    start: int  # 在 paragraphs 里的起始下标
    end: int = 0  # 结束下标（不含）


@dataclass
class Book:
    name: str
    encoding: str
    paragraphs: list[str] = field(default_factory=list)
    chapters: list[Chapter] = field(default_factory=list)
    cjk_count: int = 0  # 汉字数
    char_count: int = 0  # 非空白字符数（计费用的）

    @property
    def gap_numbers(self) -> list[int]:
        """章号里缺的号，例如 1、2、4 缺 3。"""
        nums = [c.number for c in self.chapters]
        if not nums:
            return []
        known = set(nums)
        return [n for n in range(min(nums), max(nums) + 1) if n not in known]

    @property
    def empty_chapters(self) -> list[int]:
        """有标题但没有正文的章节号。"""
        out = []
        for c in self.chapters:
            body = [p for p in self.paragraphs[c.start + 1:c.end] if p.strip()]
            if not body:
                out.append(c.number)
        return out


def read_text(path: str | Path) -> tuple[str, str]:
    """读 TXT 文件并认出编码，返回（文本，编码名）。"""
    raw = Path(path).read_bytes()
    for enc in ENCODINGS:
        try:
            return raw.decode(enc), enc
        except UnicodeDecodeError:
            continue
    raise ValueError("认不出这个文件的编码，请换一个编码再试")


def read_docx(path: str | Path) -> tuple[str, str]:
    """读 Word（.docx），返回（文本，格式名）。"""
    from docx import Document  # 放在这里，避免不用 Word 时也要加载

    doc = Document(str(path))
    lines = [p.text.strip() for p in doc.paragraphs if p.text.strip()]
    return "\n".join(lines), "docx"


def _is_page_number(line: str) -> bool:
    """页码行：- 12 -、12、第12页 之类。"""
    return bool(re.fullmatch(r"[-—–\s]*\d{1,5}[-—–\s]*", line) or re.fullmatch(r"第\d{1,5}页", line))


def read_pdf(path: str | Path) -> tuple[str, str]:
    """读文字版 PDF，返回（重拼好段落的文本，格式名）。扫描版 PDF 读不出字。"""
    import pymupdf  # 放在这里，避免不用 PDF 时也要加载

    doc = pymupdf.open(str(path))
    raw_lines: list[str] = []
    for page in doc:
        for line in page.get_text("text").splitlines():
            line = line.strip()
            if line and not _is_page_number(line):
                raw_lines.append(line)
    doc.close()

    # 重拼段落：PDF 的一行往往只是半句话，凑到句末标点才算一段；章节标题单独成段
    paragraphs: list[str] = []
    buf = ""
    for line in raw_lines:
        if CHAPTER_RE.match(line):
            if buf:
                paragraphs.append(buf)
            buf = line
            continue
        buf += line
        if line and line[-1] in SENTENCE_ENDS:
            paragraphs.append(buf)
            buf = ""
    if buf:
        paragraphs.append(buf)
    return "\n".join(paragraphs), "pdf"


def load_book(path: str | Path) -> Book:
    """按扩展名分发读取，返回 Book。"""
    path = Path(path)
    suffix = path.suffix.lower()
    if suffix == ".txt":
        text, enc = read_text(path)
    elif suffix == ".docx":
        text, enc = read_docx(path)
    elif suffix == ".pdf":
        text, enc = read_pdf(path)
    else:
        raise ValueError(f"暂不支持 {suffix or '无后缀'} 格式（支持 TXT、DOCX、PDF）。")
    paragraphs = [line.strip() for line in text.splitlines() if line.strip()]

    chapters: list[Chapter] = []
    for i, p in enumerate(paragraphs):
        m = CHAPTER_RE.match(p)
        if m:
            chapters.append(Chapter(number=int(m.group(1)), title=p, start=i))
    for a, b in zip(chapters, chapters[1:]):
        a.end = b.start
    if chapters:
        chapters[-1].end = len(paragraphs)

    cjk = sum(1 for ch in text if "\u4e00" <= ch <= "\u9fff")
    chars = sum(1 for ch in text if not ch.isspace())
    return Book(
        name=path.stem,
        encoding=enc,
        paragraphs=paragraphs,
        chapters=chapters,
        cjk_count=cjk,
        char_count=chars,
    )
