#!/bin/bash
sudo docker exec xiaozhi-esp32-server sh -c 'ls /opt/xiaozhi-esp32-server/core/providers/asr/ | head -30'
echo "=== tencent.py 关键行 ==="
sudo docker exec xiaozhi-esp32-server sh -c 'grep -nE "tencentcloudapi|SentenceRecognition|websocket|stream" /opt/xiaozhi-esp32-server/core/providers/asr/tencent.py | head -20'
