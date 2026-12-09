"""Word 和 PDF 格式支持的测试（用程序生成的虚构样书）。"""

import pytest
from pathlib import Path

import docx
import pymupdf

from speakbook.textbook import load_book


def _make_docx(path: Path) -> None:
    d = docx.Document()
    d.add_paragraph("第0001章 起风")
    d.add_paragraph("这是第一章的虚构正文，用来测试 Word 读取。")
    d.add_paragraph("第0002章 出发")
    d.add_paragraph("这是第二章的虚构正文。")
    d.save(str(path))


def _make_pdf(path: Path) -> None:
    doc = pymupdf.open()
    page = doc.new_page()
    # 模拟 PDF 排版：一行半句话 + 页码 + 章节标题行（china-s 是内置中文字体）
    text = (
        "第0001章 起风\n"
        "这是第一章的虚构正\n"
        "文，跨行排版的样\n"
        "子。这一行结束。\n"
        "12\n"
        "第0002章 出发\n"
        "这是第二章的虚构正文，测试页码行会被去掉。"
    )
    page.insert_text((72, 100), text, fontsize=11, fontname="china-s")
    doc.save(str(path))
    doc.close()


def test_load_docx(tmp_path):
    p = tmp_path / "样书.docx"
    _make_docx(p)
    book = load_book(p)
    assert book.encoding == "docx"
    assert [c.number for c in book.chapters] == [1, 2]
    assert book.gap_numbers == []
    assert book.cjk_count > 0
    assert book.chapters[0].title == "第0001章 起风"


def test_load_pdf(tmp_path):
    p = tmp_path / "样书.pdf"
    _make_pdf(p)
    book = load_book(p)
    assert book.encoding == "pdf"
    assert [c.number for c in book.chapters] == [1, 2]
    assert book.cjk_count > 0
    # 页码行 12 被过滤
    assert not any(p == "12" for p in book.paragraphs)
    # 跨行的半句话被拼回一段
    joined = "\n".join(book.paragraphs)
    assert "跨行排版的样" in joined
    assert "子。这一行结束。" in joined


def test_unsupported_doc_raises(tmp_path):
    p = tmp_path / "旧文档.doc"
    p.write_bytes(b"whatever")
    with pytest.raises(ValueError, match="暂不支持"):
        load_book(p)
