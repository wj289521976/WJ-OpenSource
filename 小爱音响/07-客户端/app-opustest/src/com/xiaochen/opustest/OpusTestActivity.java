package com.xiaochen.opustest;

import android.app.Activity;
import android.media.MediaCodecInfo;
import android.media.MediaCodecList;
import android.os.Bundle;
import android.os.SystemClock;
import android.util.Log;
import android.view.Gravity;
import android.view.WindowManager;
import android.widget.LinearLayout;
import android.widget.TextView;

import io.github.jaredmdobson.concentus.OpusApplication;
import io.github.jaredmdobson.concentus.OpusDecoder;
import io.github.jaredmdobson.concentus.OpusEncoder;

import java.io.File;
import java.io.FileOutputStream;
import java.io.IOException;
import java.nio.charset.StandardCharsets;
import java.util.ArrayList;
import java.util.List;
import java.util.Locale;

/**
 * concentus 最小诊断：定位 encode/decode 往返相关性≈0 的问题。
 * 多组配置，每组做「20 帧编码 → 解码 → 相关系数」，并打印首包 hex 与首帧样本。
 */
public class OpusTestActivity extends Activity {

    private static final String TAG = "XCHEN_OPUS";
    private static final int BITRATE = 32000;

    private TextView tvStatus;
    private File outDir;
    private final StringBuilder result = new StringBuilder();

    @Override
    protected void onCreate(Bundle savedInstanceState) {
        super.onCreate(savedInstanceState);
        getWindow().addFlags(WindowManager.LayoutParams.FLAG_KEEP_SCREEN_ON);

        LinearLayout root = new LinearLayout(this);
        root.setGravity(Gravity.CENTER);
        root.setPadding(48, 48, 48, 48);
        tvStatus = new TextView(this);
        tvStatus.setTextSize(22);
        tvStatus.setTextColor(0xFFFFFFFF);
        root.addView(tvStatus);
        setContentView(root);

        outDir = getExternalFilesDir(null);
        if (outDir == null) outDir = getFilesDir();
        //noinspection ResultOfMethodCallIgnored
        outDir.mkdirs();

        setStatus("running opus diag...");
        new Thread(new Runnable() {
            @Override public void run() {
                try {
                    runTest();
                } catch (Throwable t) {
                    line("FATAL|" + t.getClass().getSimpleName() + "|" + t.getMessage());
                    Log.e(TAG, "fatal", t);
                    finish("FATAL: " + t.getMessage());
                }
            }
        }, "opus-test").start();
    }

    private void line(String s) {
        Log.i(TAG, s);
        result.append(s).append('\n');
    }

    private void setStatus(final String s) {
        Log.i(TAG, "STATUS|" + s);
        runOnUiThread(new Runnable() {
            @Override public void run() { tvStatus.setText(s); }
        });
    }

    private void finish(String status) {
        try {
            File f = new File(outDir, "result.txt");
            FileOutputStream fo = new FileOutputStream(f);
            fo.write(result.toString().getBytes(StandardCharsets.UTF_8));
            fo.close();
            line("RESULT_FILE|" + f.getAbsolutePath());
        } catch (IOException e) {
            Log.e(TAG, "write result failed", e);
        }
        setStatus(status);
    }

    private void runTest() {
        StringBuilder sb = new StringBuilder();
        try {
            MediaCodecList list = new MediaCodecList(MediaCodecList.ALL_CODECS);
            for (MediaCodecInfo info : list.getCodecInfos()) {
                for (String type : info.getSupportedTypes()) {
                    if ("audio/opus".equalsIgnoreCase(type)) {
                        sb.append(info.getName())
                          .append(info.isEncoder() ? ":enc" : ":dec")
                          .append(";");
                    }
                }
            }
        } catch (Throwable t) {
            sb.append("list_error:").append(t.getMessage());
        }
        line("CODECLIST|" + sb);

        diag("cfg_default_sine", 16000, false, false, false, false);
        diag("cfg_complex0_sine", 16000, true, false, false, false);
        diag("cfg_bitrate_sine", 16000, false, true, false, false);
        diag("cfg_full_sine", 16000, true, true, true, false);
        diag("cfg_full_voiced", 16000, true, true, true, true);
        finish("see logcat");
    }

    private void diag(String name, int sr, boolean setComplex, boolean setBitrate,
                      boolean setVbr, boolean voiced) {
        int frameSamples = sr * 60 / 1000;
        short[] pcm = voiced ? genVoiced(sr, frameSamples * 20) : genSine(sr, frameSamples * 20);
        try {
            OpusEncoder enc = new OpusEncoder(sr, 1, OpusApplication.OPUS_APPLICATION_VOIP);
            if (setComplex) enc.setComplexity(0);
            if (setBitrate) enc.setBitrate(BITRATE);
            if (setVbr) enc.setUseVBR(false);

            List<byte[]> packets = new ArrayList<>();
            byte[] out = new byte[4000];
            long t0 = SystemClock.elapsedRealtime();
            int total = 0;
            for (int off = 0; off < pcm.length; off += frameSamples) {
                short[] frame = new short[frameSamples];
                System.arraycopy(pcm, off, frame, 0, frameSamples);
                int len = enc.encode(frame, 0, frameSamples, out, 0, out.length);
                if (len <= 0) {
                    line(name + "|ENC_FAIL|len=" + len);
                    return;
                }
                byte[] pkt = new byte[len];
                System.arraycopy(out, 0, pkt, 0, len);
                packets.add(pkt);
                total += len;
            }
            long encMs = SystemClock.elapsedRealtime() - t0;

            // decode all frames with concentus
            OpusDecoder dec = new OpusDecoder(sr, 1);
            short[] full = new short[pcm.length];
            int pos = 0;
            short[] tmp = new short[frameSamples * 2];
            for (byte[] p : packets) {
                int ds = dec.decode(p, 0, p.length, tmp, 0, frameSamples, false);
                if (ds > 0 && pos + ds <= full.length) {
                    System.arraycopy(tmp, 0, full, pos, ds);
                    pos += ds;
                }
            }
            line(name + "|firstPkt=" + packets.get(0).length + "B " + hex(packets.get(0), 12)
                    + " totalBytes=" + total + " encMs=" + encMs + " dec=" + pos);
            line(name + "|" + analyze(pcm, full));
            line(name + "|orig@0=" + shorts(pcm, 0)
                    + " dec@0=" + shorts(full, 0));
            line(name + "|orig@500=" + shorts(pcm, 500)
                    + " dec@500=" + shorts(full, 500));
            line(name + "|orig@2000=" + shorts(pcm, 2000)
                    + " dec@2000=" + shorts(full, 2000));
        } catch (Throwable t) {
            line(name + "|ERROR|" + t.getClass().getSimpleName() + "|" + t.getMessage());
            Log.e(TAG, name + " failed", t);
        }
    }

    private short[] genSine(int sr, int n) {
        short[] pcm = new short[n];
        for (int i = 0; i < n; i++) {
            pcm[i] = (short) Math.round(0.4 * 32767 * Math.sin(2 * Math.PI * 440 * i / sr));
        }
        return pcm;
    }

    private short[] genVoiced(int sr, int n) {
        short[] pcm = new short[n];
        for (int i = 0; i < n; i++) {
            double t = i / (double) sr;
            double f0 = 170 + 60 * Math.sin(2 * Math.PI * 0.4 * t);
            double v = 0;
            for (int h = 1; h <= 8; h++) {
                v += (1.0 / h) * Math.sin(2 * Math.PI * f0 * h * t);
            }
            pcm[i] = (short) Math.round(v / 2.7 * 0.6 * 32767);
        }
        return pcm;
    }

    /** 在 0..maxLag 内找最佳时移，返回该时移下的互相关系数，判断是否只是延迟。 */
    private String analyze(short[] a, short[] b) {
        int n = Math.min(a.length, b.length);
        if (n < 2000) return "too short";
        int start = n / 4, len = n / 2;
        int bestLag = 0;
        double bestC = -1;
        for (int lag = 0; lag <= 1500; lag++) {
            if (start + len + lag > n) break;
            double num = 0, da = 0, db = 0;
            for (int i = 0; i < len; i++) {
                double x = a[start + i] / 32768.0;
                double y = b[start + i + lag] / 32768.0;
                num += x * y; da += x * x; db += y * y;
            }
            double den = Math.sqrt(da) * Math.sqrt(db);
            double c = den > 1e-9 ? num / den : 0;
            if (c > bestC) { bestC = c; bestLag = lag; }
        }
        return "bestLag=" + bestLag + " bestCorr=" + fmt(bestC);
    }

    private String hex(byte[] b, int max) {
        StringBuilder s = new StringBuilder();
        for (int i = 0; i < Math.min(b.length, max); i++) {
            if (i > 0) s.append(' ');
            s.append(String.format(Locale.US, "%02x", b[i] & 0xff));
        }
        return s.toString();
    }

    private String shorts(short[] a, int off) {
        StringBuilder s = new StringBuilder();
        for (int i = 0; i < 8; i++) s.append(a[off + i]).append(',');
        return s.toString();
    }

    private String fmt(double v) {
        return String.format(Locale.US, "%.4f", v);
    }
}
