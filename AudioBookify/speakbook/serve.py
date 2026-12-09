"""启动服务：自动找空闲端口，端口号写进 runtime/端口.txt 供启动脚本使用。

用 pythonw.exe（无窗口）运行时，日志写进 runtime/服务日志.txt。
停止服务：双击 停止.bat。
"""

import socket
import sys
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))  # 直接跑本文件时，保证能 import speakbook

PORT_FILE = ROOT / "runtime" / "端口.txt"
LOG_FILE = ROOT / "runtime" / "服务日志.txt"

# pythonw 下没有标准输出，接到底部日志文件，uvicorn 的日志也能落盘
if sys.stdout is None or sys.stderr is None:
    PORT_FILE.parent.mkdir(exist_ok=True)
    log = open(LOG_FILE, "a", encoding="utf-8", buffering=1)
    sys.stdout = log
    sys.stderr = log

import uvicorn


def find_free_port(start: int = 8010, tries: int = 20) -> int:
    """从 8010 开始找第一个能绑定的端口。"""
    for port in range(start, start + tries):
        with socket.socket() as s:
            try:
                s.bind(("127.0.0.1", port))
                return port
            except OSError:
                continue
    raise SystemExit(f"{start} 到 {start + tries - 1} 都被占用，请关掉一些程序再试")


def main() -> None:
    port = find_free_port()
    PORT_FILE.parent.mkdir(exist_ok=True)
    PORT_FILE.write_text(str(port), encoding="ascii")
    print(f"[{datetime.now():%m-%d %H:%M:%S}] 服务启动：http://127.0.0.1:{port}")
    uvicorn.run("speakbook.web.app:app", host="127.0.0.1", port=port)


if __name__ == "__main__":
    main()
