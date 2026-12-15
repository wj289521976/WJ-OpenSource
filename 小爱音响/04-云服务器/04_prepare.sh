#!/bin/bash
set -e
BASE=/opt/xiaozhi-server
cd $BASE

echo "=== 1) 拉取服务端镜像 (ghcr.nju.edu.cn 镜像源) ==="
time sudo docker pull ghcr.nju.edu.cn/xinnan-tech/xiaozhi-esp32-server:server_latest

echo "=== 2) 下载 SenseVoiceSmall 模型 ==="
if [ ! -s models/SenseVoiceSmall/model.pt ]; then
  curl -fL --max-time 900 -o models/SenseVoiceSmall/model.pt \
    https://modelscope.cn/models/iic/SenseVoiceSmall/resolve/master/model.pt
fi
ls -lh models/SenseVoiceSmall/model.pt

echo "=== 3) 配置关键段落 ==="
grep -n "selected_module" -A6 config.default.yaml | head -12
echo "---"
grep -n "ChatGLMLLM:" -A8 config.default.yaml | head -20
echo "---"
grep -n "^ASR:" -A12 config.default.yaml | head -16
