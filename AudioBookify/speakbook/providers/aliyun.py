"""阿里云百炼 语音合成（qwen3-tts-flash）。

- POST https://dashscope.aliyuncs.com/api/v1/services/aigc/multimodal-generation/generation
- 请求头 Authorization: Bearer <ALIYUN_API_KEY>
- 返回 output.audio.url，再下载音频
- qwen3-tts-flash 目前实际返回 wav；这里按文件头判断，扩展名跟着改
"""

import json
from pathlib import Path

import requests

from .. import config
from .base import TTSProvider, Voice

API = "https://dashscope.aliyuncs.com/api/v1/services/aigc/multimodal-generation/generation"
MODEL = "qwen3-tts-flash"

# 常用音色（完整列表见百炼文档“音色列表”）
PRESET_VOICES = ["Cherry", "Serena", "Ethan", "Chelsie"]


def _save(audio: bytes, out_path: str | Path) -> Path:
    """按文件头判断格式，存成 mp3 或 wav。"""
    out = Path(out_path)
    if audio[:4] == b"RIFF":
        out = out.with_suffix(".wav")
    else:
        out = out.with_suffix(".mp3")
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_bytes(audio)
    return out


class AliyunProvider(TTSProvider):
    name = "aliyun"

    def available(self) -> bool:
        return bool(config.get("ALIYUN_API_KEY"))

    async def list_voices(self) -> list[Voice]:
        if not self.available():
            return []
        return [Voice(provider=self.name, id=v, name=v) for v in PRESET_VOICES]

    async def synthesize(self, text: str, voice_id: str, out_path: str | Path) -> Path:
        key = config.get("ALIYUN_API_KEY")
        if not key:
            raise RuntimeError("还没有在 .env 里配置 ALIYUN_API_KEY")

        body = {
            "model": MODEL,
            "input": {"text": text, "voice": voice_id},
            "parameters": {"format": "mp3"},
        }
        r = requests.post(
            API,
            headers={"Authorization": f"Bearer {key}", "Content-Type": "application/json"},
            data=json.dumps(body, ensure_ascii=False).encode("utf-8"),
            timeout=120,
        )
        if r.status_code != 200:
            raise RuntimeError(f"阿里接口返回 {r.status_code}：{r.text[:200]}")
        data = r.json()
        url = ((data.get("output") or {}).get("audio") or {}).get("url")
        if not url:
            raise RuntimeError(f"阿里接口没有返回音频地址：{str(data)[:200]}")

        audio = requests.get(url, timeout=120).content
        if not audio:
            raise RuntimeError("阿里返回的音频是空的")
        return _save(audio, out_path)
