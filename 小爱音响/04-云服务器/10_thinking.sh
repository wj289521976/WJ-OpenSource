#!/bin/bash
cat > /tmp/r.json <<'JSON'
{"model":"glm-4.6","messages":[{"role":"user","content":"用一句话介绍你自己"}],"max_tokens":200,"thinking":{"type":"disabled"}}
JSON
echo "=== thinking disabled ==="
curl -s --max-time 30 https://open.bigmodel.cn/api/coding/paas/v4/chat/completions \
  -H 'Content-Type: application/json' \
  -H 'Authorization: Bearer YOUR_GLM_API_KEY' \
  --data @/tmp/r.json | head -c 600
echo
