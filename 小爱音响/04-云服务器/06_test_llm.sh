#!/bin/bash
cat > /tmp/req.json <<'JSON'
{"model":"glm-4-flash","messages":[{"role":"user","content":"说一句你好"}],"max_tokens":50}
JSON
echo "=== 请求体 ==="
cat /tmp/req.json
echo
echo "=== 智谱 glm-4-flash ==="
curl -s --max-time 25 https://open.bigmodel.cn/api/paas/v4/chat/completions \
  -H 'Content-Type: application/json' \
  -H 'Authorization: Bearer YOUR_GLM_API_KEY' \
  --data @/tmp/req.json | head -c 800
echo
