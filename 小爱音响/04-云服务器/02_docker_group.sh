#!/bin/bash
set -e
echo "=== add ubuntu to docker group ==="
sudo usermod -aG docker ubuntu
id ubuntu
echo "=== test pull (new session group may differ) ==="
sudo docker pull hello-world && echo "PULL OK (sudo)"
