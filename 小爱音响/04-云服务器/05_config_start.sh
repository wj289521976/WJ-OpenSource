#!/bin/bash
set -e
BASE=/opt/xiaozhi-server
cd $BASE

cp -f config.default.yaml data/.config.yaml

python3 - <<'PY'
p = '/opt/xiaozhi-server/data/.config.yaml'
lines = open(p, encoding='utf-8').read().splitlines()
out = []
in_llm = False
for l in lines:
    if l.startswith('  websocket:'):
        out.append('  websocket: ws://YOUR_SERVER_IP:8000/xiaozhi/v1/')
        continue
    if l.strip() == 'ChatGLMLLM:':
        in_llm = True
        out.append(l)
        continue
    if in_llm and l.strip().startswith('api_key:'):
        out.append('    api_key: YOUR_GLM_API_KEY')
        in_llm = False
        continue
    if in_llm and l and not l.startswith('    '):
        in_llm = False
    out.append(l)
open(p, 'w', encoding='utf-8').write('\n'.join(out) + '\n')
print('config patched')
PY

echo "=== 校验 ==="
grep -n 'websocket:' data/.config.yaml | head -2
grep -n 'api_key:' data/.config.yaml | head -2
echo "=== 启动 ==="
sudo docker compose up -d
sleep 8
sudo docker ps
echo "=== 日志 ==="
sudo docker logs --tail 50 xiaozhi-esp32-server 2>&1 | tail -50
