# 音频说书 · AudioBookify

> 把 TXT / Word(.docx) / 文字版 PDF 小说自动转成有声书的本地工具。
>
> All-in-one local audiobook builder: pick a novel (TXT/DOCX/PDF), set the segment length, and let it read the book aloud with a natural voice — chapter by chapter, ready for your phone.

把小说按你设定的时长切成一段一段（每段一个 MP3，在句子读完处断开），用接近真人的语音整本朗读，做完传到手机就能听。**所有处理都在本机完成，小说原文和成品不会上传到任何服务器。**

## 功能

- **三种格式**：TXT（自动认编码）、Word(.docx)、文字版 PDF（自动去页码、重拼跨行段落）
- **章节识别**：按"第X章"标题自动识别，导入时显示识别结果、缺号和空章提醒
- **人声可选**：默认微软 Edge 语音（免费、无需密钥）；也支持腾讯云大模型音色（配密钥即可）
- **试听**：用本书正文试听选定的音色
- **费用保护**：生成前确认预计花费；可设花费上限；额度用完立即停
- **断点续做**：每段做完即存进度，暂停/断网/关机后点"继续生成"，已完成段绝不重做
- **自动排队**：多本书加入队列，一本做完自动接下一本
- **成品规整**：每段一个 MP3 按序号命名，自动生成封面图，方便手机播放器识别

## 安装

需要 Windows 和 Python 3.12。

```bat
python -m venv .venv
.venv\Scripts\python -m pip install -r requirements.txt
copy .env.example .env   :: 不用付费语音可跳过
```

`.env` 里的密钥都是可选的：不填也能用 Edge 免费语音完整生成一本书。

## 启动

双击 `启动.bat`：服务在后台运行，浏览器自动打开控制页面。

停止：双击 `停止.bat`。

也可以手动启动：

```bat
.venv\Scripts\python speakbook\serve.py
```

## 使用流程

1. 左边书库选一本书（点"选择文件夹…"换书库位置）
2. 右边看章节识别结果、预计时长和花费
3. 试听人声，设定每段时长（1–120 分钟）、语速
4. 点"开始生成"并确认
5. 等进度条走完，点"打开输出文件夹"，把文件夹传到手机

## 支持的语音服务

| 服务 | 费用 | 说明 |
|---|---|---|
| 微软 Edge 语音 | 免费 | 默认。非官方接口，若失效请反馈 |
| 腾讯云 大模型音色 | 约 1.2 元/万字符 | 在 `.env` 配 SecretId/SecretKey |
| 火山引擎 豆包 | 已写接口 | 需开通服务 |

## 测试

```bat
.venv\Scripts\python -m pytest -q
```

## 目录结构

```
speakbook/        程序本体
  textbook.py     读 TXT/DOCX/PDF、认编码、认章节
  segments.py     切句子、按目标时长拼段
  pipeline.py     生成管线：进度、续做、费用保护、失败处理
  providers/      语音服务适配（edge / tencent / volc / aliyun）
  web/            本地网页界面
tools/            盲听样音工具
tests/            单元测试
```

## License

[MIT](LICENSE)
