"""生成噪音/干扰素材。

「有噪音」这一档用音箱自己放故事来制造干扰——这最接近真实场景（孩子听故事时喊唤醒词），
同时也顺带考验了自播放回声对唤醒的影响。

用法:
    python gen_noise.py
"""

import asyncio
import os
import sys

import edge_tts

HERE = os.path.dirname(os.path.abspath(__file__))
OUT_DIR = os.path.join(HERE, "noise")

# 原创短故事，避免版权问题；语速放慢一点，更像讲故事
STORY = (
    "从前有一只小刺猬，住在一片安静的树林里。它最喜欢做的事情，就是在秋天的下午，"
    "把落叶一片一片地堆起来，堆成一座小山。有一天，小刺猬发现自己的小山上，"
    "多了一个圆圆的洞。它想，是谁住在里面呢？它轻轻地敲了敲，"
    "洞里传出一个很小的声音说：我是小松鼠，外面要下雨了，我想借你的小山躲一躲。"
    "小刺猬说，那我们一起把山堆得更高一点吧。于是它们一起搬叶子，"
    "一片，两片，三片，一直搬到天黑。雨下起来了，可是小山的下面，又暖和又干燥。"
    "小松鼠说，谢谢你，小刺猬。小刺猬说，不客气，明天我们还可以再堆一座更大的山。"
    "就这样，它们听着雨声，慢慢地睡着了。"
)

VOICE = "zh-CN-YunxiNeural"
RATE = "-8%"


def main():
    os.makedirs(OUT_DIR, exist_ok=True)
    out = os.path.join(OUT_DIR, "story.mp3")

    async def run():
        comm = edge_tts.Communicate(STORY, VOICE, rate=RATE)
        buf = bytearray()
        async for chunk in comm.stream():
            if chunk["type"] == "audio":
                buf.extend(chunk["data"])
        return bytes(buf)

    data = asyncio.run(run())
    if not data:
        print("TTS 返回空数据", file=sys.stderr)
        return 1
    with open(out, "wb") as f:
        f.write(data)
    print(f"故事: {out}  {len(data)} bytes")
    return 0


if __name__ == "__main__":
    sys.exit(main())
