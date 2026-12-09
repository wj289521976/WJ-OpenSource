"""生成管线：把一本书逐段做成音频（F06 生成、F07 进度和续做、F08 费用保护、F09 失败处理）。

状态保存在 runtime/当前任务.json，每做完一段就落盘一次：
- 程序或电脑中断后，再点一次开始（同一本书），做好的段不会重做。
- 单块失败自动重试 3 次，仍失败就记下来跳过，做完后列表里能看到。
- 生成期间调用系统的"别休眠"标记（F13），做完自动解除。
"""

import asyncio
import ctypes
import json
import os
import re
from datetime import datetime
from pathlib import Path

from .cover import make_cover
from .segments import pack_sentences, group_detailed, target_chars
from .textbook import load_book
from .providers.edge import EdgeProvider
from .providers.tencent import TencentProvider

ROOT = Path(__file__).resolve().parent.parent
OUTPUT_ROOT = ROOT / "输出"
STATE_FILE = ROOT / "runtime" / "当前任务.json"
LOG_FILE = ROOT / "runtime" / "生成日志.txt"
TASKS_DIR = ROOT / "runtime" / "任务记录"

# 每家一次合成的字数上限：腾讯在它自己的模块里已经按 140 字分块，Edge 在这里按 800 字分块
BLOCK_LIMITS = {"edge": 800, "tencent": 10**9}
PRICES = {"edge": 0.0, "tencent": 1.2}  # 元/万字符（腾讯按大模型 101001 的价格）
PROVIDERS = {"edge": EdgeProvider, "tencent": TencentProvider}  # 测试时可以换成假的


def _keep_awake(on: bool) -> None:
    """F13：生成期间请 Windows 别自动睡眠（屏幕可以关）。非 Windows 或失败就跳过。"""
    try:
        flags = 0x80000000  # ES_CONTINUOUS
        if on:
            flags |= 0x00000001  # ES_SYSTEM_REQUIRED：系统别睡
        ctypes.windll.kernel32.SetThreadExecutionState(flags)
    except Exception:
        pass

_pause = False  # 页面点“暂停”后置 True，做完当前段就停下

# 连续失败多少段就认定“不是偶发”，停下来等用户检查（S4 加固）
MAX_CONSECUTIVE_FAILURES = 5

# 这些错误说明不是网络抖动，而是额度/磁盘问题，重试也没用（S4 加固）
QUOTA_HINTS = ("pkgexhausted", "quota", "insufficient", "balance", "arrear", "额度", "余额", "欠费")
DISK_HINTS = ("no space", "disk full", "磁盘空间", "空间不足")


def is_quota_error(message: str) -> bool:
    text = message.lower()
    return any(h in text for h in QUOTA_HINTS)


def is_disk_error(message: str) -> bool:
    text = message.lower()
    return any(h in text for h in DISK_HINTS)


def log(message: str) -> None:
    LOG_FILE.parent.mkdir(exist_ok=True)
    with open(LOG_FILE, "a", encoding="utf-8") as f:
        f.write(f"[{datetime.now():%m-%d %H:%M:%S}] {message}\n")


def load_state() -> dict | None:
    if not STATE_FILE.exists():
        return None
    try:
        return json.loads(STATE_FILE.read_text(encoding="utf-8"))
    except (json.JSONDecodeError, OSError):
        return None


def state_file_for(book_file: str) -> Path:
    """每本书各存一份进度记录（按文件路径的指纹），互不覆盖。"""
    import hashlib

    key = hashlib.md5(str(Path(book_file).resolve()).lower().encode("utf-8")).hexdigest()[:12]
    TASKS_DIR.mkdir(parents=True, exist_ok=True)
    return TASKS_DIR / f"{key}.json"


def load_book_state(book_file: str) -> dict | None:
    """读这本书自己的进度记录；没有就返回 None。"""
    p = state_file_for(book_file)
    if not p.exists():
        return None
    try:
        return json.loads(p.read_text(encoding="utf-8"))
    except (json.JSONDecodeError, OSError):
        return None


def mark_interrupted() -> None:
    """服务启动时调用：上次没跑完的任务（进程已不在）标成已暂停，避免一直显示“正在生成”。"""
    files = []
    if STATE_FILE.exists():
        files.append(STATE_FILE)
    if TASKS_DIR.exists():
        files.extend(TASKS_DIR.glob("*.json"))
    for f in files:
        try:
            data = json.loads(f.read_text(encoding="utf-8"))
        except (json.JSONDecodeError, OSError):
            continue
        if data.get("status") == "running":
            data["status"] = "paused"
            data["message"] = "上次生成被中断了（服务重启或电脑关机）。点“继续生成”接着做，做完的段不会重做。"
            try:
                f.write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")
                if data.get("book_file"):  # 同步写一份这本书自己的记录
                    state_file_for(data["book_file"]).write_text(
                        json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8"
                    )
            except OSError:
                pass


def save_state(state: dict) -> None:
    """先写临时文件再改名，防止写一半断电把进度文件写坏；同时更新这本书自己的记录。"""
    state["updated"] = datetime.now().strftime("%m-%d %H:%M:%S")
    STATE_FILE.parent.mkdir(exist_ok=True)
    tmp = STATE_FILE.with_suffix(".tmp")
    tmp.write_text(json.dumps(state, ensure_ascii=False, indent=1), encoding="utf-8")
    os.replace(tmp, STATE_FILE)
    try:  # 每本书各留一份，点哪本就查哪本的进度
        state_file_for(state["book_file"]).write_text(
            json.dumps(state, ensure_ascii=False, indent=1), encoding="utf-8"
        )
    except OSError:
        pass


def chapter_of(book, para: int):
    """段落下标属于哪一章。"""
    for c in book.chapters:
        end = c.end if c.end else len(book.paragraphs)
        if c.start <= para < end:
            return c.number
    return None


def plan_job(file: str, minutes: float, voice_provider: str, voice_id: str, speed: float = 1.0) -> dict:
    """算出任务计划：段列表、章节归属、输出目录。这一步不花钱。"""
    if not (1 <= minutes <= 120):
        raise ValueError("每段时长要在 1 到 120 分钟之间")
    if not (0.7 <= speed <= 1.5):
        raise ValueError("语速要在 0.7 到 1.5 倍之间")
    book = load_book(file)
    chars = target_chars(minutes)
    segs = group_detailed(book.paragraphs, chars)
    state = {
        "book_file": str(Path(file).resolve()),
        "book_name": book.name,
        "voice_provider": voice_provider,
        "voice_id": voice_id,
        "speed": speed,
        "minutes": minutes,
        "output_dir": str(OUTPUT_ROOT / book.name),
        "price_yuan_per_wan": PRICES.get(voice_provider, 0.0),
        "created": datetime.now().strftime("%m-%d %H:%M:%S"),
        "updated": "",
        "status": "待开始",
        "message": "",
        "total": len(segs),
        "done": 0,
        "cost_yuan": 0.0,
        "max_yuan": None,
        "segments": [
            {
                "index": s.index,
                "chapter": chapter_of(book, s.start_para),
                "chars": len(re.sub(r"\s", "", s.text)),
                "status": "待生成",
                "error": "",
            }
            for s in segs
        ],
    }
    return state


async def run_job(state: dict) -> dict:
    """逐段生成。完成段不重做；单块失败重试 3 次；费用到上限就停。生成期间系统不休眠（F13）。"""
    provider = PROVIDERS[state["voice_provider"]]()
    if not provider.available():
        state["status"] = "error"
        state["message"] = "这家语音还没配好密钥，去 .env 里检查。"
        save_state(state)
        return state

    _keep_awake(True)
    try:
        await _run_segments(state, provider)
    finally:
        _keep_awake(False)
        save_state(state)
    return state


async def _run_segments(state: dict, provider) -> None:
    limit = BLOCK_LIMITS.get(state["voice_provider"], 800)
    book = load_book(state["book_file"])
    segs = group_detailed(book.paragraphs, target_chars(state["minutes"]))
    speed = state.get("speed", 1.0)
    out = Path(state["output_dir"])
    out.mkdir(parents=True, exist_ok=True)
    state["status"] = "running"
    state["message"] = ""
    save_state(state)

    price = state["price_yuan_per_wan"]
    for seg in segs:
        info = state["segments"][seg.index - 1]
        if info["status"] == "完成":  # F07：续做时不重做
            continue
        if _pause:
            state["status"] = "paused"
            state["message"] = "已暂停。点“继续生成”接着做，做完的段不会重做。"
            save_state(state)
            return
        if state.get("max_yuan") and state["cost_yuan"] >= state["max_yuan"]:
            state["status"] = "paused"
            state["message"] = f"花费到上限（约 {state['cost_yuan']} 元），已停下。"
            save_state(state)
            return

        blocks = pack_sentences(seg.text, limit)
        audio = bytearray()
        error = ""
        quota_stop = False
        for block in blocks:
            data = None
            for attempt in range(3):  # F09：重试 3 次，间隔 2/5/10 秒
                try:
                    tmp_path = await provider.synthesize(
                        block, state["voice_id"], out / f"_tmp_{seg.index}.mp3", speed=speed
                    )
                    data = Path(tmp_path).read_bytes()
                    break
                except Exception as e:  # noqa: BLE001 —— 失败原因要记下来
                    error = str(e)[:200]
                    log(f"第 {seg.index} 段第 {attempt + 1} 次尝试失败：{error}")
                    if is_quota_error(error):
                        quota_stop = True  # 额度/余额问题，重试没用
                        break
                    if attempt < 2:
                        await asyncio.sleep([2, 5, 10][attempt])
            if quota_stop or data is None:
                break
            audio += data

        if quota_stop:
            state["status"] = "error"
            state["message"] = "语音服务的额度或余额用完了，已停下。充值或换成免费音色后点“继续生成”，做完的段不会重做。"
            save_state(state)
            return

        if not audio:
            info["status"] = "失败"
            info["error"] = error or "没有返回音频"
            log(f"第 {seg.index} 段最终失败，跳过。")
            save_state(state)
            # S4：连续失败太多说明网络或服务出了大问题，停下来等用户检查
            recent = state["segments"][: seg.index]
            tail = [x for x in recent if x["status"] != "完成"][-MAX_CONSECUTIVE_FAILURES:]
            if len(tail) == MAX_CONSECUTIVE_FAILURES and all(x["status"] == "失败" for x in tail):
                state["status"] = "error"
                state["message"] = (
                    f"连续 {MAX_CONSECUTIVE_FAILURES} 段失败，可能是网络断了或语音服务连不上。"
                    "已停下，检查网络后点“继续生成”，做完的段不会重做。"
                )
                save_state(state)
                return
            continue

        try:
            (out / f"{seg.index:03d}.mp3").write_bytes(bytes(audio))
        except OSError as e:  # S4：磁盘满或文件被占用时给出人话提示
            msg = str(e)
            if is_disk_error(msg):
                state["status"] = "error"
                state["message"] = "磁盘空间不足，写不进去了。清理磁盘后点“继续生成”，做完的段不会重做。"
            else:
                state["status"] = "error"
                state["message"] = "音频文件写不进去（可能被播放器占用或没有权限）。关掉占用的程序后点“继续生成”。"
            log(f"第 {seg.index} 段写文件失败：{msg[:200]}")
            save_state(state)
            return
        Path(out / f"_tmp_{seg.index}.mp3").unlink(missing_ok=True)
        info["status"] = "完成"
        info["error"] = ""
        state["done"] = sum(1 for s in state["segments"] if s["status"] == "完成")
        done_chars = sum(s["chars"] for s in state["segments"] if s["status"] == "完成")
        state["cost_yuan"] = round(done_chars / 10000 * price, 2)
        save_state(state)

    state["done"] = sum(1 for s in state["segments"] if s["status"] == "完成")
    failed = [s for s in state["segments"] if s["status"] == "失败"]
    if failed:
        state["status"] = "done_with_failed"
        state["message"] = f"生成完成，但有 {len(failed)} 段失败：第 {('、'.join(str(s['index']) for s in failed))} 段。"
    else:
        state["status"] = "done"
        state["message"] = "全部完成！把输出文件夹传到手机就能听了。"
        try:  # F16：给成品画一张封面（失败不影响成品）
            make_cover(state["book_name"], Path(state["output_dir"]) / "封面.jpg")
        except Exception as e:  # noqa: BLE001
            log(f"封面生成失败（不影响成品）：{e}")
    save_state(state)
    return state


# ---------- 排队：一本书做完自动开始下一本（S5 期间的夜间无人值守） ----------

QUEUE_FILE = ROOT / "runtime" / "队列.txt"


def load_queue() -> list[str]:
    if not QUEUE_FILE.exists():
        return []
    return [line.strip() for line in QUEUE_FILE.read_text(encoding="utf-8").splitlines() if line.strip()]


def save_queue(files: list[str]) -> None:
    QUEUE_FILE.parent.mkdir(exist_ok=True)
    QUEUE_FILE.write_text("\n".join(files), encoding="utf-8")


def enqueue(files: list[str]) -> list[str]:
    q = load_queue()
    for f in files:
        if f not in q:
            q.append(f)
    save_queue(q)
    return q


async def queue_tick(default_minutes: float = 10) -> None:
    """队首该开始时就开始。由服务后台每 20 秒调一次，重启后也自动续上。"""
    q = load_queue()
    if not q:
        return
    state = load_state()
    if state:
        st = state.get("status", "")
        if st == "running":
            return
        if st == "paused":
            # 只有“被中断”造成的暂停才自动续做；用户手动暂停就等他自己点
            if "中断" in (state.get("message") or ""):
                state["status"] = "待开始"
                state["message"] = ""
                save_state(state)
                globals()["_pause"] = False  # 清掉全局暂停标志
                asyncio.create_task(run_job(state))
            return
        if st == "error":
            return  # 额度/磁盘/连续失败：等用户处理，不擅自开始下一本
        if st in ("done", "done_with_failed"):
            if Path(q[0]).resolve() == Path(state["book_file"]).resolve():
                q = q[1:]
                save_queue(q)
            if not q:
                return
    f = q[0]
    bs = load_book_state(f)
    if bs and bs.get("status") == "done":
        save_queue(q[1:])  # 这本以前就做完了，跳过
        return
    if bs and bs.get("status") == "paused":
        state = bs
        state["status"] = "待开始"
        state["message"] = ""
    else:
        state = plan_job(f, default_minutes, "edge", "zh-CN-YunjianNeural", 1.0)
    save_state(state)
    globals()["_pause"] = False
    asyncio.create_task(run_job(state))
    log(f"排队开始下一本：{Path(f).name}")


