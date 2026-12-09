"""网页界面：S2。选书（可自选书库文件夹）、预览、试听、生成、进度。"""

import asyncio
import os
import subprocess
import sys
from pathlib import Path

from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from .. import __version__, pipeline
from ..providers import ALL_PROVIDERS
from ..textbook import load_book

STATIC = Path(__file__).parent / "static"
ROOT = Path(__file__).resolve().parents[2]
LIBRARY_DEFAULT = ROOT / "资料库"  # 默认书库：递归列出里面的 TXT
RUNTIME = ROOT / "runtime"
SAVED_LIBRARY = RUNTIME / "书库.txt"  # 用户选过的书库文件夹，记住下次还用

# 音色只放定案的两家（决定 004）
VOICES = [
    {"provider": "edge", "id": "zh-CN-YunjianNeural", "label": "Edge 云健（主用，免费）"},
    {"provider": "tencent", "id": "101001", "label": "腾讯大模型（备选，1.2 元/万字符）"},
]

# 朗读速度估算和各音色的单价（开发方案 4.2 节）
CHARS_PER_SECOND = 4.4
PRICES = {
    "edge": ("Edge 云健（主用，免费）", 0.0),
    "tencent": ("腾讯大模型（备选）", 1.2),  # 元/万字符
}

app = FastAPI(title="音频说书", version=__version__)
app.mount("/static", StaticFiles(directory=STATIC), name="static")


@app.middleware("http")
async def no_cache_static(request, call_next):
    """禁止浏览器缓存静态文件，确保刷新就能看到最新界面。"""
    response = await call_next(request)
    if request.url.path.startswith("/static") or request.url.path == "/":
        response.headers["Cache-Control"] = "no-cache, no-store, must-revalidate"
    return response


@app.on_event("startup")
async def _on_start():
    pipeline.mark_interrupted()
    asyncio.create_task(_queue_loop())


async def _queue_loop():
    """后台每 20 秒看一眼队列：上一本做完了就自动开始下一本。"""
    await asyncio.sleep(3)
    while True:
        try:
            await pipeline.queue_tick()
        except Exception as e:  # noqa: BLE001 —— 队列出错不能把服务带崩
            pipeline.log(f"队列检查出错：{e}")
        await asyncio.sleep(20)


@app.get("/")
def index() -> FileResponse:
    return FileResponse(STATIC / "index.html", headers={"Cache-Control": "no-cache, no-store, must-revalidate"})


@app.get("/api/health")
def health() -> dict:
    providers = []
    for cls in ALL_PROVIDERS:
        p = cls()
        providers.append({"name": p.name, "available": p.available()})
    return {"status": "ok", "version": __version__, "providers": providers}


def current_library() -> Path:
    """当前书库：用户选过的优先，没选过就用默认的资料库。"""
    if SAVED_LIBRARY.exists():
        saved = SAVED_LIBRARY.read_text(encoding="utf-8").strip()
        if saved and Path(saved).exists():
            return Path(saved)
    return LIBRARY_DEFAULT


@app.get("/api/books")
def books() -> dict:
    """列出书库文件夹（含子文件夹）里的 TXT。"""
    d = current_library()
    items = []
    if d.exists():
        for p in sorted(d.rglob("*")):
            if p.suffix.lower() not in (".txt", ".docx", ".pdf"):
                continue
            if p.name.startswith("~$") or p.stat().st_size == 0:
                continue
            items.append({
                "file": str(p),
                "name": p.stem,
                "size_kb": round(p.stat().st_size / 1024),
            })
    return {"dir": str(d), "books": items}


@app.post("/api/pick-folder")
def pick_folder() -> dict:
    """弹出 Windows 的选文件夹窗口（弹在用户自己的屏幕上），选完记住。"""
    pythonw = ROOT / ".venv" / "Scripts" / "pythonw.exe"
    exe = str(pythonw) if pythonw.exists() else sys.executable
    script = str(ROOT / "speakbook" / "pick_folder.py")
    try:
        r = subprocess.run(
            [exe, script], capture_output=True, text=True, encoding="utf-8", timeout=300
        )
    except subprocess.TimeoutExpired:
        return {"folder": None, "message": "太久没选，已取消。"}
    folder = (r.stdout or "").strip()
    if not folder:
        return {"folder": None, "message": "没有选择文件夹。"}
    if not Path(folder).exists():
        return {"folder": None, "message": "选的文件夹不存在。"}
    SAVED_LIBRARY.parent.mkdir(exist_ok=True)
    SAVED_LIBRARY.write_text(folder, encoding="utf-8")
    return {"folder": folder}


class PreviewRequest(BaseModel):
    file: str


@app.post("/api/preview")
def preview(req: PreviewRequest) -> dict:
    """F03：导入并算预计时长、预计花费。原文件只读。"""
    p = Path(req.file)
    if not p.exists():
        raise HTTPException(status_code=404, detail="找不到这个文件：可能被移动或删除了")
    try:
        book = load_book(p)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))

    hours = book.cjk_count / CHARS_PER_SECOND / 3600
    costs = {
        key: {
            "label": label,
            "yuan": round(book.char_count / 10000 * price, 2),
        }
        for key, (label, price) in PRICES.items()
    }
    first_titles = [c.title for c in book.chapters[:5]]
    return {
        "name": book.name,
        "encoding": book.encoding,
        "format": p.suffix.lower().lstrip("."),
        "chapters": len(book.chapters),
        "recognition": {
            "recognized": len(book.chapters) > 0,
            "note": (
                f"按“第X章”标题识别出 {len(book.chapters)} 章"
                if book.chapters
                else "没识别出章节标题（需要“第X章”这种格式），会当作整本书生成，段与章的对应表为空"
            ),
        },
        "first_chapter": book.chapters[0].number if book.chapters else None,
        "last_chapter": book.chapters[-1].number if book.chapters else None,
        "gap_numbers": book.gap_numbers,
        "empty_chapters": book.empty_chapters,
        "cjk_count": book.cjk_count,
        "hours": round(hours, 2),
        "costs": costs,
        "first_titles": first_titles,
    }

@app.get("/api/voices")
def voices() -> dict:
    return {"voices": VOICES}


class AuditionRequest(BaseModel):
    file: str
    provider: str = "edge"
    voice_id: str = "zh-CN-YunjianNeural"


@app.post("/api/audition")
async def audition(req: AuditionRequest) -> FileResponse:
    """F04：用选的音色读本书开头的一小段（150 字左右），返回音频。"""
    p = Path(req.file)
    if not p.exists():
        raise HTTPException(status_code=404, detail="找不到这个文件")
    book = load_book(p)
    sample = "".join(book.paragraphs[:3])[:150]
    if not sample:
        raise HTTPException(status_code=400, detail="这本书没有可读的正文")
    providers = {cls.name: cls for cls in ALL_PROVIDERS}
    provider = providers.get(req.provider)
    if provider is None or not provider().available():
        raise HTTPException(status_code=400, detail="这家语音还不能用（没配密钥或已失效）")
    out = RUNTIME / "试听.mp3"
    await provider().synthesize(sample, req.voice_id, out)
    return FileResponse(out, media_type="audio/mpeg", filename="试听.mp3")


class StartRequest(BaseModel):
    file: str
    minutes: float = 10
    speed: float = 1.0
    voice_provider: str = "edge"
    voice_id: str = "zh-CN-YunjianNeural"
    max_yuan: float | None = None
    confirm: bool = False
    resume: bool = False


@app.post("/api/start")
async def start(req: StartRequest) -> dict:
    """F06：开始生成。同一时间只允许一个任务在跑。"""
    current = pipeline.load_state()
    if current and current.get("status") == "running":
        raise HTTPException(status_code=409, detail="已经有一个生成任务在跑了，等它完成或暂停。")

    # 点“继续生成”的书不是队列队首时，先把队首挪走，避免它之后又被自动开始
    if req.resume and pipeline.load_queue():
        q = pipeline.load_queue()
        queue_head = Path(q[0]).resolve() if q else None
        this_file = Path(req.file).resolve()
        if queue_head and queue_head != this_file:
            remaining = [f for f in q if Path(f).resolve() != this_file]
            remaining.append(str(queue_head))  # 被点的那本优先，队首挪到后面
            pipeline.save_queue(remaining)

    if req.resume:
        old = pipeline.load_book_state(req.file) or current
        if not old:
            raise HTTPException(status_code=400, detail="没有可以继续的任务。")
        if Path(old["book_file"]).resolve() != Path(req.file).resolve():
            raise HTTPException(status_code=400, detail="要继续的不是这本书。")
        state = old
        state["status"] = "待开始"
        state["message"] = ""
    else:
        try:
            state = pipeline.plan_job(req.file, req.minutes, req.voice_provider, req.voice_id, req.speed)
        except ValueError as e:
            raise HTTPException(status_code=400, detail=str(e))
    state["max_yuan"] = req.max_yuan
    pipeline.save_state(state)
    pipeline._pause = False  # 新任务或继续生成时，清掉上一次的暂停请求
    asyncio.create_task(pipeline.run_job(state))
    return {"started": True, "total": state["total"], "done": state["done"], "status": state["status"]}


@app.get("/api/status")
def status(file: str | None = None) -> dict:
    """按书查进度：带 file 就查这本书自己的记录，不带就查当前任务。"""
    state = pipeline.load_book_state(file) if file else pipeline.load_state()
    if not state:
        # 没有进度记录时，看看输出文件夹里是不是已经有以前生成的成品
        result: dict = {"status": "无任务"}
        if file:
            out = pipeline.OUTPUT_ROOT / Path(file).stem
            if out.exists():
                mp3s = sorted(out.glob("[0-9][0-9][0-9].mp3"))
                if mp3s:
                    result.update({
                        "output_dir": str(out),
                        "mp3_count": len(mp3s),
                        "has_cover": (out / "封面.jpg").exists(),
                    })
        return result
    return state


@app.post("/api/stop")
def stop() -> dict:
    """F07：暂停。做完当前这段就停，进度保留。"""
    pipeline._pause = True
    return {"ok": True, "message": "收到，做完当前这一段就暂停。"}


class OpenRequest(BaseModel):
    path: str


class DiscardRequest(BaseModel):
    file: str


@app.post("/api/discard")
def discard(req: DiscardRequest) -> dict:
    """删除这本书的生成进度和已生成的音频（原书 TXT 不动）。"""
    p = Path(req.file)
    if not p.exists():
        raise HTTPException(status_code=404, detail="找不到这本书")
    current = pipeline.load_state()
    if current and current.get("status") == "running" and Path(current["book_file"]).resolve() == p.resolve():
        raise HTTPException(status_code=409, detail="这本书正在生成，先暂停再删除。")

    out = pipeline.OUTPUT_ROOT / p.stem
    removed_audio = 0
    if out.exists():
        for f in out.iterdir():
            if f.is_file():
                f.unlink(missing_ok=True)
                removed_audio += 1
        try:
            out.rmdir()
        except OSError:
            pass

    record = pipeline.state_file_for(req.file)
    record.unlink(missing_ok=True)

    # 如果全局“当前任务”也是这本，一起清掉
    if current and Path(current["book_file"]).resolve() == p.resolve():
        pipeline.STATE_FILE.unlink(missing_ok=True)

    return {"ok": True, "removed_audio": removed_audio}


@app.post("/api/open-folder")
def open_folder(req: OpenRequest) -> dict:
    """F10：在资源管理器里打开输出文件夹。"""
    p = Path(req.path)
    if not p.exists():
        raise HTTPException(status_code=404, detail="文件夹不存在")
    os.startfile(str(p))  # noqa: S606 —— 只在用户自己的电脑上用
    return {"ok": True}
