"""网页接口的测试。"""

from pathlib import Path

from fastapi.testclient import TestClient

from speakbook.web.app import app

client = TestClient(app)

SAMPLE = """第0001章 起风了
""" + ("这是第一章的正文，全部是虚构内容，用来测试接口和页面。\n" * 40) + """
第0002章 出发
第二章的正文。

第0004章 断号
第四章的正文，第三章在这份文件里是缺的。
"""


def test_health():
    r = client.get("/api/health")
    assert r.status_code == 200
    data = r.json()
    assert data["status"] == "ok"
    names = {p["name"] for p in data["providers"]}
    assert {"edge", "volc", "aliyun", "tencent"} <= names


def test_books_lists_txt(tmp_path, monkeypatch):
    import speakbook.web.app as web

    (tmp_path / "书甲.txt").write_text(SAMPLE, encoding="utf-8")
    (tmp_path / "说明.docx").write_bytes(b"not really docx")
    (tmp_path / "手册.pdf").write_bytes(b"not really pdf")
    (tmp_path / "~$临时.txt").write_text("x", encoding="utf-8")
    (tmp_path / "笔记.md").write_text("x", encoding="utf-8")
    rt = tmp_path / "runtime"
    rt.mkdir()
    monkeypatch.setattr(web, "LIBRARY_DEFAULT", tmp_path)
    monkeypatch.setattr(web, "RUNTIME", rt)
    monkeypatch.setattr(web, "SAVED_LIBRARY", rt / "书库.txt")  # 隔离用户真实选过的书库
    r = client.get("/api/books")
    assert r.status_code == 200
    names = sorted(b["name"] for b in r.json()["books"])
    assert names == ["书甲", "手册", "说明"]  # txt/docx/pdf 都列，md 和临时文件不列


def test_books_uses_saved_library(tmp_path, monkeypatch):
    import speakbook.web.app as web

    saved = tmp_path / "我的书库"
    saved.mkdir()
    (saved / "书乙.txt").write_text(SAMPLE, encoding="utf-8")
    rt = tmp_path / "runtime"
    rt.mkdir()
    rt.joinpath("书库.txt").write_text(str(saved), encoding="utf-8")
    monkeypatch.setattr(web, "LIBRARY_DEFAULT", tmp_path / "别的")
    monkeypatch.setattr(web, "RUNTIME", rt)
    monkeypatch.setattr(web, "SAVED_LIBRARY", rt / "书库.txt")
    r = client.get("/api/books")
    assert r.status_code == 200
    assert r.json()["dir"] == str(saved)
    assert [b["name"] for b in r.json()["books"]] == ["书乙"]


def test_preview_counts(tmp_path):
    p = tmp_path / "小样.txt"
    p.write_text(SAMPLE, encoding="utf-8")
    r = client.post("/api/preview", json={"file": str(p)})
    assert r.status_code == 200
    d = r.json()
    assert d["chapters"] == 3
    assert d["first_chapter"] == 1
    assert d["last_chapter"] == 4
    assert d["gap_numbers"] == [3]
    assert d["empty_chapters"] == []
    assert d["hours"] > 0
    assert d["costs"]["edge"]["yuan"] == 0.0
    assert d["costs"]["tencent"]["yuan"] > 0


def test_preview_missing_file(tmp_path):
    r = client.post("/api/preview", json={"file": str(tmp_path / "没有.txt")})
    assert r.status_code == 404
    assert "找不到" in r.json()["detail"]


def test_discard_removes_output_and_record(tmp_path, monkeypatch):
    import speakbook.web.app as web
    from speakbook import pipeline

    # 隔离：输出目录、任务记录、当前任务文件都指向临时目录
    out_root = tmp_path / "输出"
    tasks = tmp_path / "任务记录"
    monkeypatch.setattr(pipeline, "OUTPUT_ROOT", out_root)
    monkeypatch.setattr(pipeline, "TASKS_DIR", tasks)
    monkeypatch.setattr(pipeline, "STATE_FILE", tmp_path / "当前任务.json")

    book = tmp_path / "书丙.txt"
    book.write_text(SAMPLE, encoding="utf-8")
    out_dir = out_root / book.stem
    out_dir.mkdir(parents=True)
    (out_dir / "001.mp3").write_bytes(b"x")
    (out_dir / "002.mp3").write_bytes(b"x")
    (out_dir / "封面.jpg").write_bytes(b"x")
    pipeline.state_file_for(str(book)).write_text("{}", encoding="utf-8")

    r = client.post("/api/discard", json={"file": str(book)})
    assert r.status_code == 200
    assert r.json()["removed_audio"] == 3
    assert not out_dir.exists()  # 输出文件夹已删
    assert not pipeline.state_file_for(str(book)).exists()  # 进度记录已删
    assert book.exists()  # 原书不动


def test_discard_refuses_running_book(tmp_path, monkeypatch):
    import speakbook.web.app as web
    from speakbook import pipeline

    book = tmp_path / "书丁.txt"
    book.write_text(SAMPLE, encoding="utf-8")
    monkeypatch.setattr(pipeline, "STATE_FILE", tmp_path / "当前任务.json")
    pipeline.STATE_FILE.write_text(
        '{"status": "running", "book_file": ' + repr(str(book)).replace("'", '"') + "}",
        encoding="utf-8",
    )
    r = client.post("/api/discard", json={"file": str(book)})
    assert r.status_code == 409
    assert book.exists()
