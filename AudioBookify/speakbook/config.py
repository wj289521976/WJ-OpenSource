"""读取本机 .env 里的密钥。密钥只在内存里用，不打印、不写日志。"""

import os
from pathlib import Path

from dotenv import load_dotenv

# 项目根目录下的 .env
load_dotenv(Path(__file__).resolve().parent.parent / ".env")


def get(name: str) -> str:
    """取一个密钥；没配置就返回空字符串。

    容错：值里如果带着“SecretId:”这类前缀或引号，自动去掉。
    """
    value = os.environ.get(name, "").strip().strip('"').strip("'")
    if ":" in value:
        head, tail = value.split(":", 1)
        if head.strip().lower() in ("secretid", "secretkey", "api_key", "apikey", "key"):
            value = tail.strip().strip('"').strip("'")
    return value
