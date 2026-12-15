package com.xiaochen.client;

import android.content.Context;
import android.graphics.Canvas;
import android.graphics.Color;
import android.graphics.Paint;
import android.graphics.Path;
import android.graphics.RadialGradient;
import android.graphics.RectF;
import android.graphics.Shader;
import android.graphics.SweepGradient;
import android.view.View;

/**
 * 小宸AI 主界面背景：深蓝星空渐变 + 底部光弧 + 两侧点阵声波 + 中央发光圆环与声波条。
 * 纯 Canvas 自绘，不依赖任何图片资源。
 */
public class GalaxyView extends View {

    private final Paint paint = new Paint(Paint.ANTI_ALIAS_FLAG);
    private int w, h;

    public GalaxyView(Context c) {
        super(c);
        // 发光效果需要软件层渲染
        setLayerType(LAYER_TYPE_SOFTWARE, null);
    }

    @Override
    protected void onSizeChanged(int W, int H, int oW, int oH) {
        w = W;
        h = H;
    }

    @Override
    protected void onDraw(Canvas c) {
        if (w == 0 || h == 0) return;
        drawBackground(c);
        drawSideDots(c);
        drawBottomArc(c);
        float cx = w / 2f;
        float cy = h * 0.42f;
        float r = Math.min(w, h) * 0.245f;
        drawGlobe(c, cx, cy, r);
    }

    private void drawBackground(Canvas c) {
        RadialGradient g = new RadialGradient(w / 2f, h * 0.40f, Math.max(w, h) * 0.82f,
                new int[]{0xFF1C3576, 0xFF0F1A46, 0xFF060A1E},
                new float[]{0f, 0.52f, 1f}, Shader.TileMode.CLAMP);
        paint.setShader(g);
        c.drawRect(0, 0, w, h, paint);
        paint.setShader(null);
    }

    private void drawSideDots(Canvas c) {
        float cy = h * 0.44f;
        float cx = w / 2f;
        float r = Math.min(w, h) * 0.245f;
        float inset = r + w * 0.03f;
        float dotR = Math.max(1.5f, h * 0.0035f);
        Paint dot = new Paint(Paint.ANTI_ALIAS_FLAG);
        float freq = (float) (Math.PI * 2 / (w * 0.62f));
        int bands = 3;
        for (int b = 0; b < bands; b++) {
            float amp = h * (0.045f + b * 0.026f);
            float phase = b * 1.15f;
            float step = Math.max(5f, w * 0.0055f);
            // 左侧
            for (float x = -w * 0.03f; x < cx - inset; x += step) {
                float t = x + w * 0.03f;
                float y = cy + amp * (float) Math.sin(freq * t + phase);
                float closeness = (x + w * 0.03f) / (cx - inset);
                int alpha = (int) (35 + 120 * Math.max(0, closeness));
                dot.setColor(Color.argb(Math.min(200, alpha), 70, 190, 255));
                c.drawCircle(x, y, dotR, dot);
            }
            // 右侧
            for (float x = cx + inset; x < w * 1.03f; x += step) {
                float y = cy + amp * (float) Math.sin(freq * x + phase + 1.9f);
                float closeness = (w * 1.03f - x) / (w * 1.03f - cx - inset);
                int alpha = (int) (35 + 110 * Math.max(0, closeness));
                dot.setColor(Color.argb(Math.min(200, alpha), 120, 170, 255));
                c.drawCircle(x, y, dotR, dot);
            }
        }
    }

    private void drawBottomArc(Canvas c) {
        Path p = new Path();
        p.moveTo(-w * 0.05f, h * 1.04f);
        p.quadTo(w / 2f, h * 0.88f, w * 1.05f, h * 1.04f);
        Paint arc = new Paint(Paint.ANTI_ALIAS_FLAG);
        arc.setStyle(Paint.Style.STROKE);
        arc.setStrokeWidth(Math.max(4f, h * 0.009f));
        arc.setColor(0xFF19D6FF);
        arc.setShadowLayer(h * 0.045f, 0, 0, 0xFF00C8FF);
        c.drawPath(p, arc);
    }

    private void drawGlobe(Canvas c, float cx, float cy, float r) {
        // 内部深色填充（环内底）
        Paint fill = new Paint(Paint.ANTI_ALIAS_FLAG);
        RadialGradient fg = new RadialGradient(cx, cy, r,
                new int[]{0x3A16306B, 0x1A0A1A3A, 0x08000000},
                new float[]{0f, 0.6f, 1f}, Shader.TileMode.CLAMP);
        fill.setShader(fg);
        c.drawCircle(cx, cy, r * 0.94f, fill);
        fill.setShader(null);

        // 彩色光环（斜向 青→蓝→紫 + 光晕）
        Paint ring = new Paint(Paint.ANTI_ALIAS_FLAG);
        ring.setStyle(Paint.Style.STROKE);
        ring.setStrokeWidth(r * 0.05f);
        android.graphics.LinearGradient lg = new android.graphics.LinearGradient(
                cx - r, cy + r, cx + r, cy - r,
                new int[]{0xFF6FE6FF, 0xFF3AA8FF, 0xFF5A6BFF, 0xFF8B5CF6},
                new float[]{0f, 0.45f, 0.8f, 1f}, Shader.TileMode.CLAMP);
        ring.setShader(lg);
        ring.setShadowLayer(r * 0.30f, 0, 0, 0xFF18C8FF);
        c.drawCircle(cx, cy, r, ring);
        ring.setShader(null);

        // 环内侧细亮边
        Paint inner = new Paint(Paint.ANTI_ALIAS_FLAG);
        inner.setStyle(Paint.Style.STROKE);
        inner.setStrokeWidth(r * 0.012f);
        inner.setColor(0xCCE8FAFF);
        c.drawCircle(cx, cy, r * 0.965f, inner);

        drawBars(c, cx, cy, r);
    }

    private void drawBars(Canvas c, float cx, float cy, float r) {
        int n = 9;
        float barW = r * 0.058f;
        float gap = r * 0.072f;
        float maxH = r * 0.62f;
        float[] base = {0.16f, 0.34f, 0.52f, 0.74f, 1.0f, 0.74f, 0.52f, 0.34f, 0.16f};
        Paint bar = new Paint(Paint.ANTI_ALIAS_FLAG);
        bar.setColor(Color.WHITE);
        float totalW = n * barW + (n - 1) * gap;
        float startX = cx - totalW / 2f;
        for (int i = 0; i < n; i++) {
            float bh = maxH * base[i];
            float left = startX + i * (barW + gap);
            RectF rr = new RectF(left, cy - bh / 2f, left + barW, cy + bh / 2f);
            float rad = barW / 2f;
            c.drawRoundRect(rr, rad, rad, bar);
        }
    }
}
