"""生成管线的测试：分段章节归属、打包、完成、续做不重做、失败跳过、暂停。均用虚构内容。"""

import asyncio
import json
from pathlib import Path

from speakbook import pipeline
from speakbook.segments import group_detailed, pack_sentences
from speakbook.textbook import load_book

SAMPLE = "".join(
    f"第000{i}章 测试章\n" + (f"这是第{i}章的虚构正文，用来测试管线。" * 12) + "\n"
    for i in range(1, 4)
)


class FakeProvider:
    """不联网的假语音服务：把文本长度写进文件，可指定某关键词失败。"""

    name = "fake"
    calls: list[str] = []
    fail_on = "##不会出现##"

    def available(self):
        return True

    async def synthesize(self, text, voice_id, out_path, speed: float = 1.0):
        FakeProvider.calls.append(text)
        if self.fail_on in text:
            raise RuntimeError("模拟失败")
        p = Path(out_path)
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_bytes(b"FAKE" + str(len(text)).encode())
        return p


def _setup(tmp_path, monkeypatch):
    monkeypatch.setattr(pipeline, "STATE_FILE", tmp_path / "runtime" / "当前任务.json")
    monkeypatch.setattr(pipeline, "OUTPUT_ROOT", tmp_path / "输出")
    monkeypatch.setattr(pipeline, "LOG_FILE", tmp_path / "runtime" / "生成日志.txt")
    monkeypatch.setattr(pipeline, "TASKS_DIR", tmp_path / "runtime" / "任务记录")
    monkeypatch.setattr(pipeline, "PROVIDERS", {"fake": FakeProvider})
    monkeypatch.setattr(FakeProvider, "fail_on", "##不会出现##")
    monkeypatch.setattr(pipeline, "_pause", False)  # 防暂停测试的全局状态污染
    book = tmp_path / "小样.txt"
    book.write_text(SAMPLE, encoding="utf-8")
    FakeProvider.calls = []
    return book


def test_group_detailed_chapter_mapping(tmp_path):
    p = tmp_path / "小样2.txt"
    p.write_text(SAMPLE, encoding="utf-8")
    book = load_book(p)
    segs = group_detailed(book.paragraphs, 120)
    assert len(segs) >= 3
    # 第一段从第一章标题（段 0）开始；每段的起始段落都能归属到某章
    assert pipeline.chapter_of(book, segs[0].start_para) == 1
    assert pipeline.chapter_of(book, segs[-1].start_para) in (1, 2, 3)


def test_pack_sentences_limits():
    text = "短句。" * 50
    parts = pack_sentences(text, 10)
    assert all(len(p) <= 12 for p in parts)
    assert "".join(parts) == text


def test_run_job_completes(tmp_path, monkeypatch):
    book = _setup(tmp_path, monkeypatch)
    state = pipeline.plan_job(str(book), 1, "fake", "fake-voice")
    state["price_yuan_per_wan"] = 0.0
    state = asyncio.run(pipeline.run_job(state))
    assert state["status"] == "done", state["message"]
    assert state["done"] == state["total"]
    out = Path(state["output_dir"])
    assert len(list(out.glob("[0-9][0-9][0-9].mp3"))) == state["total"]
    assert len(FakeProvider.calls) > 0


def test_run_job_resume_skips_done(tmp_path, monkeypatch):
    book = _setup(tmp_path, monkeypatch)
    state = pipeline.plan_job(str(book), 1, "fake", "fake-voice")
    state["price_yuan_per_wan"] = 0.0
    for s in state["segments"]:  # 模拟上次已经全部做完
        s["status"] = "完成"
    state = asyncio.run(pipeline.run_job(state))
    assert FakeProvider.calls == []  # 一块都没重新合成
    assert state["done"] == state["total"]
    assert state["status"] == "done"


def test_run_job_failure_skips_and_records(tmp_path, monkeypatch):
    book = _setup(tmp_path, monkeypatch)
    monkeypatch.setattr(FakeProvider, "fail_on", "测试")  # 样本正文都含“测试”→ 全部失败
    state = pipeline.plan_job(str(book), 1, "fake", "fake-voice")
    state["price_yuan_per_wan"] = 0.0
    state = asyncio.run(pipeline.run_job(state))
    assert state["status"] == "done_with_failed"
    assert all(s["status"] == "失败" for s in state["segments"])
    assert state["done"] == 0


def test_pause_stops_between_segments(tmp_path, monkeypatch):
    book = _setup(tmp_path, monkeypatch)
    state = pipeline.plan_job(str(book), 1, "fake", "fake-voice")
    state["price_yuan_per_wan"] = 0.0
    pipeline._pause = True  # 一开始就请求暂停
    state = asyncio.run(pipeline.run_job(state))
    assert state["status"] == "paused"


# ---------- S4 异常加固 ----------

def test_quota_error_stops_immediately(tmp_path, monkeypatch):
    """额度/余额用尽 → 立即停下（不重试、不继续后面的段）。"""
    book = _setup(tmp_path, monkeypatch)

    class QuotaProvider(FakeProvider):
        name = "quota"
        calls = []

        async def synthesize(self, text, voice_id, out_path, speed=1.0):
            QuotaProvider.calls.append(text)
            raise RuntimeError("UnsupportedOperation.PkgExhausted: 资源包额度用完")

    monkeypatch.setitem(pipeline.PROVIDERS, "quota", QuotaProvider)
    state = pipeline.plan_job(str(book), 1, "quota", "v")
    state["price_yuan_per_wan"] = 1.2
    state = asyncio.run(pipeline.run_job(state))
    assert state["status"] == "error"
    assert "额度" in state["message"] or "余额" in state["message"]
    assert len(QuotaProvider.calls) == 1  # 只试了一次调用就停了


def test_consecutive_failures_stop_job(tmp_path, monkeypatch):
    """连续 5 段失败 → 认为网络/服务出了大问题，停下等检查。"""
    # 造一本更长的书，保证段数 > 5
    long_text = "".join(
        f"第{i:04d}章 测试章\n" + ("这是完全虚构的测试正文，用来检查连续失败。" * 10) + "\n"
        for i in range(1, 25)
    )
    book = tmp_path / "长小样.txt"
    book.write_text(long_text, encoding="utf-8")
    monkeypatch.setattr(pipeline, "STATE_FILE", tmp_path / "runtime" / "当前任务.json")
    monkeypatch.setattr(pipeline, "OUTPUT_ROOT", tmp_path / "输出")
    monkeypatch.setattr(pipeline, "LOG_FILE", tmp_path / "runtime" / "生成日志.txt")
    monkeypatch.setattr(pipeline, "TASKS_DIR", tmp_path / "runtime" / "任务记录")
    monkeypatch.setitem(pipeline.PROVIDERS, "dead", DeadProvider)

    state = pipeline.plan_job(str(book), 1, "dead", "v")
    state["price_yuan_per_wan"] = 0.0
    state = asyncio.run(pipeline.run_job(state))
    assert state["status"] == "error"
    assert "连续" in state["message"]


class DeadProvider(FakeProvider):
    name = "dead"

    async def synthesize(self, text, voice_id, out_path, speed=1.0):
        raise ConnectionError("网络连不上")


def test_disk_error_on_write_stops_with_message(tmp_path, monkeypatch):
    """写音频文件失败（磁盘满/被占用）→ 停下并给人话提示。"""
    book = _setup(tmp_path, monkeypatch)
    state = pipeline.plan_job(str(book), 1, "fake", "v")
    state["price_yuan_per_wan"] = 0.0

    real_write = Path.write_bytes

    def fake_write(self, data):
        if self.name.endswith(".mp3") and "_tmp" not in self.name:
            raise OSError("No space left on device")
        return real_write(self, data)

    monkeypatch.setattr(Path, "write_bytes", fake_write)
    state = asyncio.run(pipeline.run_job(state))
    assert state["status"] == "error"
    assert "磁盘" in state["message"]


def test_queue_tick_clears_pause_flag(tmp_path, monkeypatch):
    """S4 修复验证：排队自动续做时必须清掉全局暂停标志（之前是局部变量导致没清掉）。"""
    book = tmp_path / "书己.txt"
    book.write_text("第0001章 测试\n正文。\n", encoding="utf-8")
    monkeypatch.setattr(pipeline, "STATE_FILE", tmp_path / "runtime" / "当前任务.json")
    monkeypatch.setattr(pipeline, "OUTPUT_ROOT", tmp_path / "输出")
    monkeypatch.setattr(pipeline, "LOG_FILE", tmp_path / "runtime" / "生成日志.txt")
    monkeypatch.setattr(pipeline, "TASKS_DIR", tmp_path / "runtime" / "任务记录")
    monkeypatch.setattr(pipeline, "QUEUE_FILE", tmp_path / "runtime" / "队列.txt")
    monkeypatch.setattr(pipeline, "_pause", True)  # 模拟遗留的暂停标志

    # 准备一本"被中断"的暂停书，并在队列里
    state = pipeline.plan_job(str(book), 1, "fake", "v")
    state["status"] = "paused"
    state["message"] = "上次生成被中断了（服务重启或电脑关机）。点“继续生成”接着做，做完的段不会重做。"
    pipeline.save_state(state)
    pipeline.enqueue([str(book)])

    # run_job 换成空操作，只看标志和状态
    async def noop(state):
        return state

    monkeypatch.setattr(pipeline, "run_job", noop)
    asyncio.run(pipeline.queue_tick())
    assert pipeline._pause is False  # 修复点：全局标志真的被清掉
    data = json.loads(pipeline.STATE_FILE.read_text(encoding="utf-8"))
    assert data["status"] == "待开始"
