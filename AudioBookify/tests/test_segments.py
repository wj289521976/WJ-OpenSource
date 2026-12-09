import pytest

from speakbook.segments import group_segments, split_sentences, target_chars


def test_split_sentences():
    assert split_sentences("他说。她走了！为什么？") == ["他说。", "她走了！", "为什么？"]


def test_split_keeps_unfinished_piece():
    assert split_sentences("没有标点的一句话") == ["没有标点的一句话"]


def test_target_chars():
    assert target_chars(5) == round(5 * 60 * 4.4)
    with pytest.raises(ValueError):
        target_chars(0)


def test_group_segments_cuts_after_sentence():
    # 每句 4 个字（含句号），目标 8 个字：正好两句一段
    segs = group_segments(["甲句一。乙句二。丙句三。丁句四。"], 8)
    assert segs == ["甲句一。乙句二。", "丙句三。丁句四。"]


def test_group_segments_last_partial():
    segs = group_segments(["甲句一。乙句二。丙句三。"], 16)
    assert segs == ["甲句一。乙句二。丙句三。"]
