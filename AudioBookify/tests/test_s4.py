"""S4 加固的补充测试：编码、超长章、中断恢复。"""

import json
from pathlib import Path

from speakbook import pipeline
from speakbook.segments import pack_sentences
from speakbook.textbook import load_book


def test_utf16_with_bom_detected(tmp_path):
    p = tmp_path / "utf16.txt"
    p.write_bytes("第0001章 测试\n这是虚构正文。\n".encode("utf-16"))
    book = load_book(p)
    assert book.encoding == "utf-16"
    assert [c.number for c in book.chapters] == [1]


def test_gbk_detected(tmp_path):
    p = tmp_path / "gbk.txt"
    p.write_bytes("第0002章 测试\n这是虚构正文。\n".encode("gb18030"))
    book = load_book(p)
    assert book.encoding == "gb18030"
    assert [c.number for c in book.chapters] == [2]


def test_long_single_paragraph_gets_split():
    """超长单段（没有标点）也能被硬切成合格的小块，不会超过上限太多。"""
    text = "字" * 2500
    blocks = pack_sentences(text, 800)
    assert sum(len(b) for b in blocks) == 2500
    assert all(len(b) <= 800 for b in blocks)


def test_mark_interrupted_marks_running_as_paused(tmp_path, monkeypatch):
    import speakbook.pipeline as pl

    book = tmp_path / "书戊.txt"
    book.write_text("第0001章 测试\n正文。\n", encoding="utf-8")
    state = {"status": "running", "book_file": str(book), "message": "", "segments": []}
    state_file = tmp_path / "当前任务.json"
    state_file.write_text(json.dumps(state, ensure_ascii=False), encoding="utf-8")
    monkeypatch.setattr(pl, "STATE_FILE", state_file)
    monkeypatch.setattr(pl, "TASKS_DIR", tmp_path / "任务记录")

    pl.mark_interrupted()
    data = json.loads(state_file.read_text(encoding="utf-8"))
    assert data["status"] == "paused"
    assert "中断" in data["message"]
    # 每本书自己的记录也同步标记了
    per_book = pl.state_file_for(str(book))
    assert per_book.exists()
    assert json.loads(per_book.read_text(encoding="utf-8"))["status"] == "paused"


def test_queue_enqueue_and_load(tmp_path, monkeypatch):
    import speakbook.pipeline as pl

    monkeypatch.setattr(pl, "QUEUE_FILE", tmp_path / "队列.txt")
    files = [str(tmp_path / "甲.txt"), str(tmp_path / "乙.txt")]
    q = pl.enqueue(files)
    assert q == files
    assert pl.load_queue() == files
    # 重复加入不重复
    pl.enqueue([files[0]])
    assert pl.load_queue() == files
