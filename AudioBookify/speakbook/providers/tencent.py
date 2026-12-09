"""腾讯云 语音合成（官方 SDK）。

- 用 .env 里的 TENCENT_SECRET_ID / TENCENT_SECRET_KEY
- 接口：tts.tencentcloudapi.com 的 TextToVoice，返回 base64 的 mp3
- 单次最多 150 字：这里按句子切成小块，依次合成后拼成一段 mp3
- 不同音色支持的采样率不同，自动从 24000 降到 16000、8000 重试
"""

import base64
import json
import uuid
from pathlib import Path

from tencentcloud.common import credential
from tencentcloud.common.profile.client_profile import ClientProfile
from tencentcloud.common.profile.http_profile import HttpProfile
from tencentcloud.tts.v20190823 import models, tts_client

from .. import config
from ..segments import split_sentences
from .base import TTSProvider, Voice

PRESET_VOICES = ["1001", "1002", "101001", "101002", "301030", "301031"]  # 精品/大模型/超自然三档
MAX_CHARS = 140


def _chunks(text: str) -> list[str]:
    """按句子切成不超过 MAX_CHARS 的小块。"""
    out, cur = [], ""
    for s in split_sentences(text):
        if len(cur) + len(s) > MAX_CHARS and cur:
            out.append(cur)
            cur = ""
        while len(s) > MAX_CHARS:  # 单句超长就硬切
            out.append(s[:MAX_CHARS])
            s = s[MAX_CHARS:]
        cur += s
    if cur:
        out.append(cur)
    return out


class TencentProvider(TTSProvider):
    name = "tencent"

    def available(self) -> bool:
        return bool(config.get("TENCENT_SECRET_ID") and config.get("TENCENT_SECRET_KEY"))

    async def list_voices(self) -> list[Voice]:
        if not self.available():
            return []
        return [Voice(provider=self.name, id=v, name=v) for v in PRESET_VOICES]

    def _synth_once(self, client, text: str, voice_id: str, speed: float = 1.0) -> bytes:
        last_err: Exception | None = None
        for rate in (24000, 16000, 8000):
            req = models.TextToVoiceRequest()
            req.from_json_string(
                json.dumps(
                    {
                        "Text": text,
                        "SessionId": str(uuid.uuid4()),
                        "VoiceType": int(voice_id),
                        "Codec": "mp3",
                        "SampleRate": rate,
                        "Speed": round(speed - 1, 1),  # 腾讯的语速：0 正常，备选音色按近似值换算
                        "Volume": 0,
                    },
                    ensure_ascii=False,
                )
            )
            try:
                resp = client.TextToVoice(req)
                if not resp.Audio:
                    raise RuntimeError("腾讯云接口没有返回音频")
                return base64.b64decode(resp.Audio)
            except Exception as e:
                if "SampleRate" in str(e):
                    last_err = e
                    continue
                raise
        raise RuntimeError(f"腾讯云接口失败：{last_err}")

    async def synthesize(self, text: str, voice_id: str, out_path: str | Path, speed: float = 1.0) -> Path:
        sid = config.get("TENCENT_SECRET_ID")
        skey = config.get("TENCENT_SECRET_KEY")
        if not (sid and skey):
            raise RuntimeError("还没有在 .env 里配置腾讯云的 SecretId / SecretKey")

        cred = credential.Credential(sid, skey)
        profile = ClientProfile(httpProfile=HttpProfile(endpoint="tts.tencentcloudapi.com"))
        client = tts_client.TtsClient(cred, "ap-guangzhou", profile)

        audio = bytearray()
        for piece in _chunks(text):
            audio += self._synth_once(client, piece, voice_id, speed)

        out = Path(out_path)
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_bytes(bytes(audio))
        return out
