package com.xiaochen.client;

import android.util.Base64;

import java.io.ByteArrayOutputStream;
import java.io.IOException;
import java.io.InputStream;
import java.io.OutputStream;
import java.net.InetSocketAddress;
import java.net.Socket;
import java.net.URI;
import java.nio.charset.StandardCharsets;
import java.security.SecureRandom;
import java.util.LinkedHashMap;
import java.util.Map;

/**
 * 极简 WebSocket 客户端（RFC 6455，仅 ws://，无第三方依赖）。
 *
 * 只实现小智协议需要的部分：HTTP Upgrade 握手、文本帧（JSON）、二进制帧（Opus）、
 * 客户端掩码、服务端不掩码、ping/pong、close。不支持分片（服务端不会分片）。
 */
public class XiaozhiWebSocket {

    public interface Listener {
        void onOpen();
        void onText(String text);
        void onBinary(byte[] data);
        void onClose(String reason);
        void onError(Throwable t);
    }

    private final String host;
    private final int port;
    private final String pathAndQuery;
    private final Map<String, String> headers;
    private final Listener listener;
    private final SecureRandom random = new SecureRandom();

    private Socket socket;
    private InputStream in;
    private OutputStream out;
    private volatile boolean running = false;
    private Thread readerThread;

    public XiaozhiWebSocket(String url, Map<String, String> headers, Listener listener) throws Exception {
        URI uri = new URI(url);
        if (!"ws".equalsIgnoreCase(uri.getScheme())) {
            throw new IllegalArgumentException("only ws:// is supported, got " + uri.getScheme());
        }
        this.host = uri.getHost();
        this.port = uri.getPort() > 0 ? uri.getPort() : 80;
        String p = uri.getRawPath();
        if (p == null || p.isEmpty()) p = "/";
        if (uri.getRawQuery() != null) p = p + "?" + uri.getRawQuery();
        this.pathAndQuery = p;
        this.headers = headers;
        this.listener = listener;
    }

    public void connect() throws IOException {
        socket = new Socket();
        socket.connect(new InetSocketAddress(host, port), 10000);
        socket.setTcpNoDelay(true);
        socket.setSoTimeout(0);
        in = socket.getInputStream();
        out = socket.getOutputStream();

        byte[] keyBytes = new byte[16];
        random.nextBytes(keyBytes);
        String key = Base64.encodeToString(keyBytes, Base64.NO_WRAP);

        StringBuilder req = new StringBuilder();
        req.append("GET ").append(pathAndQuery).append(" HTTP/1.1\r\n");
        req.append("Host: ").append(host);
        if (port != 80) req.append(':').append(port);
        req.append("\r\n");
        req.append("Upgrade: websocket\r\n");
        req.append("Connection: Upgrade\r\n");
        req.append("Sec-WebSocket-Key: ").append(key).append("\r\n");
        req.append("Sec-WebSocket-Version: 13\r\n");
        for (Map.Entry<String, String> e : headers.entrySet()) {
            req.append(e.getKey()).append(": ").append(e.getValue()).append("\r\n");
        }
        req.append("\r\n");
        out.write(req.toString().getBytes(StandardCharsets.US_ASCII));
        out.flush();

        String status = readStatusLine();
        if (status == null || !status.contains("101")) {
            throw new IOException("WebSocket handshake failed: " + status);
        }
        // drain remaining handshake headers until the empty line
        while (true) {
            String line = readHeaderLine();
            if (line == null || line.isEmpty()) break;
        }

        running = true;
        readerThread = new Thread(new Runnable() {
            @Override public void run() { readLoop(); }
        }, "ws-reader");
        readerThread.start();
        listener.onOpen();
    }

    public synchronized void sendText(String s) throws IOException {
        sendFrame(0x1, s.getBytes(StandardCharsets.UTF_8));
    }

    public synchronized void sendBinary(byte[] data) throws IOException {
        sendFrame(0x2, data);
    }

    public void close() {
        running = false;
        try {
            if (out != null) sendFrame(0x8, new byte[0]);
        } catch (Throwable ignored) {
        }
        closeQuietly();
    }

    public boolean isRunning() {
        return running;
    }

    // ---------------------------------------------------------------- frames

    private synchronized void sendFrame(int opcode, byte[] payload) throws IOException {
        byte[] mask = new byte[4];
        random.nextBytes(mask);
        ByteArrayOutputStream hdr = new ByteArrayOutputStream();
        hdr.write(0x80 | opcode);
        int len = payload.length;
        if (len <= 125) {
            hdr.write(0x80 | len);
        } else if (len <= 65535) {
            hdr.write(0x80 | 126);
            hdr.write((len >> 8) & 0xff);
            hdr.write(len & 0xff);
        } else {
            hdr.write(0x80 | 127);
            for (int i = 7; i >= 0; i--) hdr.write((int) ((len >> (8 * i)) & 0xff));
        }
        hdr.write(mask);
        byte[] masked = new byte[payload.length];
        for (int i = 0; i < payload.length; i++) {
            masked[i] = (byte) (payload[i] ^ mask[i & 3]);
        }
        out.write(hdr.toByteArray());
        out.write(masked);
        out.flush();
    }

    private void readLoop() {
        try {
            while (running) {
                int b0 = in.read();
                if (b0 == -1) {
                    listener.onClose("eof");
                    break;
                }
                int opcode = b0 & 0x0f;
                int b1 = in.read();
                if (b1 == -1) {
                    listener.onClose("eof");
                    break;
                }
                boolean masked = (b1 & 0x80) != 0;
                long len = b1 & 0x7f;
                if (len == 126) {
                    len = ((long) in.read() << 8) | in.read();
                } else if (len == 127) {
                    len = 0;
                    for (int i = 0; i < 8; i++) len = (len << 8) | in.read();
                }
                byte[] mask = null;
                if (masked) {
                    mask = new byte[4];
                    readFully(mask);
                }
                byte[] payload = new byte[(int) len];
                readFully(payload);
                if (masked) {
                    for (int i = 0; i < payload.length; i++) payload[i] ^= mask[i & 3];
                }
                if (opcode == 0x1) {
                    listener.onText(new String(payload, StandardCharsets.UTF_8));
                } else if (opcode == 0x2) {
                    listener.onBinary(payload);
                } else if (opcode == 0x8) {
                    listener.onClose("server close");
                    break;
                } else if (opcode == 0x9) {
                    sendFrame(0xA, payload);
                } else if (opcode == 0xA) {
                    // pong, ignore
                }
                // opcode 0 (continuation) not expected; ignore
            }
        } catch (Throwable t) {
            if (running) listener.onError(t);
        } finally {
            running = false;
            closeQuietly();
        }
    }

    private void readFully(byte[] buf) throws IOException {
        int off = 0;
        while (off < buf.length) {
            int n = in.read(buf, off, buf.length - off);
            if (n < 0) throw new IOException("unexpected EOF");
            off += n;
        }
    }

    private String readStatusLine() throws IOException {
        return readHeaderLine();
    }

    private String readHeaderLine() throws IOException {
        ByteArrayOutputStream baos = new ByteArrayOutputStream();
        int b;
        while ((b = in.read()) != -1) {
            if (b == '\n') break;
            baos.write(b);
        }
        if (baos.size() == 0) return "";
        byte[] arr = baos.toByteArray();
        int len = arr.length;
        if (len > 0 && arr[len - 1] == '\r') len--;
        return new String(arr, 0, len, StandardCharsets.US_ASCII);
    }

    private void closeQuietly() {
        try { if (in != null) in.close(); } catch (Throwable ignored) {}
        try { if (out != null) out.close(); } catch (Throwable ignored) {}
        try { if (socket != null) socket.close(); } catch (Throwable ignored) {}
    }
}
