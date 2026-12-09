"""微软 Edge 人声：不花钱的备选，不需要密钥。非官方接口，可能失效。"""

from pathlib import Path

import edge_tts

from .base import TTSProvider, Voice


class EdgeProvider(TTSProvider):
    name = "edge"

    def available(self) -> bool:
        return True

    async def list_voices(self) -> list[Voice]:
        voices = await edge_tts.list_voices()
        return [
            Voice(provider=self.name, id=v["ShortName"], name=v["Locale"])
            for v in voices
            if str(v["Locale"]).startswith("zh")
        ]

    async def synthesize(self, text: str, voice_id: str, out_path: str | Path, speed: float = 1.0) -> Path:
        out = Path(out_path)
        out.parent.mkdir(parents=True, exist_ok=True)
        rate = f"{round((speed - 1) * 100):+d}%"
        await edge_tts.Communicate(text, voice_id, rate=rate).save(str(out))
        return out
