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
import org.json.JSONObject;

/** Own-process exit metadata only. No logs, traces, save access, or network client. */
final class BriskCrashReports {
    private static final long MAX_AGE = 3L * 24 * 60 * 60 * 1000;
    private static final String OPT = "enabled", START = "start", PID = "pid", PENDING = "pending";

    private BriskCrashReports() {}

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
        if (now - started > MAX_AGE) { p.edit().remove(START).remove(PID).remove(PENDING).apply(); return; }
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
                p.edit().putString(PENDING, report).remove(START).remove(PID).apply();
                return;
            }
        } catch (Exception ignored) {
            // Keep recovery and gameplay functional even when exit records are unavailable.
        }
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
                ? "Off. Turn on to keep one short report on this device if the game crashes. Reports include the app version, Android version, and crash reason. No saves, player names, screenshots, or raw logs. Nothing sends automatically."
                : report == null ? "On. After a crash, reopen Brisk Dex and return here. You can preview and share a report as text. Nothing sends automatically." : report)
            .setNegativeButton("Close", null);
        if (!enabled) dialog.setPositiveButton("Turn on", (d, which) -> p.edit().putBoolean(OPT, true).apply());
        else {
            dialog.setNeutralButton("Turn off", (d, which) -> p.edit().clear().apply());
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
