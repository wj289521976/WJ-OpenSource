"""火山引擎 豆包语音合成模型 3.0（Seed TTS 3.0）。

接口要点（2026-12 按开源项目 legado-tts-server 的接口测试和官方文档核对）：
- POST https://voice.cn-beijing.volces.com/api/v3/text-to-speech/{音色}/streaming
- 请求头带 X-Api-Key（.env 里的 VOLC_API_KEY）
- 返回是逐行的 JSON：event=audio 时 audio 字段是 base64 音频片段，event=final 表示结束
"""

import base64
import json
import uuid
from pathlib import Path
from urllib.parse import quote

import requests

from .. import config
from .base import TTSProvider, Voice

API = "https://voice.cn-beijing.volces.com/api/v3/text-to-speech/{voice}/streaming"
MODEL_ID = "doubao-seed-tts-3.0"

# 常用音色（完整列表在火山控制台“音色列表-TTS3.0”）
PRESET_VOICES = [
    "multi_female_tuanzi_v3_uranus_bigtts",
]


class VolcProvider(TTSProvider):
    name = "volc"

    def available(self) -> bool:
        return bool(config.get("VOLC_API_KEY"))

    async def list_voices(self) -> list[Voice]:
        if not self.available():
            return []
        return [Voice(provider=self.name, id=v, name=v) for v in PRESET_VOICES]

    async def synthesize(self, text: str, voice_id: str, out_path: str | Path) -> Path:
        key = config.get("VOLC_API_KEY")
        if not key:
            raise RuntimeError("还没有在 .env 里配置 VOLC_API_KEY")

        url = API.format(voice=quote(voice_id, safe=""))
        headers = {
            "X-Api-Key": key,
            "Content-Type": "application/json",
            "X-Request-Id": str(uuid.uuid4()),
        }
        body = {
            "text": text,
            "session_id": str(uuid.uuid4()),
            "model_id": MODEL_ID,
            "output_format": {"format": "mp3", "sample_rate": 24000, "bit_rate": 64000},
        }

        audio = bytearray()
        with requests.post(url, headers=headers, json=body, stream=True, timeout=300) as r:
            if r.status_code != 200:
                raise RuntimeError(f"火山接口返回 {r.status_code}：{r.text[:200]}")
            for line in r.iter_lines():
                if not line:
                    continue
                try:
                    event = json.loads(line)
                except json.JSONDecodeError:
                    continue
                if event.get("event") == "audio" and event.get("audio"):
                    audio += base64.b64decode(event["audio"])
                elif event.get("event") == "final":
                    break

        if not audio:
            raise RuntimeError("火山接口没有返回音频")
        out = Path(out_path)
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_bytes(bytes(audio))
        return out
