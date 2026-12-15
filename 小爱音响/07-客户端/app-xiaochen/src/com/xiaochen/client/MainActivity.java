package com.xiaochen.client;

import android.Manifest;
import android.app.Activity;
import android.content.pm.PackageManager;
import android.graphics.Color;
import android.graphics.Typeface;
import android.graphics.drawable.GradientDrawable;
import android.media.AudioFormat;
import android.media.AudioManager;
import android.media.AudioRecord;
import android.media.AudioTrack;
import android.media.MediaRecorder;
import android.os.Bundle;
import android.os.Handler;
import android.os.Looper;
import android.os.SystemClock;
import android.util.Log;
import android.view.Gravity;
import android.view.View;
import android.view.ViewGroup;
import android.view.WindowManager;
import android.widget.FrameLayout;
import android.widget.LinearLayout;
import android.widget.TextView;

import com.k2fsa.sherpa.onnx.FeatureConfig;
import com.k2fsa.sherpa.onnx.KeywordSpotter;
import com.k2fsa.sherpa.onnx.KeywordSpotterConfig;
import com.k2fsa.sherpa.onnx.KeywordSpotterResult;
import com.k2fsa.sherpa.onnx.OnlineModelConfig;
import com.k2fsa.sherpa.onnx.OnlineStream;
import com.k2fsa.sherpa.onnx.OnlineTransducerModelConfig;

import io.github.jaredmdobson.concentus.OpusApplication;
import io.github.jaredmdobson.concentus.OpusDecoder;
import io.github.jaredmdobson.concentus.OpusEncoder;

import org.json.JSONObject;

import java.io.File;
import java.util.LinkedHashMap;
import java.util.LinkedList;
import java.util.Map;
import java.util.concurrent.LinkedBlockingQueue;

/**
 * 小宸AI 客户端 M2 MVP：唤醒 → 录音 → 服务器 → 播放/显示，全程不碰屏幕。
 *
 * 链路：
 *   VOICE_COMMUNICATION 16k 采集 → sherpa-onnx KWS（thr 0.15）检测「小宸小宸」
 *   → 开 WebSocket（xiaozhi 协议 hello/listen）→ concentus 编码 Opus 上行
 *   → 服务端 ASR/LLM/TTS → 下行 Opus → concentus 解码 → AudioTrack 播放
 *   → 屏幕显示识别文本与回答。
 */
public class MainActivity extends Activity {

    private static final String TAG = "XCHEN";

    private static final int SAMPLE_RATE = 16000;
    private static final int FRAME_SAMPLES = 960;      // 60ms，与 xiaozhi frame_duration 一致
    private static final float KW_THRESHOLD = 0.15f;   // M1 真人数据定稿
    private static final float KW_SCORE = 1.5f;
    private static final int COOLDOWN_MS = 2500;
    private static final int OPUS_BITRATE = 32000;
    private static final int OPUS_COMPLEXITY = 1;   // 低复杂度，给弱 CPU 留余量
    private static final int PLAYBACK_RATE = 48000; // Opus 原生 48k，播放统一走 48k
    private static final int REQ_RECORD = 1001;

    // 关键词：小宸小宸 = 待机唤醒；下面几个 = 播放中打断（也用 KWS 识别，对回音免疫）
    private static final String WAKE_WORD = "小宸小宸";
    private static final String[] INTERRUPT_WORDS = {"停一下", "等一下"};

    // ---- 服务端配置（改成你自己的：服务端地址 / 设备 ID / token） ----
    private String wsUrl = "ws://YOUR_SERVER_IP:8000/xiaozhi/v1/";
    private String deviceId = "AA:BB:CC:DD:EE:FF";
    private String token = "test-token";
    private String modelDir = "/sdcard/xiaochen/kws-model";
    private boolean debugWake = false;

    // ---- 状态机 ----
    private static final int ST_IDLE = 0;
    private static final int ST_CONNECTING = 1;
    private static final int ST_LISTENING = 2;
    private static final int ST_SPEAKING = 3;
    private volatile int state = ST_IDLE;
    private volatile boolean running = false;

    // ---- KWS ----
    private KeywordSpotter kws;
    private OnlineStream kwsStream;
    private AudioRecord audioRecord;
    private Thread captureThread;
    private long cooldownUntil = 0;

    // ---- 会话 ----
    private XiaozhiWebSocket ws;
    private OpusEncoder opusEncoder;          // 16k 上行，仅在 upload 线程用
    private OpusDecoder opusDecoder;          // 下行，仅在 ws reader 线程用
    private volatile int downlinkRate = 16000;
    private final LinkedList<short[]> pendingPcm = new LinkedList<>();
    private final Object pcmLock = new Object();
    private final LinkedBlockingQueue<short[]> uploadQueue = new LinkedBlockingQueue<>(64);
    private Thread uploadThread;
    private int uploadCount = 0;

    // ---- 播放 ----
    private AudioTrack audioTrack;
    private final LinkedBlockingQueue<short[]> playbackQueue = new LinkedBlockingQueue<>();
    private volatile boolean speakingActive = false;
    private Thread playbackThread;

    // ---- UI ----
    private TextView tvStt;
    private TextView tvAnswer;
    private TextView tvTime;
    private TextView tvDate;
    private TextView tvWeather;
    private TextView tvMic;

    private final Handler mainHandler = new Handler(Looper.getMainLooper());
    private final Runnable resumeRunnable = new Runnable() {
        @Override public void run() {
            // 续听要写网络，不能在主线程做，放到后台线程
            new Thread(new Runnable() {
                @Override public void run() { resumeListening(); }
            }, "resume").start();
        }
    };
    private final Runnable clockRunnable = new Runnable() {
        @Override public void run() {
            updateTime();
            mainHandler.postDelayed(this, 30000);
        }
    };
    private final Runnable weatherRetry = new Runnable() {
        @Override public void run() { fetchWeather(); }
    };

    @Override
    protected void onCreate(Bundle savedInstanceState) {
        super.onCreate(savedInstanceState);
        getWindow().addFlags(WindowManager.LayoutParams.FLAG_KEEP_SCREEN_ON);

        readIntentParams();
        buildUi();

        boolean hasRecord = checkSelfPermission(Manifest.permission.RECORD_AUDIO) == PackageManager.PERMISSION_GRANTED;
        boolean hasRead = checkSelfPermission(Manifest.permission.READ_EXTERNAL_STORAGE) == PackageManager.PERMISSION_GRANTED;
        if (!hasRecord || !hasRead) {
            requestPermissions(new String[]{Manifest.permission.RECORD_AUDIO,
                    Manifest.permission.READ_EXTERNAL_STORAGE}, REQ_RECORD);
            setStatus("等待权限…");
            return;
        }
        boot();
    }

    @Override
    public void onRequestPermissionsResult(int requestCode, String[] permissions, int[] grantResults) {
        super.onRequestPermissionsResult(requestCode, permissions, grantResults);
        if (requestCode == REQ_RECORD) {
            boolean ok = true;
            for (int g : grantResults) {
                if (g != PackageManager.PERMISSION_GRANTED) ok = false;
            }
            if (ok) {
                boot();
            } else {
                setStatus("权限被拒绝");
            }
        }
    }

    private void boot() {
        startPlaybackThread();
        setStatus("加载模型…");
        new Thread(new Runnable() {
            @Override public void run() {
                try {
                    loadModel();
                } catch (Throwable t) {
                    Log.e(TAG, "model load failed", t);
                    setStatus("模型加载失败：" + t.getMessage());
                    return;
                }
                startCapture();
            }
        }, "kws-init").start();
    }

    private void readIntentParams() {
        if (getIntent() == null) return;
        String v;
        if ((v = getIntent().getStringExtra("wsUrl")) != null) wsUrl = v;
        if ((v = getIntent().getStringExtra("deviceId")) != null) deviceId = v;
        if ((v = getIntent().getStringExtra("token")) != null) token = v;
        if ((v = getIntent().getStringExtra("modelDir")) != null) modelDir = v;
        debugWake = getIntent().getBooleanExtra("debugWake", false);
    }

    // ------------------------------------------------------------------ UI

    private int dp(float v) {
        return (int) (v * getResources().getDisplayMetrics().density + 0.5f);
    }

    private void buildUi() {
        FrameLayout root = new FrameLayout(this);
        GalaxyView bg = new GalaxyView(this);
        root.addView(bg, new FrameLayout.LayoutParams(
                ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.MATCH_PARENT));

        LinearLayout content = new LinearLayout(this);
        content.setOrientation(LinearLayout.VERTICAL);

        // ---------- 顶部栏 ----------
        LinearLayout header = new LinearLayout(this);
        header.setOrientation(LinearLayout.HORIZONTAL);
        header.setGravity(Gravity.CENTER_VERTICAL);
        header.setPadding(dp(52), dp(26), dp(48), dp(0));

        TextView logo = new TextView(this);
        logo.setText("小宸AI");
        logo.setTextColor(Color.WHITE);
        logo.setTextSize(48);
        logo.setTypeface(null, Typeface.BOLD);
        header.addView(logo);

        header.addView(divider());

        View spacer = new View(this);
        spacer.setLayoutParams(new LinearLayout.LayoutParams(0, 1, 1f));
        header.addView(spacer);

        tvWeather = new TextView(this);
        tvWeather.setTextColor(Color.WHITE);
        tvWeather.setTextSize(35);
        tvWeather.setText("☀️ 晴 26°C");
        header.addView(tvWeather);

        header.addView(divider());

        LinearLayout timeCol = new LinearLayout(this);
        timeCol.setOrientation(LinearLayout.VERTICAL);
        timeCol.setGravity(Gravity.CENTER);
        tvTime = new TextView(this);
        tvTime.setTextColor(Color.WHITE);
        tvTime.setTextSize(51);
        tvTime.setTypeface(null, Typeface.BOLD);
        tvTime.setText("--:--");
        timeCol.addView(tvTime);
        tvDate = new TextView(this);
        tvDate.setTextColor(Color.parseColor("#8899AA"));
        tvDate.setTextSize(22);
        timeCol.addView(tvDate);
        header.addView(timeCol);

        header.addView(divider());

        TextView btnSet = new TextView(this);
        btnSet.setText("⚙ 设置");
        btnSet.setTextColor(Color.WHITE);
        btnSet.setTextSize(33);
        btnSet.setPadding(dp(26), dp(10), dp(26), dp(10));
        GradientDrawable gd = new GradientDrawable();
        gd.setCornerRadius(dp(46));
        gd.setColor(0x1F3F8CFF);
        gd.setStroke(dp(2), 0xFF4A9DFF);
        btnSet.setBackground(gd);
        btnSet.setOnClickListener(new android.view.View.OnClickListener() {
            @Override public void onClick(android.view.View v) { openWifiSettings(); }
        });
        header.addView(btnSet);

        content.addView(header);

        // ---------- 中部大字 ----------
        View space1 = new View(this);
        space1.setLayoutParams(new LinearLayout.LayoutParams(0, 0, 2.7f));
        content.addView(space1);

        tvAnswer = new TextView(this);
        tvAnswer.setTextColor(Color.WHITE);
        tvAnswer.setTextSize(64);
        tvAnswer.setGravity(Gravity.CENTER);
        tvAnswer.setTypeface(null, Typeface.BOLD);
        tvAnswer.setSingleLine(true);
        tvAnswer.setEllipsize(android.text.TextUtils.TruncateAt.MARQUEE);
        tvAnswer.setMarqueeRepeatLimit(-1);
        tvAnswer.setFocusable(true);
        tvAnswer.setFocusableInTouchMode(true);
        tvAnswer.setSelected(true);
        tvAnswer.setPadding(dp(64), 0, dp(64), 0);
        tvAnswer.setText("请说话...");
        content.addView(tvAnswer, new LinearLayout.LayoutParams(
                ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.WRAP_CONTENT));

        tvStt = new TextView(this);
        tvStt.setTextColor(Color.parseColor("#D6E6FF"));
        tvStt.setTextSize(35);
        tvStt.setGravity(Gravity.CENTER);
        tvStt.setPadding(dp(80), dp(12), dp(80), 0);
        content.addView(tvStt);

        View space2 = new View(this);
        space2.setLayoutParams(new LinearLayout.LayoutParams(0, 0, 0.55f));
        content.addView(space2);

        root.addView(content, new FrameLayout.LayoutParams(
                ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.MATCH_PARENT));

        // 右下角：实时话筒音量分
        tvMic = new TextView(this);
        tvMic.setTextColor(Color.parseColor("#6690B8D8"));
        tvMic.setTextSize(22);
        tvMic.setText("🎤 --");
        FrameLayout.LayoutParams mlp = new FrameLayout.LayoutParams(
                ViewGroup.LayoutParams.WRAP_CONTENT, ViewGroup.LayoutParams.WRAP_CONTENT);
        mlp.gravity = Gravity.BOTTOM | Gravity.END;
        mlp.setMargins(0, 0, dp(44), dp(24));
        root.addView(tvMic, mlp);

        setContentView(root);
        updateTime();
        mainHandler.postDelayed(clockRunnable, 30000);
        fetchWeather();
    }

    private android.view.View divider() {
        android.view.View v = new android.view.View(this);
        LinearLayout.LayoutParams lp = new LinearLayout.LayoutParams(dp(1.5f), dp(46));
        lp.setMarginStart(dp(26));
        lp.setMarginEnd(dp(26));
        v.setLayoutParams(lp);
        v.setBackgroundColor(0x55406B9A);
        return v;
    }

    private void updateTime() {
        java.util.Calendar c = java.util.Calendar.getInstance();
        final String t = String.format(java.util.Locale.CHINA, "%02d:%02d",
                c.get(java.util.Calendar.HOUR_OF_DAY), c.get(java.util.Calendar.MINUTE));
        final String d = String.format(java.util.Locale.CHINA, "%d月%d日 周%s",
                c.get(java.util.Calendar.MONTH) + 1,
                c.get(java.util.Calendar.DAY_OF_MONTH),
                weekday(c.get(java.util.Calendar.DAY_OF_WEEK)));
        runOnUiThread(new Runnable() {
            @Override public void run() {
                if (tvTime != null) tvTime.setText(t);
                if (tvDate != null) tvDate.setText(d);
            }
        });
    }

    private String weekday(int dow) {
        switch (dow) {
            case java.util.Calendar.SUNDAY: return "日";
            case java.util.Calendar.MONDAY: return "一";
            case java.util.Calendar.TUESDAY: return "二";
            case java.util.Calendar.WEDNESDAY: return "三";
            case java.util.Calendar.THURSDAY: return "四";
            case java.util.Calendar.FRIDAY: return "五";
            default: return "六";
        }
    }

    private void fetchWeather() {
        new Thread(new Runnable() {
            @Override public void run() {
                try {
                    String host = null, key = null, loc = "贵阳";
                    java.io.File f = new java.io.File("/sdcard/xiaochen/weather.conf");
                    if (f.exists()) {
                        java.io.BufferedReader br = new java.io.BufferedReader(
                                new java.io.InputStreamReader(new java.io.FileInputStream(f), "UTF-8"));
                        String line;
                        while ((line = br.readLine()) != null) {
                            line = line.trim();
                            if (line.isEmpty() || line.startsWith("#")) continue;
                            int eq = line.indexOf('=');
                            if (eq <= 0) continue;
                            String k = line.substring(0, eq).trim();
                            String v = line.substring(eq + 1).trim();
                            if ("host".equals(k)) host = v;
                            else if ("key".equals(k)) key = v;
                            else if ("location".equals(k)) loc = v;
                        }
                        br.close();
                    }
                    if (host == null || key == null) {
                        showWeather("未配置天气");
                        return;
                    }
                    // 先查城市 LocationID，再查实时天气（和风 v7 需要数字 ID）
                    String geoUrl = "https://" + host + "/geo/v2/city/lookup?location="
                            + java.net.URLEncoder.encode(loc, "UTF-8") + "&key=" + key;
                    org.json.JSONObject geo = new org.json.JSONObject(httpGet(geoUrl));
                    String id = null;
                    org.json.JSONArray arr = geo.optJSONArray("location");
                    if (arr != null && arr.length() > 0) {
                        id = arr.optJSONObject(0).optString("id");
                    }
                    if (id == null || id.isEmpty()) {
                        showWeather("未找到城市");
                        return;
                    }
                    String nowUrl = "https://" + host + "/v7/weather/now?location=" + id
                            + "&key=" + key + "&lang=zh";
                    org.json.JSONObject o = new org.json.JSONObject(httpGet(nowUrl));
                    if ("200".equals(o.optString("code"))) {
                        org.json.JSONObject now = o.optJSONObject("now");
                        if (now != null) {
                            String text = now.optString("text");
                            String temp = now.optString("temp");
                            String icon = now.optString("icon");
                            Log.i(TAG, "WEATHER_OK|" + text + " " + temp + "°C");
                            showWeather(weatherEmoji(icon) + " " + text + " " + temp + "°C");
                            return;
                        }
                    }
                    Log.w(TAG, "weather bad resp: " + o.toString());
                    weatherFail();
                } catch (Throwable t) {
                    Log.w(TAG, "weather fail", t);
                    weatherFail();
                }
            }
        }, "weather").start();
    }

    private String readAll(java.io.InputStream in) throws java.io.IOException {
        java.io.ByteArrayOutputStream bos = new java.io.ByteArrayOutputStream();
        byte[] buf = new byte[4096];
        int n;
        while ((n = in.read(buf)) > 0) bos.write(buf, 0, n);
        return new String(bos.toByteArray(), "UTF-8");
    }

    private String httpGet(String url) throws java.io.IOException {
        java.net.HttpURLConnection conn = (java.net.HttpURLConnection) new java.net.URL(url).openConnection();
        conn.setConnectTimeout(8000);
        conn.setReadTimeout(8000);
        conn.setRequestProperty("Accept", "application/json");
        try {
            java.io.InputStream in = conn.getInputStream();
            String resp = readAll(in);
            in.close();
            return resp;
        } finally {
            conn.disconnect();
        }
    }

    private String weatherEmoji(String icon) {
        if (icon == null) return "🌡️";
        try {
            int c = Integer.parseInt(icon);
            if (c == 100) return "☀️";
            if (c >= 101 && c <= 103) return "🌤️";
            if (c == 104) return "☁️";
            if (c >= 300 && c <= 318) return "🌧️";
            if (c >= 400 && c <= 413) return "🌨️";
            if (c >= 500 && c <= 515) return "🌫️";
        } catch (Throwable ignored) {
        }
        return "🌡️";
    }

    private void showWeather(final String s) {
        runOnUiThread(new Runnable() {
            @Override public void run() {
                if (tvWeather != null) tvWeather.setText(s);
            }
        });
    }

    private void weatherFail() {
        showWeather("天气获取失败");
        mainHandler.removeCallbacks(weatherRetry);
        mainHandler.postDelayed(weatherRetry, 60000); // 60 秒后重试（可能是刚开机网络未就绪）
    }

    private void openWifiSettings() {
        try {
            startActivity(new android.content.Intent(android.provider.Settings.ACTION_WIFI_SETTINGS));
        } catch (Throwable t) {
            try {
                startActivity(new android.content.Intent(android.provider.Settings.ACTION_SETTINGS));
            } catch (Throwable t2) {
                Log.w(TAG, "open settings fail", t2);
            }
        }
    }

    private void showEmoji(final String s) {
        Log.i(TAG, "EMOJI|" + s);
    }

    private void setStatus(final String s) {
        Log.i(TAG, "STATUS|" + s);
    }

    private void showStt(final String s) {
        Log.i(TAG, "STT|" + s);
        runOnUiThread(new Runnable() {
            @Override public void run() {
                if (tvStt != null) tvStt.setText("你说：" + s);
            }
        });
    }

    private void showAnswer(final String s) {
        Log.i(TAG, "ANSWER|" + s);
        mainText(s);
    }

    private void mainText(final String s) {
        runOnUiThread(new Runnable() {
            @Override public void run() {
                if (tvAnswer == null) return;
                tvAnswer.setText(s);
                tvAnswer.setSelected(true); // 重新触发跑马灯
            }
        });
    }

    private void showWake(final int n) {
        Log.i(TAG, "WAKE|count=" + n);
    }

    // ------------------------------------------------------------------ KWS

    private void loadModel() {
        long t0 = SystemClock.elapsedRealtime();
        File dir = new File(modelDir);
        String encoder = pick(dir, "encoder-epoch-12-avg-2-chunk-16-left-64.int8.onnx",
                "encoder-epoch-12-avg-2-chunk-16-left-64.onnx");
        String decoder = pick(dir, "decoder-epoch-12-avg-2-chunk-16-left-64.int8.onnx",
                "decoder-epoch-12-avg-2-chunk-16-left-64.onnx");
        String joiner = pick(dir, "joiner-epoch-12-avg-2-chunk-16-left-64.int8.onnx",
                "joiner-epoch-12-avg-2-chunk-16-left-64.onnx");
        String tokens = new File(dir, "tokens.txt").getAbsolutePath();
        String keywordsFile = new File(dir, "keywords.txt").getAbsolutePath();

        for (String p : new String[]{encoder, decoder, joiner, tokens, keywordsFile}) {
            if (!new File(p).exists()) {
                throw new IllegalStateException("模型文件不存在: " + p);
            }
        }

        FeatureConfig feat = new FeatureConfig();
        feat.setSampleRate(SAMPLE_RATE);
        feat.setFeatureDim(80);
        feat.setDither(0.0f);

        OnlineTransducerModelConfig transducer = new OnlineTransducerModelConfig();
        transducer.setEncoder(encoder);
        transducer.setDecoder(decoder);
        transducer.setJoiner(joiner);

        OnlineModelConfig model = new OnlineModelConfig();
        model.setTransducer(transducer);
        model.setTokens(tokens);
        model.setNumThreads(1);
        model.setModelType("zipformer2");
        model.setProvider("cpu");
        model.setDebug(false);

        KeywordSpotterConfig cfg = new KeywordSpotterConfig();
        cfg.setFeatConfig(feat);
        cfg.setModelConfig(model);
        cfg.setKeywordsFile(keywordsFile);
        cfg.setKeywordsScore(KW_SCORE);
        cfg.setKeywordsThreshold(KW_THRESHOLD);
        cfg.setMaxActivePaths(4);
        cfg.setNumTrailingBlanks(2);

        kws = new KeywordSpotter(null, cfg);
        kwsStream = kws.createStream("");
        if (kwsStream.getPtr() == 0L) {
            throw new IllegalStateException("createStream 失败（关键词文件不合法？）");
        }
        long ms = SystemClock.elapsedRealtime() - t0;
        Log.i(TAG, "MODEL_OK|load_ms=" + ms);
        setStatus("模型就绪（" + ms + "ms），监听中…");
    }

    private String pick(File dir, String first, String second) {
        File a = new File(dir, first);
        if (a.exists()) return a.getAbsolutePath();
        return new File(dir, second).getAbsolutePath();
    }

    // ------------------------------------------------------------ capture

    private void startCapture() {
        int source = MediaRecorder.AudioSource.VOICE_COMMUNICATION; // 硬件 AEC，必须
        int minBytes = AudioRecord.getMinBufferSize(SAMPLE_RATE, AudioFormat.CHANNEL_IN_MONO,
                AudioFormat.ENCODING_PCM_16BIT);
        int bufBytes = Math.max(minBytes * 2, FRAME_SAMPLES * 2 * 4);
        audioRecord = new AudioRecord(source, SAMPLE_RATE, AudioFormat.CHANNEL_IN_MONO,
                AudioFormat.ENCODING_PCM_16BIT, bufBytes);
        if (audioRecord.getState() != AudioRecord.STATE_INITIALIZED) {
            setStatus("麦克风初始化失败");
            return;
        }
        running = true;
        audioRecord.startRecording();
        Log.i(TAG, "CAPTURE_START|buf=" + bufBytes);

        startUploadThread();

        captureThread = new Thread(new Runnable() {
            @Override public void run() { captureLoop(); }
        }, "capture");
        captureThread.start();

        if (debugWake) {
            mainHandler.postDelayed(new Runnable() {
                @Override public void run() { onWake("调试唤醒"); }
            }, 1500);
        }
    }

    private void captureLoop() {
        short[] buf = new short[FRAME_SAMPLES];
        float[] samples = new float[FRAME_SAMPLES];
        int prevState = ST_IDLE;

        while (running) {
            // 读满一帧 60ms（只做读取，不做重活，避免 AudioRecord 缓冲溢出）
            int got = 0;
            while (got < FRAME_SAMPLES) {
                int n = audioRecord.read(buf, got, FRAME_SAMPLES - got);
                if (n <= 0) {
                    Log.w(TAG, "read|" + n);
                    break;
                }
                got += n;
            }
            if (got <= 0) continue;

            int st = state;
            if (st == ST_IDLE || st == ST_LISTENING) updateMic(buf, got);
            if (st == ST_IDLE || st == ST_SPEAKING) {
                // IDLE：检测唤醒词；SPEAKING：唤醒词打断（对回音免疫，作为可靠兜底）
                for (int i = 0; i < got; i++) samples[i] = buf[i] / 32768.0f;
                for (int i = got; i < FRAME_SAMPLES; i++) samples[i] = 0f;
                feedKws(samples);
            }
            // 能量打断已弃用（本机回音>人声，能量法失效），打断全部交给 KWS 关键词
            if (st == ST_CONNECTING) {
                synchronized (pcmLock) {
                    pendingPcm.addLast(buf.clone());
                    while (pendingPcm.size() > 40) pendingPcm.removeFirst(); // 最多 2.4s
                }
            } else if (st == ST_LISTENING) {
                // 刚进入 LISTENING：把连接期间缓冲的音频一次性灌进上行队列
                if (prevState != ST_LISTENING) {
                    synchronized (pcmLock) {
                        while (!pendingPcm.isEmpty()) {
                            uploadQueue.offer(pendingPcm.removeFirst());
                        }
                    }
                }
                if (!uploadQueue.offer(buf.clone())) {
                    uploadQueue.poll();          // 队列满：丢最旧，保持音频新鲜
                    uploadQueue.offer(buf.clone());
                }
            }
            prevState = st;
        }
        releaseAudioRecord();
    }

    private int micTick = 0;

    /** 实时话筒音量分（0-100），让作者知道自己的说话音量够不够。 */
    private void updateMic(short[] buf, int got) {
        if (tvMic == null) return;
        double sum = 0;
        for (int i = 0; i < got; i++) {
            double v = buf[i];
            sum += v * v;
        }
        double rms = Math.sqrt(sum / Math.max(1, got));
        int score = (int) Math.min(100, rms / 4000.0 * 100);
        if (++micTick % 6 != 0) return; // 约 3 次/秒刷新
        final int sc = score;
        final int r = (int) rms;
        runOnUiThread(new Runnable() {
            @Override public void run() {
                if (tvMic != null) tvMic.setText("🎤 " + sc);
            }
        });
        Log.i(TAG, "MIC|rms=" + r + " score=" + sc);
    }

    private void feedKws(float[] samples) {
        long now = SystemClock.elapsedRealtime();
        kwsStream.acceptWaveform(samples, SAMPLE_RATE);
        while (kws.isReady(kwsStream)) {
            kws.decode(kwsStream);
            KeywordSpotterResult r = kws.getResult(kwsStream);
            String kw = r.getKeyword();
            if (kw != null && !kw.isEmpty()) {
                kws.reset(kwsStream);
                Log.i(TAG, "KWS_DETECT|kw=" + kw + " state=" + state + " cooling=" + (now < cooldownUntil));
                // 冷却期内仍要喂音频、要解码（AGENTS 结论 11），只是不上报
                if (now < cooldownUntil) continue;
                cooldownUntil = SystemClock.elapsedRealtime() + COOLDOWN_MS;
                onWake(kw);
                break;
            }
        }
    }

    private void startUploadThread() {
        uploadThread = new Thread(new Runnable() {
            @Override public void run() { uploadLoop(); }
        }, "upload");
        uploadThread.start();
    }

    private void uploadLoop() {
        byte[] out = new byte[4000];
        while (running) {
            short[] pcm;
            try {
                pcm = uploadQueue.poll(200, java.util.concurrent.TimeUnit.MILLISECONDS);
            } catch (InterruptedException e) {
                continue;
            }
            if (pcm == null) continue;
            if (state != ST_LISTENING) continue; // 过期音频，丢弃
            sendOpus(pcm, out);
        }
    }

    private void sendOpus(short[] pcm, byte[] out) {
        XiaozhiWebSocket w = ws;
        if (w == null || !w.isRunning()) return;
        try {
            if (opusEncoder == null) {
                opusEncoder = new OpusEncoder(SAMPLE_RATE, 1, OpusApplication.OPUS_APPLICATION_VOIP);
                opusEncoder.setComplexity(OPUS_COMPLEXITY);
                opusEncoder.setBitrate(OPUS_BITRATE);
            }
            int len = opusEncoder.encode(pcm, 0, FRAME_SAMPLES, out, 0, out.length);
            if (len > 0) {
                byte[] pkt = new byte[len];
                System.arraycopy(out, 0, pkt, 0, len);
                w.sendBinary(pkt);
                if (++uploadCount == 1) Log.i(TAG, "UP_FIRST|len=" + len);
                else if (uploadCount % 50 == 0) Log.i(TAG, "UP|count=" + uploadCount);
            }
        } catch (Throwable t) {
            Log.w(TAG, "sendOpus fail", t);
        }
    }

    private void releaseAudioRecord() {
        try {
            if (audioRecord != null) {
                audioRecord.stop();
                audioRecord.release();
                audioRecord = null;
            }
        } catch (Throwable ignored) {
        }
    }

    // ------------------------------------------------------------ session

    private int wakeCount = 0;

    private boolean isInterruptWord(String kw) {
        for (String w : INTERRUPT_WORDS) {
            if (w.equals(kw)) return true;
        }
        return false;
    }

    private void onWake(final String kw) {
        if (state == ST_SPEAKING) {
            // 播放中：唤醒词或打断词都能打断（KWS 关键词，对回音免疫）
            if (WAKE_WORD.equals(kw) || isInterruptWord(kw)) {
                setStatus("打断，重新听…");
                bargeIn();
            }
            return;
        }
        if (state == ST_IDLE && WAKE_WORD.equals(kw)) {
            // 待机：只有「小宸小宸」才唤醒（打断词在待机时忽略，避免误唤醒）
            wakeCount++;
            showWake(wakeCount);
            setStatus("检测到唤醒词「" + kw + "」，连接服务器…");
            state = ST_CONNECTING;
            new Thread(new Runnable() {
                @Override public void run() { startConversation(); }
            }, "connect").start();
        }
        // 其他关键词/状态忽略
    }

    /** 播放中被用户说话打断 → 发 abort 打断，再重新开始听。 */
    private void bargeIn() {
        if (state != ST_SPEAKING) return; // 只在播放期打断，避免重复触发
        XiaozhiWebSocket w = ws;
        if (w == null || !w.isRunning()) {
            state = ST_IDLE;
            return;
        }
        try {
            JSONObject abort = new JSONObject();
            abort.put("type", "abort");
            abort.put("reason", "wake_word_detected");
            w.sendText(abort.toString());
            sendListenStart(w);
            playbackQueue.clear();
            speakingActive = false;
            try {
                if (audioTrack != null) {
                    audioTrack.pause();
                    audioTrack.flush();
                }
            } catch (Throwable ignored) {}
            state = ST_LISTENING;
        } catch (Throwable t) {
            Log.w(TAG, "bargeIn fail", t);
            state = ST_IDLE;
        }
    }

    private void sendListenStart(XiaozhiWebSocket w) throws Exception {
        JSONObject listen = new JSONObject();
        listen.put("type", "listen");
        listen.put("state", "start");
        listen.put("mode", "auto");
        w.sendText(listen.toString());
    }

    private void startConversation() {
        try {
            Map<String, String> headers = new LinkedHashMap<>();
            headers.put("Authorization", "Bearer " + token);
            headers.put("Protocol-Version", "1");
            headers.put("Device-Id", deviceId);
            headers.put("Client-Id", "xiaochen-android-" + System.currentTimeMillis());

            // 用 ref[0] 锁住「本次连接」，旧连接迟到的回调一律忽略，避免竞态把状态打回 IDLE
            final XiaozhiWebSocket[] ref = new XiaozhiWebSocket[1];
            XiaozhiWebSocket newWs = new XiaozhiWebSocket(wsUrl, headers, new XiaozhiWebSocket.Listener() {
                @Override public void onOpen() {
                    if (ref[0] == ws) Log.i(TAG, "WS_OPEN");
                }
                @Override public void onText(String text) {
                    if (ref[0] == ws) handleJson(text);
                }
                @Override public void onBinary(byte[] data) {
                    if (ref[0] == ws) onDownlinkOpus(data);
                }
                @Override public void onClose(String reason) {
                    if (ref[0] == ws) onWsClosed(reason);
                }
                @Override public void onError(Throwable t) {
                    if (ref[0] == ws) Log.w(TAG, "WS_ERR", t);
                }
            });
            ref[0] = newWs;
            ws = newWs;
            newWs.connect();

            JSONObject hello = new JSONObject();
            hello.put("type", "hello");
            hello.put("version", 1);
            hello.put("transport", "websocket");
            JSONObject ap = new JSONObject();
            ap.put("format", "opus");
            ap.put("sample_rate", SAMPLE_RATE);
            ap.put("channels", 1);
            ap.put("frame_duration", 60);
            hello.put("audio_params", ap);
            ws.sendText(hello.toString());

            JSONObject listen = new JSONObject();
            listen.put("type", "listen");
            listen.put("state", "start");
            listen.put("mode", "auto");
            ws.sendText(listen.toString());

            state = ST_LISTENING;
            setStatus("对话中…");
        } catch (Throwable t) {
            Log.e(TAG, "connect fail", t);
            setStatus("连接失败：" + t.getMessage());
            state = ST_IDLE;
            closeWs();
        }
    }

    private void handleJson(String text) {
        try {
            JSONObject o = new JSONObject(text);
            String type = o.optString("type");
            if ("hello".equals(type)) {
                JSONObject ap = o.optJSONObject("audio_params");
                if (ap != null) {
                    int sr = ap.optInt("sample_rate", 24000);
                    downlinkRate = sr;
                    Log.i(TAG, "DOWNLINK_RATE|" + sr);
                }
            } else if ("stt".equals(type)) {
                showStt(o.optString("text"));
            } else if ("llm".equals(type)) {
                String emoji = o.optString("text");
                Log.i(TAG, "LLM|" + o.optString("emotion") + "|" + emoji);
                showEmoji(emoji);
            } else if ("tts".equals(type)) {
                String s = o.optString("state");
                if ("start".equals(s)) {
                    ttsStart();
                } else if ("sentence_start".equals(s)) {
                    showAnswer(o.optString("text"));
                } else if ("stop".equals(s)) {
                    ttsStop();
                }
            } else if ("goodbye".equals(type)) {
                finishTurn();
            } else if ("abort".equals(type)) {
                Log.i(TAG, "ABORT|" + o.optString("reason"));
            } else {
                Log.i(TAG, "JSON_OTHER|" + type);
            }
        } catch (Throwable t) {
            Log.w(TAG, "json parse fail: " + text, t);
        }
    }

    private void ttsStart() {
        mainHandler.removeCallbacks(resumeRunnable);
        state = ST_SPEAKING;
        speakingActive = true;
        setStatus("播放回答…");
    }

    private void ttsStop() {
        mainHandler.removeCallbacks(resumeRunnable);
        mainHandler.postDelayed(resumeRunnable, 800);
    }

    /** 服务器说完一段后，回到继续听（多轮对话，无需再次唤醒）。 */
    private void resumeListening() {
        mainHandler.removeCallbacks(resumeRunnable);
        if (state != ST_SPEAKING) return;
        XiaozhiWebSocket w = ws;
        if (w == null || !w.isRunning()) {
            state = ST_IDLE;
            setStatus("监听中…");
            mainText("请说话...");
            return;
        }
        try {
            sendListenStart(w);
            state = ST_LISTENING;
            speakingActive = false;
            setStatus("对话中…");
            mainText("我在听…");
        } catch (Throwable t) {
            Log.w(TAG, "resumeListening fail", t);
            state = ST_IDLE;
        }
    }

    private void finishTurn() {
        mainHandler.removeCallbacks(resumeRunnable);
        state = ST_IDLE;
        speakingActive = false;
        closeWs();
        if (kws != null && kwsStream != null) {
            try { kws.reset(kwsStream); } catch (Throwable ignored) {}
        }
        setStatus("监听中…");
        mainText("请说话...");
    }

    private void onWsClosed(String reason) {
        Log.i(TAG, "WS_CLOSED|" + reason);
        if (state != ST_IDLE) {
            state = ST_IDLE;
            speakingActive = false;
            setStatus("连接关闭，回到监听");
            mainText("请说话...");
            if (kws != null && kwsStream != null) {
                try { kws.reset(kwsStream); } catch (Throwable ignored) {}
            }
        }
    }

    private void closeWs() {
        XiaozhiWebSocket w = ws;
        ws = null;
        if (w != null) {
            try { w.close(); } catch (Throwable ignored) {}
        }
    }

    // ------------------------------------------------------------ playback

    private void onDownlinkOpus(byte[] opus) {
        if (state != ST_SPEAKING) return; // 只在播放阶段处理下行音频（打断后丢弃迟到帧）
        try {
            if (opusDecoder == null || opusDecoder.getSampleRate() != PLAYBACK_RATE) {
                opusDecoder = new OpusDecoder(PLAYBACK_RATE, 1);
            }
            int maxSamples = PLAYBACK_RATE * 120 / 1000; // 120ms
            short[] pcm = new short[maxSamples];
            int samples = opusDecoder.decode(opus, 0, opus.length, pcm, 0, maxSamples, false);
            if (samples > 0) {
                short[] frame = new short[samples];
                System.arraycopy(pcm, 0, frame, 0, samples);
                playbackQueue.offer(frame);
            }
        } catch (Throwable t) {
            Log.w(TAG, "downlink decode fail", t);
        }
    }

    private void startPlaybackThread() {
        playbackThread = new Thread(new Runnable() {
            @Override public void run() { playbackLoop(); }
        }, "playback");
        playbackThread.start();
    }

    private void playbackLoop() {
        while (true) {
            short[] pcm;
            try {
                pcm = playbackQueue.poll(200, java.util.concurrent.TimeUnit.MILLISECONDS);
            } catch (InterruptedException e) {
                continue;
            }
            if (pcm == null) {
                if (!speakingActive) {
                    pauseTrack();
                }
                continue;
            }
            AudioTrack track = ensureTrack();
            if (track == null) continue;
            try {
                if (track.getPlayState() != AudioTrack.PLAYSTATE_PLAYING) {
                    track.play();
                }
                track.write(pcm, 0, pcm.length);
            } catch (Throwable t) {
                Log.w(TAG, "track write fail", t);
            }
        }
    }

    private AudioTrack ensureTrack() {
        if (audioTrack != null && audioTrack.getSampleRate() == PLAYBACK_RATE) {
            return audioTrack;
        }
        releaseTrack();
        int minBuf = AudioTrack.getMinBufferSize(PLAYBACK_RATE, AudioFormat.CHANNEL_OUT_MONO,
                AudioFormat.ENCODING_PCM_16BIT);
        int buf = Math.max(minBuf * 2, PLAYBACK_RATE / 2);
        // 用 STREAM_MUSIC（与 M1 的 MediaPlayer 同路由），保证 VOICE_COMMUNICATION 的 AEC 能拿到参考信号消回音
        audioTrack = new AudioTrack(AudioManager.STREAM_MUSIC, PLAYBACK_RATE,
                AudioFormat.CHANNEL_OUT_MONO, AudioFormat.ENCODING_PCM_16BIT,
                buf, AudioTrack.MODE_STREAM);
        audioTrack.setVolume(0.5f); // 降低播放响度，减小喇叭回音，给「说话打断」留出信噪比
        Log.i(TAG, "AUDIOTRACK|rate=" + PLAYBACK_RATE + " buf=" + buf + " vol=0.5");
        return audioTrack;
    }

    private void pauseTrack() {
        try {
            if (audioTrack != null && audioTrack.getPlayState() == AudioTrack.PLAYSTATE_PLAYING) {
                audioTrack.pause();
            }
        } catch (Throwable ignored) {
        }
    }

    private void releaseTrack() {
        try {
            if (audioTrack != null) {
                audioTrack.stop();
                audioTrack.release();
                audioTrack = null;
            }
        } catch (Throwable ignored) {
        }
    }

    @Override
    protected void onDestroy() {
        running = false;
        closeWs();
        releaseAudioRecord();
        releaseTrack();
        if (captureThread != null) captureThread.interrupt();
        if (uploadThread != null) uploadThread.interrupt();
        super.onDestroy();
    }
}
