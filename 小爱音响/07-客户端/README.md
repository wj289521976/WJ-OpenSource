# 07-客户端 · 小宸AI Android 客户端

自研安卓客户端：语音唤醒「小宸小宸」→ 录音 → 服务器 → 播放/显示，全程不碰屏幕。

## 目录

```
07-客户端/
├── app-xiaochen/           主客户端（com.xiaochen.client，纯 Java）
├── app-kws/                唤醒率测试 App（com.xiaochen.kwstest）
├── app-opustest/           Opus 编解码验证 App（com.xiaochen.opustest）
├── device-files/
│   └── keywords.txt        唤醒词/打断词定义（拼音声调 + @显示名）
├── build.ps1               通用构建脚本（javac → d8 → aapt2 → apksigner）
├── build-apk.ps1           旧版构建脚本（仅 app-kws）
└── verify/                 唤醒率测试工具链（Python 脚本，可选）
```

## 依赖工具链（自备）

构建脚本假定工具链放在项目根的 `01-工具/` 下（可改脚本里的路径）：

```
01-工具/
├── android/jdk/jdk-17.0.2/
├── android/sdk/build-tools/33.0.2/
├── android/sdk/platforms/android-28/android.jar
└── _tmp/
    ├── aar/classes.jar            sherpa-onnx 官方 Kotlin API
    ├── aar/jni/armeabi-v7a/*.so   sherpa-onnx 运行库
    └── dl/
        ├── kotlin-stdlib.jar
        └── concentus-1.0.2.jar    纯 Java Opus 编解码
```

- `verify/requirements.txt` 是 Python 测试脚本的依赖。

## 构建

```powershell
# 主客户端
.\build.ps1 -App app-xiaochen -Out xiaochen.apk -WithSherpa -WithConcentus

# 其他
.\build.ps1 -App app-kws -Out xiaochen-kws-test.apk -WithSherpa
.\build.ps1 -App app-opustest -Out xiaochen-opus-test.apk -WithConcentus
```

构建签名用的 debug keystore 会在首次构建时自动生成在 `_private/xiaochen-debug.keystore`（不入库）。

## 安装

```powershell
adb install -r build\xiaochen.apk
adb shell pm grant com.xiaochen.client android.permission.RECORD_AUDIO
adb shell pm grant com.xiaochen.client android.permission.READ_EXTERNAL_STORAGE
adb shell am start -S -n com.xiaochen.client/.MainActivity

# 调试 / 模拟唤醒（绕过真实唤醒词）
adb logcat -s XCHEN:I
adb shell am start -S -n com.xiaochen.client/.MainActivity --ez debugWake true
```

## 配置

在 `app-xiaochen/src/com/xiaochen/client/MainActivity.java` 顶部：

| 变量 | 说明 |
|---|---|
| `wsUrl` | 服务端地址，默认占位 `ws://YOUR_SERVER_IP:8000/xiaozhi/v1/` |
| `deviceId` | 设备 ID，默认占位 `AA:BB:CC:DD:EE:FF` |
| `token` | 与服务端一致，默认 `test-token` |

唤醒词模型放在设备 `/sdcard/xiaochen/kws-model/`；关键词定义见 `device-files/keywords.txt`。

## 关键约定

- **录音必须用 `MediaRecorder.AudioSource.VOICE_COMMUNICATION`**：用 `MIC` 时，音箱一播放音频，唤醒率会大幅下降。
- 设备是 **armeabi-v7a（32 位）**，任何 native 库只能用 32 位版本。
- 唤醒词定义在 `device-files/keywords.txt`，格式是「拼音声母 + 韵母（带声调）」，`@` 后面是显示名。
- `models/`、`build/`、`verify/` 的原始数据不入库（见根目录 `.gitignore`）。

## 已知坑

| 现象 | 原因 |
|---|---|
| `aapt2` 报 `Failed to stat ... android.jar` | 无害警告（路径含中文）；theme 仍能正确解析成资源 ID |
| PowerShell 脚本中文乱码/解析失败 | 脚本要存成 **UTF-8 with BOM**，Windows PowerShell 5.1 才能正确读取 |
| `adb pull` 报 cannot create file | 目标路径含中文；切到目标目录后用裸文件名 |
| `d8` 报 Unsupported source file type | d8 只吃 jar，不接受目录；先 `jar cf` 打包 |

## verify 测试工具链（可选）

`verify/` 下是唤醒率测试用的 Python 脚本（合成素材、播放驱动、统计、离线复算等），依赖见 `verify/requirements.txt`。其中 ADB 路径指向 `01-工具/platform-tools/adb.exe`，按你的环境调整即可。
