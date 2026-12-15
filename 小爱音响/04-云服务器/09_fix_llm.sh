#!/bin/bash
set -e
KEY='YOUR_GLM_API_KEY'

echo "=== 1) 确认 max_tokens 足够时能出正文 ==="
cat > /tmp/req3.json <<'JSON'
{"model":"glm-4.6","messages":[{"role":"user","content":"用一句话介绍你自己"}],"max_tokens":300}
JSON
curl -s --max-time 30 https://open.bigmodel.cn/api/coding/paas/v4/chat/completions \
  -H 'Content-Type: application/json' -H "Authorization: Bearer $KEY" \
  --data @/tmp/req3.json | head -c 700
echo

echo "=== 2) 修改 .config.yaml ==="
python3 - <<'PY'
p = '/opt/xiaozhi-server/data/.config.yaml'
lines = open(p, encoding='utf-8').read().splitlines()
out, in_llm = [], False
for l in lines:
    if l.strip() == 'ChatGLMLLM:':
        in_llm = True
        out.append(l)
        continue
    if in_llm and l.strip().startswith('url:'):
        out.append('    url: https://open.bigmodel.cn/api/coding/paas/v4/')
        continue
    if in_llm and l.strip().startswith('model_name:'):
        out.append('    model_name: glm-4.6')
        continue
    if in_llm and l and not l.startswith('    '):
        in_llm = False
    out.append(l)
open(p, 'w', encoding='utf-8').write('\n'.join(out) + '\n')
print('patched')
PY
grep -n -A6 'ChatGLMLLM:' /opt/xiaozhi-server/data/.config.yaml | head -10

echo "=== 3) 重启 ==="
cd /opt/xiaozhi-server
sudo docker compose up -d --force-recreate
sleep 25
sudo docker logs --tail 20 xiaozhi-esp32-server 2>&1 | tail -12
