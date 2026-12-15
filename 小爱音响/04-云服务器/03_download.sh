#!/bin/bash
set -e
BASE=/opt/xiaozhi-server
sudo mkdir -p $BASE/data $BASE/models/SenseVoiceSmall
sudo chown -R ubuntu:ubuntu /opt/xiaozhi-server
cd $BASE

echo "=== 下载 docker-compose.yml ==="
curl -fsSL --max-time 120 -o docker-compose.yml \
  https://raw.githubusercontent.com/xinnan-tech/xiaozhi-esp32-server/main/main/xiaozhi-server/docker-compose.yml
echo "OK $(wc -c < docker-compose.yml) bytes"

echo "=== 下载默认 config.yaml ==="
curl -fsSL --max-time 120 -o config.default.yaml \
  https://raw.githubusercontent.com/xinnan-tech/xiaozhi-esp32-server/main/main/xiaozhi-server/config.yaml
echo "OK $(wc -c < config.default.yaml) bytes"

echo "=== docker-compose.yml 内容 ==="
cat docker-compose.yml

echo "=== config.yaml 前 80 行 ==="
head -80 config.default.yaml
