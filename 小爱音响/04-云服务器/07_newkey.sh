#!/bin/bash
set -e
NEWKEY='YOUR_GLM_API_KEY'

cat > /tmp/req.json <<'JSON'
{"model":"glm-4-flash","messages":[{"role":"user","content":"用一句话介绍你自己"}],"max_tokens":80}
JSON

echo "=== 直接测试新 key ==="
curl -s --max-time 25 https://open.bigmodel.cn/api/paas/v4/chat/completions \
  -H 'Content-Type: application/json' \
  -H "Authorization: Bearer $NEWKEY" \
  --data @/tmp/req.json | head -c 800
echo
echo "=== 写入 .config.yaml ==="
python3 - "$NEWKEY" <<'PY'
import sys
key = sys.argv[1]
p = '/opt/xiaozhi-server/data/.config.yaml'
lines = open(p, encoding='utf-8').read().splitlines()
out, in_llm = [], False
for l in lines:
    if l.strip() == 'ChatGLMLLM:':
        in_llm = True
        out.append(l)
        continue
    if in_llm and l.strip().startswith('api_key:'):
        out.append('    api_key: ' + key)
        in_llm = False
        continue
    if in_llm and l and not l.startswith('    '):
        in_llm = False
    out.append(l)
open(p, 'w', encoding='utf-8').write('\n'.join(out) + '\n')
print('patched')
PY
grep -n 'api_key:' /opt/xiaozhi-server/data/.config.yaml

echo "=== 重启容器 ==="
cd /opt/xiaozhi-server
sudo docker compose up -d --force-recreate
sleep 20
sudo docker logs --tail 30 xiaozhi-esp32-server 2>&1 | tail -15
