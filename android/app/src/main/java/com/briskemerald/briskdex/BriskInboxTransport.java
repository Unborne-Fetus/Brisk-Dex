package com.briskemerald.briskdex;

import java.io.ByteArrayOutputStream;
import java.io.InputStream;
import java.io.OutputStream;
import java.net.URL;
import java.nio.charset.StandardCharsets;
import java.security.MessageDigest;
import javax.net.ssl.HttpsURLConnection;
import org.json.JSONObject;

/** Minimal write-only transport. No cookies, redirects, logs, or read credentials. */
final class BriskInboxTransport {
    private static final String ENDPOINT =
        "https://crackshot-playtest-inbox.r4f86c2gzg.chatgpt.site/v1/crashes";
    private static final char[] HEX = "0123456789abcdef".toCharArray();

    static boolean validToken(String token) {
        return token != null && token.matches("[A-Za-z0-9_-]{32,256}");
    }

    private static String sha256(byte[] value) throws Exception {
        byte[] bytes = MessageDigest.getInstance("SHA-256").digest(value);
        char[] text = new char[bytes.length * 2];
        for (int i = 0; i < bytes.length; i++) {
            text[i * 2] = HEX[(bytes[i] >> 4) & 15];
            text[i * 2 + 1] = HEX[bytes[i] & 15];
        }
        return new String(text);
    }

    static boolean send(String token, String id, String report, java.util.concurrent.atomic.AtomicBoolean revoked)
            throws Exception {
        if (!validToken(token) || id == null || !id.matches("[0-9a-f]{32}") || revoked.get()) return false;
        JSONObject local = new JSONObject(report);
        if (!BriskReportPolicy.validMetadata(local.getString("app_version"), local.getInt("android_api"),
                local.getString("phase"), local.getString("exit_reason"), local.getInt("exit_status"))) return false;
        JSONObject envelope = new JSONObject().put("id", id).put("format", "playtest-crash-v1")
            .put("game", "brisk-dex").put("type", "crash")
            .put("version", local.getString("app_version")).put("platform", "Android")
            .put("reason", local.getString("exit_reason")).put("stage", local.getString("phase"))
            .put("android_api", local.getInt("android_api")).put("exit_status", local.getInt("exit_status"));
        byte[] bytes = envelope.toString().getBytes(StandardCharsets.UTF_8);
        if (bytes.length > 1024 || revoked.get()) return false;
        String digest = sha256(bytes);
        HttpsURLConnection c = (HttpsURLConnection) new URL(ENDPOINT).openConnection();
        c.setInstanceFollowRedirects(false);
        c.setUseCaches(false);
        c.setConnectTimeout(5000);
        c.setReadTimeout(5000);
        c.setRequestMethod("POST");
        c.setDoOutput(true);
        c.setFixedLengthStreamingMode(bytes.length);
        c.setRequestProperty("Authorization", "Bearer " + token);
        c.setRequestProperty("Content-Type", "application/json; charset=utf-8");
        c.setRequestProperty("X-Playtest-SHA256", digest);
        try {
            if (revoked.get()) return false;
            try (OutputStream out = c.getOutputStream()) {
                if (revoked.get()) return false;
                out.write(bytes);
            }
            int status = c.getResponseCode();
            if (status != 201 && status != 200) return false;
            try (InputStream in = c.getInputStream()) {
                ByteArrayOutputStream receipt = new ByteArrayOutputStream();
                byte[] buffer = new byte[256];
                for (int n; (n = in.read(buffer)) != -1; ) {
                    if (receipt.size() + n > 1024 || revoked.get()) return false;
                    receipt.write(buffer, 0, n);
                }
                JSONObject accepted = new JSONObject(new String(receipt.toByteArray(), StandardCharsets.UTF_8));
                return BriskReportPolicy.accepts(status, id, digest, accepted.optString("id"), accepted.optString("sha256"));
            }
        } finally {
            c.disconnect();
        }
    }

    private BriskInboxTransport() {}
}
