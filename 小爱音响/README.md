# 小宸AI · X08E 小爱触屏音箱改造

> 把一台 **Redmi 小爱触屏音箱 Pro 8（X08E）** 刷成可语音唤醒的 AI 音箱，接自建服务端，面向儿童学习场景。

## 这是什么

一台 2020 年的小米触屏音箱，官方系统封闭、只能用小爱同学。本项目做了三件事：

1. **刷机**：绕过 MTK DAA 下载认证，刷入小米工厂开发版，拿到 ADB root
2. **接大脑**：自建云服务端（ASR + LLM + TTS），替掉官方云
3. **做产品**：自研 Android 客户端「小宸AI」，支持本地语音唤醒

## 支持什么

- 语音唤醒「小宸小宸」（本地 sherpa-onnx KWS，不联网）
- 播放中可用「停一下」「等一下」「小宸小宸」打断
- 多轮连续对话
- 跨天长期记忆（按设备隔离，本地 sqlite 向量记忆）
- 儿童友好人设 + 内容安全护栏
- 全屏界面：时间 / 天气 / 对话文字
- 长回答单行跑马灯、话筒音量分
- 默认桌面 + 开机自启
- 界面 ⚙ 按钮跳系统 WiFi 配网

## 架构

```
设备（X08E，Android 9，已 root）
  └─ 小宸AI App（KWS 唤醒 + 录音 + Opus + WebSocket + UI）
        │  ws://<你的服务器>:8000/xiaozhi/v1/
        ▼
云服务器（xiaozhi-esp32-server）
  ├─ ASR：阿里百炼 Paraformer
  ├─ LLM：智谱 GLM
  ├─ TTS：EdgeTTS
  └─ 记忆：powermem（本地 sqlite）
```

## 目录结构

```
.
├── README.md
├── LICENSE                 MIT
├── .gitignore
├── 刷机步骤.md             # X08E 刷机流程（MTKClient + WinUSB）
├── docs/
│   └── 固件获取说明.md     # 固件去哪找、怎么校验
├── 04-云服务器/            # 服务端部署脚本（xiaozhi-esp32-server）
└── 07-客户端/              # Android 客户端（手工构建，无需 Gradle）
```

## 快速开始

### 0. 需要准备

- 一台 X08E（Redmi 小爱触屏音箱 Pro 8）
- 一台 Linux 云服务器（部署 xiaozhi-esp32-server）
- 大模型 / ASR 的 API Key（清单见 `04-云服务器/.env.example`）
- 构建环境：JDK 17 + Android SDK（platform 28 + build-tools 33.0.2）+ sherpa-onnx AAR + concentus
  （工具链可放项目根 `01-工具/`，或改构建脚本里的路径；详见 `07-客户端/README.md`）

### 1. 刷机

见 [`刷机步骤.md`](刷机步骤.md) 与 [`docs/固件获取说明.md`](docs/固件获取说明.md)。

> ⚠️ 刷机有风险（可能变砖、失去保修），操作前务必做全盘备份。

### 2. 部署服务端

在服务器上按 `04-云服务器/` 里的脚本部署 `xiaozhi-esp32-server`。配置 `.config.yaml` 时需要填：

- `websocket` → 你的服务端地址
- LLM（智谱 GLM）的 `api_key`
- ASR（阿里百炼）的 `api_key`

密钥清单见 [`04-云服务器/.env.example`](04-云服务器/.env.example) —— **不要把真实密钥提交到仓库**。

### 3. 构建并安装客户端

```powershell
cd 07-客户端
.\build.ps1 -App app-xiaochen -Out xiaochen.apk -WithSherpa -WithConcentus
adb install -r build\xiaochen.apk
adb shell pm grant com.xiaochen.client android.permission.RECORD_AUDIO
adb shell am start -S -n com.xiaochen.client/.MainActivity
```

安装前先在 `app-xiaochen/src/com/xiaochen/client/MainActivity.java` 顶部改好：

- `wsUrl`：你的服务端地址（默认占位 `ws://YOUR_SERVER_IP:8000/xiaozhi/v1/`）
- `deviceId`：你的设备 ID（默认占位 `AA:BB:CC:DD:EE:FF`）
- `token`：与服务端一致（默认 `test-token`）

唤醒词模型需推到设备 `/sdcard/xiaochen/kws-model/`，关键词定义见 `07-客户端/device-files/keywords.txt`。

## 关键技术点（踩坑记录）

- 唤醒必须用 `AudioSource.VOICE_COMMUNICATION`（硬件 AEC），否则播放时唤醒率大幅下降
- X08E（Android 9）没有 `audio/opus` 编码器，Opus 编解码改用纯 Java 的 **concentus**
- 下行音频实际是 16kHz；播放统一走 48kHz
- 打断走 KWS 关键词（能量/直接说话打断在硬件回音下不可行）
- 会话超时 120 秒；沉默阈值 2500ms

## 免责声明

刷机有风险，可能导致设备变砖、失去保修。本项目记录的是在个人设备上的实践，仅供参考。操作前请务必备份。

## License

MIT
