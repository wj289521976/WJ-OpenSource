#!/system/bin/sh
F=/data/data/com.lhht.ai_assistant/shared_prefs/FlutterSharedPreferences.xml
sed -i 's|wss://api.tenclass.net/xiaozhi/v1/|ws://YOUR_SERVER_IP:8000/xiaozhi/v1/|' "$F"
echo "--- after ---"
grep -o 'ws[^"]*' "$F"
