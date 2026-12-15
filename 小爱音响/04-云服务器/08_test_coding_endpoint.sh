#!/bin/bash
KEY='YOUR_GLM_API_KEY'

cat > /tmp/req.json <<'JSON'
{"model":"glm-4.6","messages":[{"role":"user","content":"用一句话介绍你自己"}],"max_tokens":60}
JSON

echo "=== A) coding 专用端点 /api/coding/paas/v4 ==="
curl -s --max-time 25 https://open.bigmodel.cn/api/coding/paas/v4/chat/completions \
  -H 'Content-Type: application/json' -H "Authorization: Bearer $KEY" \
  --data @/tmp/req.json | head -c 500
echo
echo "=== B) anthropic 兼容端点 /api/anthropic ==="
cat > /tmp/req2.json <<'JSON'
{"model":"glm-4.6","max_tokens":60,"messages":[{"role":"user","content":"用一句话介绍你自己"}]}
JSON
curl -s --max-time 25 https://open.bigmodel.cn/api/anthropic/v1/messages \
  -H 'Content-Type: application/json' -H "Authorization: Bearer $KEY" \
  -H 'anthropic-version: 2023-06-01' --data @/tmp/req2.json | head -c 500
echo
