"""封面的测试。"""

from pathlib import Path

from speakbook.cover import make_cover


def test_make_cover_creates_jpg(tmp_path):
    out = make_cover("虚构小样（测试用）", tmp_path / "封面.jpg")
    assert out.exists()
    assert out.stat().st_size > 1000
    with open(out, "rb") as f:
        assert f.read(2) == b"\xff\xd8"  # JPEG 文件头


def test_make_cover_long_title_not_error(tmp_path):
    long_title = "这是一个特别特别长的书名" * 6
    out = make_cover(long_title, tmp_path / "长书名.jpg")
    assert Path(out).exists()
