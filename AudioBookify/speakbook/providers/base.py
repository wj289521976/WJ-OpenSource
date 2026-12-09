"""语音服务商的统一接口。换厂家只改这里的一个模块。"""

from dataclasses import dataclass
from pathlib import Path


@dataclass
class Voice:
    provider: str
    id: str
    name: str


class TTSProvider:
    """所有语音服务的共同接口。"""

    name = "base"

    def available(self) -> bool:
        """密钥和条件齐了没有。"""
        return False

    async def list_voices(self) -> list[Voice]:
        raise NotImplementedError

    async def synthesize(self, text: str, voice_id: str, out_path: str | Path, speed: float = 1.0) -> Path:
        """合成一段音频（speed 是倍速，1.0 正常），返回实际保存的文件路径。"""
        raise NotImplementedError
