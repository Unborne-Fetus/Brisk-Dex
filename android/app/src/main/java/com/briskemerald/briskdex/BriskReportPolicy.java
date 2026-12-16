package com.briskemerald.briskdex;

/** Pure policy; no Android, preferences, I/O, save access, or installation identity. */
final class BriskReportPolicy {
    static final long MAX_AGE = 3L * 24 * 60 * 60 * 1000;
    private static final long[] RETRY = {30_000L, 120_000L, 600_000L, 3_600_000L, 28_800_000L};
    static boolean expired(long now, long created) {
        return created <= 0 || now < created || now - created > MAX_AGE;
    }
    static boolean due(long now, long created, long next, int attempts, boolean consent,
                       boolean paired, boolean sent) {
        return consent && paired && !sent && !expired(now, created) &&
            attempts >= 0 && attempts < RETRY.length && next <= now;
    }
    static boolean exhausted(int attempts) { return attempts >= RETRY.length; }
    static long nextAttempt(long now, int attempt) {
        return now + RETRY[attempt];
    }
    static boolean accepts(int status, String id, String digest, String receiptId, String receiptHash) {
        return (status == 200 || status == 201) && id.equals(receiptId) && digest.equals(receiptHash);
    }
    static boolean validMetadata(String version, int api, String phase, String reason, int status) {
        if (version == null || !version.matches("[A-Za-z0-9][A-Za-z0-9._+-]{0,63}")
                || api < 30 || api > 1000 || phase == null || reason == null) return false;
        if ("native_game".equals(phase))
            return "native_crash".equals(reason) || "java_crash".equals(reason) || "not_responding".equals(reason);
        return status == 0 && "save_failed".equals(reason) && (phase.equals("save_preflight")
            || phase.equals("save_update") || phase.equals("save_switch") || phase.equals("save_migration")
            || phase.equals("save_backup") || phase.equals("save_restore"));
    }
    private BriskReportPolicy() {}
}
