package com.xiaochen.kwstest;

import android.Manifest;
import android.app.Activity;
import android.content.pm.PackageManager;
import android.graphics.Color;
import android.media.AudioFormat;
import android.media.AudioRecord;
import android.media.MediaPlayer;
import android.media.MediaRecorder;
import android.os.Bundle;
import android.os.SystemClock;
import android.util.Log;
import android.view.Gravity;
import android.view.View;
import android.view.WindowManager;
import android.widget.LinearLayout;
import android.widget.ProgressBar;
import android.widget.TextView;

import com.k2fsa.sherpa.onnx.FeatureConfig;
import com.k2fsa.sherpa.onnx.KeywordSpotter;
import com.k2fsa.sherpa.onnx.KeywordSpotterConfig;
import com.k2fsa.sherpa.onnx.KeywordSpotterResult;
import com.k2fsa.sherpa.onnx.OnlineModelConfig;
import com.k2fsa.sherpa.onnx.OnlineStream;
import com.k2fsa.sherpa.onnx.OnlineTransducerModelConfig;

import java.io.BufferedWriter;
import java.io.File;
import java.io.FileOutputStream;
import java.io.IOException;
import java.io.OutputStreamWriter;
import java.io.RandomAccessFile;
import java.nio.charset.StandardCharsets;
import java.text.SimpleDateFormat;
import java.util.ArrayList;
import java.util.Date;
import java.util.Locale;

/**
 * 小宸AI · 唤醒率验证工具
 *
 * 做一件事：持续从麦克风采集 16k 单声道音频，喂给 sherpa-onnx KWS，
 * 把每一次「检测到唤醒词」连同相对时间戳写进 logcat 和 CSV，同时把整段音频存成 WAV。
 *
 * 设计目标是被电脑端脚本驱动着跑，而不是给人点着玩：
 *   adb shell am start -n com.xiaochen.kwstest/.MainActivity \
 *       --es modelDir /sdcard/xiaochen/kws-model \
 *       --es keywords "x iǎo ch én x iǎo ch én @小宸小宸" \
 *       --ei durationSec 120
 *
 * 输出（都在 /sdcard/Android/data/com.xiaochen.kwstest/files/ 下）：
 *   kws-<时间>.csv   DETECT/LEVEL/START/END 等结构化事件
 *   kws-<时间>.wav   本次会话的完整录音，可在 PC 上离线复算
 */
public class MainActivity extends Activity {

    private static final String TAG = "XCHEN_KWS";

    /** 采样率必须与 KWS 模型的 feature 配置一致。 */
    private static final int SAMPLE_RATE = 16000;

    /** 每次读取 100ms 音频，与官方 demo 保持一致。 */
    private static final int CHUNK_SAMPLES = 1600;

    private static final int REQ_RECORD = 1001;

    // ---- 由 Intent 驱动的参数 ----
    private String modelDir = "/sdcard/xiaochen/kws-model";
    private String keywordsInline = "";
    private int durationSec = 0;          // 0 = 不限时
    private String audioSourceName = "mic";
    private boolean saveWav = true;
    private float keywordsScore = 1.5f;
    private float keywordsThreshold = 0.25f;
    private int numThreads = 1;
    private int cooldownMs = 2500;
    private String noiseFile = "";
    private float noiseGain = 0.6f;

    // ---- 运行期状态 ----
    private KeywordSpotter kws;
    private AudioRecord audioRecord;
    private MediaPlayer noisePlayer;
    private volatile boolean running = false;
    private Thread captureThread;

    private File outDir;
    private BufferedWriter csv;
    private WavWriter wav;
    private long sessionStartElapsed;
    private long sessionStartEpoch;
    private int detectionCount = 0;
    private volatile int lastLevel = 0;

    // ---- UI ----
    private TextView tvStatus;
    private TextView tvCount;
    private TextView tvLast;
    private ProgressBar levelBar;

    @Override
    protected void onCreate(Bundle savedInstanceState) {
        super.onCreate(savedInstanceState);
        getWindow().addFlags(WindowManager.LayoutParams.FLAG_KEEP_SCREEN_ON);

        readIntentParams();
        buildUi();

        outDir = getExternalFilesDir(null);
        if (outDir == null) {
            outDir = getFilesDir();
        }
        //noinspection ResultOfMethodCallIgnored
        outDir.mkdirs();

        if (checkSelfPermission(Manifest.permission.RECORD_AUDIO) != PackageManager.PERMISSION_GRANTED) {
            requestPermissions(new String[]{Manifest.permission.RECORD_AUDIO}, REQ_RECORD);
            setStatus("等待录音权限…");
            return;
        }
        startSession();
    }

    @Override
    public void onRequestPermissionsResult(int requestCode, String[] permissions, int[] grantResults) {
        super.onRequestPermissionsResult(requestCode, permissions, grantResults);
        if (requestCode == REQ_RECORD) {
            if (grantResults.length > 0 && grantResults[0] == PackageManager.PERMISSION_GRANTED) {
                startSession();
            } else {
                setStatus("录音权限被拒绝，无法测试");
            }
        }
    }

    private void readIntentParams() {
        if (getIntent() == null) return;
        String v;
        if ((v = getIntent().getStringExtra("modelDir")) != null) modelDir = v;
        if ((v = getIntent().getStringExtra("keywords")) != null) keywordsInline = v;
        if ((v = getIntent().getStringExtra("src")) != null) audioSourceName = v;
        int i;
        if ((i = getIntent().getIntExtra("durationSec", -1)) >= 0) durationSec = i;
        if ((i = getIntent().getIntExtra("threads", -1)) > 0) numThreads = i;
        if ((i = getIntent().getIntExtra("cooldownMs", -1)) >= 0) cooldownMs = i;
        float f;
        if ((f = getIntent().getFloatExtra("keywordsScore", Float.NaN)) == f) keywordsScore = f;
        if ((f = getIntent().getFloatExtra("keywordsThreshold", Float.NaN)) == f) keywordsThreshold = f;
        if ((f = getIntent().getFloatExtra("noiseGain", Float.NaN)) == f) noiseGain = f;
        if ((v = getIntent().getStringExtra("noiseFile")) != null) noiseFile = v;
        saveWav = getIntent().getBooleanExtra("saveWav", true);
    }

    // ------------------------------------------------------------------ UI

    private void buildUi() {
        LinearLayout root = new LinearLayout(this);
        root.setOrientation(LinearLayout.VERTICAL);
        root.setBackgroundColor(Color.parseColor("#101820"));
        root.setPadding(48, 40, 48, 40);
        root.setGravity(Gravity.CENTER_HORIZONTAL);

        TextView title = new TextView(this);
        title.setText("小宸AI · 唤醒率测试");
        title.setTextColor(Color.WHITE);
        title.setTextSize(30);
        root.addView(title);

        tvStatus = new TextView(this);
        tvStatus.setTextColor(Color.parseColor("#8fd6a0"));
        tvStatus.setTextSize(22);
        tvStatus.setPadding(0, 24, 0, 8);
        root.addView(tvStatus);

        tvCount = new TextView(this);
        tvCount.setTextColor(Color.parseColor("#ffd479"));
        tvCount.setTextSize(72);
        tvCount.setPadding(0, 24, 0, 0);
        root.addView(tvCount);

        tvLast = new TextView(this);
        tvLast.setTextColor(Color.WHITE);
        tvLast.setTextSize(26);
        root.addView(tvLast);

        levelBar = new ProgressBar(this, null, android.R.attr.progressBarStyleHorizontal);
        levelBar.setMax(100);
        LinearLayout.LayoutParams lp = new LinearLayout.LayoutParams(
                LinearLayout.LayoutParams.MATCH_PARENT, 24);
        lp.topMargin = 32;
        root.addView(levelBar, lp);

        setContentView(root);
        tvCount.setText("0");
        tvLast.setText("等待唤醒…");
    }

    private void setStatus(final String s) {
        Log.i(TAG, "STATUS|" + s);
        runOnUiThread(new Runnable() {
            public void run() {
                tvStatus.setText(s);
            }
        });
    }

    // -------------------------------------------------------------- session

    private void startSession() {
        sessionStartElapsed = SystemClock.elapsedRealtime();
        sessionStartEpoch = System.currentTimeMillis();
        String stamp = new SimpleDateFormat("yyyyMMdd-HHmmss", Locale.US).format(new Date());

        try {
            File csvFile = new File(outDir, "kws-" + stamp + ".csv");
            csv = new BufferedWriter(new OutputStreamWriter(
                    new FileOutputStream(csvFile), StandardCharsets.UTF_8));
            if (saveWav) {
                wav = new WavWriter(new File(outDir, "kws-" + stamp + ".wav"), SAMPLE_RATE, 1);
            }
            Log.i(TAG, "OUTFILES|" + outDir.getAbsolutePath() + "|" + csvFile.getName());
        } catch (IOException e) {
            Log.e(TAG, "open output failed", e);
        }

        event("START", "epoch=" + sessionStartEpoch
                + " modelDir=" + modelDir
                + " src=" + audioSourceName
                + " durationSec=" + durationSec
                + " threads=" + numThreads
                + " keywords=" + (keywordsInline.isEmpty() ? "<file>" : keywordsInline));

        setStatus("加载模型…");
        new Thread(new Runnable() {
            public void run() {
                try {
                    loadModel();
                } catch (Throwable t) {
                    Log.e(TAG, "model load failed", t);
                    event("ERROR", "model_load|" + t.getClass().getSimpleName() + "|" + t.getMessage());
                    setStatus("模型加载失败：" + t.getMessage());
                    return;
                }
                startCapture();
            }
        }, "kws-init").start();
    }

    private AudioRecord createAudioRecord() {
        int source;
        if ("vr".equals(audioSourceName)) {
            source = MediaRecorder.AudioSource.VOICE_RECOGNITION;
        } else if ("vc".equals(audioSourceName)) {
            source = MediaRecorder.AudioSource.VOICE_COMMUNICATION;
        } else {
            source = MediaRecorder.AudioSource.MIC;
        }
        int channel = AudioFormat.CHANNEL_IN_MONO;
        int format = AudioFormat.ENCODING_PCM_16BIT;
        int minBytes = AudioRecord.getMinBufferSize(SAMPLE_RATE, channel, format);
        int bufBytes = Math.max(minBytes * 2, CHUNK_SAMPLES * 2 * 4);
        log("BUFSIZE|min=" + minBytes + " use=" + bufBytes);
        return new AudioRecord(source, SAMPLE_RATE, channel, format, bufBytes);
    }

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

        event("MODEL", "encoder=" + encoder + " decoder=" + decoder + " joiner=" + joiner);
        for (String p : new String[]{encoder, decoder, joiner, tokens, keywordsFile}) {
            File f = new File(p);
            if (!f.exists()) {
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
        model.setNumThreads(numThreads);
        model.setModelType("zipformer2");
        model.setProvider("cpu");
        model.setDebug(false);

        KeywordSpotterConfig cfg = new KeywordSpotterConfig();
        cfg.setFeatConfig(feat);
        cfg.setModelConfig(model);
        cfg.setKeywordsFile(keywordsFile);
        cfg.setKeywordsScore(keywordsScore);
        cfg.setKeywordsThreshold(keywordsThreshold);
        cfg.setMaxActivePaths(4);
        cfg.setNumTrailingBlanks(2);

        kws = new KeywordSpotter(null, cfg);
        long ms = SystemClock.elapsedRealtime() - t0;
        event("MODEL_OK", "load_ms=" + ms);
        setStatus("模型就绪（" + ms + "ms）");
    }

    /** 优先取 int8 量化版，没有就退回 fp32。 */
    private String pick(File dir, String first, String second) {
        File a = new File(dir, first);
        if (a.exists()) return a.getAbsolutePath();
        return new File(dir, second).getAbsolutePath();
    }

    private void startCapture() {
        audioRecord = createAudioRecord();
        if (audioRecord.getState() != AudioRecord.STATE_INITIALIZED) {
            event("ERROR", "audiorecord_init_failed");
            setStatus("麦克风初始化失败");
            return;
        }
        running = true;
        audioRecord.startRecording();
        event("CAPTURE_START", "state=" + audioRecord.getRecordingState());
        setStatus("监听中…");
        startNoise();

        captureThread = new Thread(new Runnable() {
            public void run() {
                loop();
            }
        }, "kws-capture");
        captureThread.start();
    }

    private void startNoise() {
        if (noiseFile == null || noiseFile.isEmpty()) {
            return;
        }
        File f = new File(noiseFile);
        if (!f.exists()) {
            event("ERROR", "noise_missing|" + noiseFile);
            return;
        }
        try {
            noisePlayer = new MediaPlayer();
            noisePlayer.setDataSource(noiseFile);
            noisePlayer.setLooping(true);
            noisePlayer.setVolume(noiseGain, noiseGain);
            noisePlayer.prepare();
            noisePlayer.start();
            event("NOISE_START", "file=" + noiseFile + " gain=" + noiseGain
                    + " dur_ms=" + noisePlayer.getDuration());
        } catch (Throwable t) {
            Log.e(TAG, "noise playback failed", t);
            event("ERROR", "noise_fail|" + t.getClass().getSimpleName());
            releaseNoise();
        }
    }

    private void releaseNoise() {
        if (noisePlayer == null) {
            return;
        }
        try {
            noisePlayer.stop();
            noisePlayer.release();
        } catch (Throwable ignored) {
        }
        noisePlayer = null;
    }

    private void loop() {
        String inline = keywordsInline.replace("\n", "/").trim();
        OnlineStream stream = inline.isEmpty() ? kws.createStream("") : kws.createStream(inline);
        if (stream.getPtr() == 0L) {
            event("ERROR", "create_stream_failed");
            setStatus("创建音频流失败（关键词不合法？）");
            running = false;
            return;
        }
        event("STREAM_OK", "inline=" + !inline.isEmpty());

        short[] buf = new short[CHUNK_SAMPLES];
        float[] samples = new float[CHUNK_SAMPLES];
        long audioSamplesFed = 0;
        long lastPerfAt = SystemClock.elapsedRealtime();
        int levelTick = 0;
        long cooldownUntil = 0;

        while (running) {
            int n = audioRecord.read(buf, 0, buf.length);
            if (n <= 0) {
                event("ERROR", "read_" + n);
                continue;
            }

            double sum = 0;
            for (int i = 0; i < n; i++) {
                samples[i] = buf[i] / 32768.0f;
                sum += (double) buf[i] * buf[i];
            }
            int rms = (int) Math.sqrt(sum / Math.max(1, n));
            lastLevel = Math.min(100, rms * 100 / 3000);

            if (wav != null) {
                wav.write(buf, n);
            }

            long now = SystemClock.elapsedRealtime();
            audioSamplesFed += n;

            // 每 1 秒记录一次电平，用来确认麦克风真的有声音进来
            if (++levelTick % 10 == 0) {
                event("LEVEL", "t=" + (now - sessionStartElapsed) + " rms=" + rms);
                runOnUiThread(new Runnable() {
                    public void run() {
                        levelBar.setProgress(lastLevel);
                    }
                });
            }

            // 每 5 秒算一次实时率：喂进去的音频秒数 / 实际耗时秒数。
            // 明显小于 1 说明处理跟不上实时，KWS 会漏检。
            if (now - lastPerfAt >= 5000) {
                double audioSec = audioSamplesFed / (double) SAMPLE_RATE;
                double wallSec = (now - lastPerfAt) / 1000.0;
                event("PERF", String.format(Locale.US, "rtf=%.3f audio=%.1f wall=%.1f",
                        audioSec / Math.max(0.001, wallSec), audioSec, wallSec));
                audioSamplesFed = 0;
                lastPerfAt = now;
            }

            // 冷却期内仍然要喂音频、要解码。
            // 早期版本在这里直接 continue 跳过，结果冷却那 2.5 秒的音频整段被丢掉，
            // 孩子说得密（2 秒一句）时会连续漏检——实测实时 50% vs 离线 70%。
            // 正确做法：始终喂、始终解，只是在冷却期内不"上报"检测结果。
            stream.acceptWaveform(samples, SAMPLE_RATE);
            while (kws.isReady(stream)) {
                kws.decode(stream);
                KeywordSpotterResult r = kws.getResult(stream);
                String kw = r.getKeyword();
                if (kw != null && !kw.isEmpty()) {
                    // 无论是否上报都要 reset，否则解码器会卡在这次命中上，听不到下一句
                    kws.reset(stream);
                    if (now < cooldownUntil) {
                        continue;
                    }
                    cooldownUntil = SystemClock.elapsedRealtime() + cooldownMs;
                    onDetected(kw, now, rms);
                    break;
                }
            }

            // 到点自动收工，方便脚本按固定时长跑
            if (durationSec > 0 && now - sessionStartElapsed >= durationSec * 1000L) {
                event("TIMEOUT", "durationSec=" + durationSec);
                break;
            }
        }

        finishSession(stream);
    }

    private void onDetected(final String keyword, long now, final int rms) {
        detectionCount++;
        final int n = detectionCount;
        final long t = now - sessionStartElapsed;
        event("DETECT", "n=" + n + " t=" + t + " epoch=" + System.currentTimeMillis()
                + " kw=" + keyword + " rms=" + rms);
        runOnUiThread(new Runnable() {
            public void run() {
                tvCount.setText(String.valueOf(n));
                tvLast.setText("最近唤醒：" + keyword + "  @" + (t / 1000.0) + "s");
            }
        });
    }

    private void finishSession(OnlineStream stream) {
        running = false;
        releaseNoise();
        try {
            if (stream != null) stream.release();
        } catch (Throwable ignored) {
        }
        event("END", "detections=" + detectionCount);
        try {
            if (audioRecord != null) {
                audioRecord.stop();
                audioRecord.release();
                audioRecord = null;
            }
        } catch (Throwable ignored) {
        }
        if (wav != null) {
            wav.close();
            wav = null;
        }
        if (csv != null) {
            try {
                csv.flush();
                csv.close();
            } catch (IOException ignored) {
            }
            csv = null;
        }
        setStatus("测试结束，共唤醒 " + detectionCount + " 次");
        runOnUiThread(new Runnable() {
            public void run() {
                tvLast.setText("结果已写入 " + outDir.getAbsolutePath());
            }
        });
        Log.i(TAG, "SESSION_DONE|detections=" + detectionCount);
    }

    // ---------------------------------------------------------------- output

    private void log(String line) {
        Log.i(TAG, line);
    }

    /** 同一条事件同时进 logcat 和 CSV，脚本两边都能抓。 */
    private synchronized void event(String kind, String detail) {
        long t = SystemClock.elapsedRealtime() - sessionStartElapsed;
        String line = kind + "|t=" + t + "|" + detail;
        Log.i(TAG, line);
        if (csv != null) {
            try {
                csv.write(t + "\t" + kind + "\t" + detail + "\n");
                csv.flush();
            } catch (IOException ignored) {
            }
        }
    }

    @Override
    protected void onDestroy() {
        running = false;
        super.onDestroy();
    }

    /** 边录边写 WAV：头部先占位，每隔约 1 秒回填一次长度，进程被杀也能解读。 */
    private static class WavWriter {
        private final RandomAccessFile raf;
        private final int sampleRate;
        private final int channels;
        private long dataBytes = 0;
        private long lastPatch = 0;

        WavWriter(File f, int sampleRate, int channels) throws IOException {
            this.sampleRate = sampleRate;
            this.channels = channels;
            raf = new RandomAccessFile(f, "rw");
            raf.setLength(0);
            writeHeader(0);
        }

        private void writeHeader(long dataLen) throws IOException {
            raf.seek(0);
            int byteRate = sampleRate * channels * 2;
            int blockAlign = channels * 2;
            ByteBuilder b = new ByteBuilder();
            b.ascii("RIFF").u32(36 + dataLen).ascii("WAVE");
            b.ascii("fmt ").u32(16).u16(1).u16(channels)
                    .u32(sampleRate).u32(byteRate).u16(blockAlign).u16(16);
            b.ascii("data").u32(dataLen);
            raf.write(b.bytes());
        }

        synchronized void write(short[] buf, int n) {
            try {
                raf.seek(44 + dataBytes);
                byte[] b = new byte[n * 2];
                for (int i = 0; i < n; i++) {
                    b[i * 2] = (byte) (buf[i] & 0xFF);
                    b[i * 2 + 1] = (byte) ((buf[i] >> 8) & 0xFF);
                }
                raf.write(b);
                dataBytes += b.length;
                long now = SystemClock.elapsedRealtime();
                if (now - lastPatch > 1000) {
                    writeHeader(dataBytes);
                    lastPatch = now;
                }
            } catch (IOException ignored) {
            }
        }

        synchronized void close() {
            try {
                writeHeader(dataBytes);
                raf.close();
            } catch (IOException ignored) {
            }
        }
    }

    private static class ByteBuilder {
        private final ArrayList<Byte> out = new ArrayList<>();

        ByteBuilder ascii(String s) {
            for (int i = 0; i < s.length(); i++) out.add((byte) s.charAt(i));
            return this;
        }

        ByteBuilder u32(long v) {
            out.add((byte) (v & 0xFF));
            out.add((byte) ((v >> 8) & 0xFF));
            out.add((byte) ((v >> 16) & 0xFF));
            out.add((byte) ((v >> 24) & 0xFF));
            return this;
        }

        ByteBuilder u16(int v) {
            out.add((byte) (v & 0xFF));
            out.add((byte) ((v >> 8) & 0xFF));
            return this;
        }

        byte[] bytes() {
            byte[] b = new byte[out.size()];
            for (int i = 0; i < b.length; i++) b[i] = out.get(i);
            return b;
        }
    }
}
