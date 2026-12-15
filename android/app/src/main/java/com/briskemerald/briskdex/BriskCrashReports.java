package com.briskemerald.briskdex;

import android.app.Activity;
import android.app.ActivityManager;
import android.app.AlertDialog;
import android.app.ApplicationExitInfo;
import android.content.Context;
import android.content.Intent;
import android.content.SharedPreferences;
import android.os.Build;
import android.os.Process;
import android.text.InputType;
import android.widget.EditText;
import android.widget.Toast;
import java.util.UUID;
import java.util.concurrent.atomic.AtomicBoolean;
import org.json.JSONObject;

/** Own-process exit metadata only. No logs, traces, save access, or network client. */
final class BriskCrashReports {
    private static final long MAX_AGE = 3L * 24 * 60 * 60 * 1000;
    private static final String OPT = "enabled", START = "start", PID = "pid", PENDING = "pending";

    private static final String TOKEN = "inbox_upload_token", ID = "pending_id", SENT = "sent";
    private static AtomicBoolean cancel = new AtomicBoolean();
    private static boolean sending;
    private BriskCrashReports() {}

    static synchronized void sendPending(Context context) {
        if (Build.VERSION.SDK_INT < 30 || sending) return;
        Context app = context.getApplicationContext();
        SharedPreferences p = prefs(app);
        String token = p.getString(TOKEN, null), report = p.getString(PENDING, null);
        if (!p.getBoolean(OPT, false) || !BriskInboxTransport.validToken(token) || report == null
                || p.getBoolean(SENT, false) || report.length() > 1024) return;
        String savedId = p.getString(ID, null);
        final String id = savedId != null ? savedId : UUID.randomUUID().toString().replace("-", "");
        if (savedId == null && !p.edit().putString(ID, id).commit()) return;
        AtomicBoolean scope = cancel;
        sending = true;
        new Thread(() -> {
            boolean delivered = false;
            try { delivered = BriskInboxTransport.send(token, id, report, scope); }
            catch (Exception ignored) { /* Keep the short local report for the next app open. */ }
            finally {
                synchronized (BriskCrashReports.class) {
                    if (delivered && !scope.get() && token.equals(p.getString(TOKEN, null))
                            && id.equals(p.getString(ID, null))) p.edit().putBoolean(SENT, true).apply();
                    sending = false;
                }
            }
        }, "Brisk opted-in report delivery").start();
    }

    private static synchronized void revoke() {
        cancel.set(true);
        cancel = new AtomicBoolean();
    }

    static void onAppOpen(Context context) {
        collect(context);
        sendPending(context);
    }

    private static SharedPreferences prefs(Context context) {
        return context.getSharedPreferences("brisk_crash_reporting_v1", Context.MODE_PRIVATE);
    }

    static void gameStarted(Context context) {
        if (Build.VERSION.SDK_INT < 30) return;
        SharedPreferences p = prefs(context);
        if (p.getBoolean(OPT, false)) p.edit().putLong(START, System.currentTimeMillis())
                .putInt(PID, Process.myPid()).commit(); // Persist before entering the native game.
    }

    static void gameStopped(Context context) {
        if (Build.VERSION.SDK_INT < 30) return;
        SharedPreferences p = prefs(context);
        if (p.getInt(PID, -1) == Process.myPid()) p.edit().remove(START).remove(PID).apply();
    }

    static boolean matches(long now, long started, int recordedPid, long exited, int exitPid) {
        return started > 0 && recordedPid > 0 && exitPid == recordedPid
                && exited >= started && exited <= now && now - exited <= MAX_AGE;
    }

    static void collect(Context context) {
        if (Build.VERSION.SDK_INT < 30) return;
        SharedPreferences p = prefs(context);
        if (!p.getBoolean(OPT, false)) return;
        int pid = p.getInt(PID, -1);
        long started = p.getLong(START, 0), now = System.currentTimeMillis();
        if (pid <= 0 || pid == Process.myPid() || started <= 0) return;
        if (now - started > MAX_AGE) { p.edit().remove(START).remove(PID).remove(PENDING).remove(ID).remove(SENT).apply(); return; }
        try {
            ActivityManager am = (ActivityManager) context.getSystemService(Context.ACTIVITY_SERVICE);
            if (am == null) return;
            for (ApplicationExitInfo item : am.getHistoricalProcessExitReasons(context.getPackageName(), pid, 5)) {
                if (!matches(now, started, pid, item.getTimestamp(), item.getPid())) continue;
                String reason;
                switch (item.getReason()) {
                    case ApplicationExitInfo.REASON_CRASH_NATIVE: reason = "native_crash"; break;
                    case ApplicationExitInfo.REASON_CRASH: reason = "java_crash"; break;
                    case ApplicationExitInfo.REASON_ANR: reason = "not_responding"; break;
                    default: continue;
                }
                String version = context.getPackageManager().getPackageInfo(context.getPackageName(), 0).versionName;
                String report = new JSONObject().put("schema", 1).put("app_version", version)
                    .put("android_api", Build.VERSION.SDK_INT).put("phase", "native_game")
                    .put("exit_reason", reason).put("exit_status", item.getStatus()).toString(2);
                p.edit().putString(PENDING, report).remove(ID).remove(SENT).remove(START).remove(PID).apply();
                return;
            }
        } catch (Exception ignored) {
            // Keep recovery and gameplay functional even when exit records are unavailable.
        }
    }

    private static void pairInbox(Activity activity, SharedPreferences prefs) {
        EditText field = new EditText(activity);
        field.setSingleLine(true);
        field.setInputType(InputType.TYPE_CLASS_TEXT | InputType.TYPE_TEXT_VARIATION_PASSWORD);
        field.setHint("Brisk upload-only token");
        AlertDialog pair = new AlertDialog.Builder(activity).setTitle("Send to Game Reports Inbox")
            .setMessage("With crash reporting on, Brisk sends its short crash summary on the next app open. This also sends any unsent summary waiting here. No saves, raw logs, device IDs, or player names. Paste the separate Brisk upload-only token from the private inbox pairing page.")
            .setView(field).setNegativeButton("Cancel", null).setPositiveButton("Pair and enable", null)
            .setNeutralButton("Disconnect", (d, which) -> {
                revoke();
                prefs.edit().remove(TOKEN).apply();
            }).create();
        pair.setOnShowListener(d -> pair.getButton(AlertDialog.BUTTON_POSITIVE).setOnClickListener(v -> {
            String token = field.getText().toString().trim();
            field.setText("");
            if (!BriskInboxTransport.validToken(token)) {
                field.setError("Use the upload-only token from the inbox pairing page.");
                return;
            }
            revoke();
            prefs.edit().putString(TOKEN, token).apply();
            pair.dismiss();
            sendPending(activity);
            Toast.makeText(activity, "Inbox pairing saved. Delivery is confirmed after an accepted report.",
                Toast.LENGTH_LONG).show();
        }));
        pair.show();
    }

    static void show(Activity activity) {
        if (activity.isFinishing()) return;
        if (Build.VERSION.SDK_INT < 30) {
            new AlertDialog.Builder(activity).setTitle("Crash reporting")
                .setMessage("Crash reporting needs Android 11 or newer.").setPositiveButton("OK", null).show();
            return;
        }
        collect(activity);
        SharedPreferences p = prefs(activity);
        boolean enabled = p.getBoolean(OPT, false);
        String report = enabled ? p.getString(PENDING, null) : null;
        AlertDialog.Builder dialog = new AlertDialog.Builder(activity).setTitle("Crash reporting")
            .setMessage(!enabled
                ? "Off. Turn on to keep one short report on this device if the game crashes. Reports include the app version, Android version, and crash reason. No saves, player names, screenshots, or raw logs. Nothing sends unless you share it or pair the private inbox."
                : report == null ? "On. After a crash, reopen Brisk Dex and return here. You can preview and share a report as text. Nothing sends unless you share it or pair the private inbox." : report)
            .setNegativeButton("Close", null);
        boolean paired = BriskInboxTransport.validToken(p.getString(TOKEN, null));
        if (enabled) {
            String delivery = !paired ? "Automatic delivery is off." : p.getBoolean(SENT, false)
                ? "The private Game Reports Inbox accepted this report."
                : "Private inbox paired. Unsent reports retry on app open.";
            dialog.setMessage((report != null ? report + "\n\n" : "Crash capture is on.\n\n") + delivery);
        }
        if (!enabled) dialog.setPositiveButton("Turn on", (d, which) -> p.edit().putBoolean(OPT, true).apply());
        else {
            dialog.setNeutralButton("Options", (d, which) -> new AlertDialog.Builder(activity)
                .setTitle("Crash reporting options")
                .setItems(new CharSequence[]{"Pair or disconnect private inbox", "Turn off and clear local report"},
                    (menu, chosen) -> {
                        if (chosen == 0) pairInbox(activity, p);
                        else { revoke(); p.edit().clear().apply(); }
                    }).show());
            if (report != null) dialog.setPositiveButton("Share report", (d, which) -> {
                Intent intent = new Intent(Intent.ACTION_SEND).setType("text/plain")
                    .putExtra(Intent.EXTRA_TEXT, "Brisk Dex crash report\n" + report);
                try { activity.startActivity(Intent.createChooser(intent, "Share Brisk Dex crash report")); }
                catch (android.content.ActivityNotFoundException ignored) { show(activity); }
            });
        }
        dialog.show();
    }
}
