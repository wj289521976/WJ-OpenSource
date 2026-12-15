#!/bin/bash
set -e
echo "=== 配置 Docker 镜像加速 ==="
sudo mkdir -p /etc/docker
sudo tee /etc/docker/daemon.json >/dev/null <<'JSON'
{
  "registry-mirrors": [
    "https://mirror.ccs.tencentyun.com",
    "https://docker.m.daocloud.io",
    "https://docker.1ms.run"
  ],
  "log-driver": "json-file",
  "log-opts": { "max-size": "50m", "max-file": "3" }
}
JSON
sudo systemctl daemon-reload
sudo systemctl restart docker
sleep 3
echo "=== docker info ==="
docker info 2>/dev/null | grep -A5 "Registry Mirrors" || true
echo "=== 测试拉取 ==="
timeout 120 docker pull hello-world && echo "PULL OK" || echo "PULL FAILED"
