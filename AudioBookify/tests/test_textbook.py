from pathlib import Path

from speakbook.textbook import load_book

SAMPLE = """第0001章 起风了
这是第一章的正文，全部是虚构内容。
第二段也在这里。

第0002章 出发
第二章的正文，里面有一句话。

第0004章 断号
第四章的正文，第三章在这份文件里是缺的。
"""


def test_gbk_encoding_detected(tmp_path):
    p = tmp_path / "小样.txt"
    p.write_bytes(SAMPLE.encode("gb18030"))
    book = load_book(p)
    assert book.encoding == "gb18030"
    assert book.cjk_count > 0
    assert book.name == "小样"


def test_chapters_and_gaps(tmp_path):
    p = tmp_path / "小样.txt"
    p.write_text(SAMPLE, encoding="utf-8")
    book = load_book(p)
    assert [c.number for c in book.chapters] == [1, 2, 4]
    assert book.gap_numbers == [3]


def test_empty_chapter(tmp_path):
    text = "第0001章 有正文\n正文在这里。\n\n第0002章 空章\n\n第0003章 又有正文\n正文。\n"
    p = tmp_path / "空章.txt"
    p.write_text(text, encoding="utf-8")
    book = load_book(p)
    assert book.empty_chapters == [2]


def test_read_text_utf8_bom(tmp_path):
    p = tmp_path / "bom.txt"
    p.write_bytes(SAMPLE.encode("utf-8-sig"))
    book = load_book(p)
    assert book.encoding == "utf-8-sig"
    assert book.chapters[0].title == "第0001章 起风了"
