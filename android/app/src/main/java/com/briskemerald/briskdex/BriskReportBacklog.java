package com.briskemerald.briskdex;

import java.nio.charset.StandardCharsets;
import java.util.ArrayList;
import java.util.Base64;
import java.util.Iterator;

/** Small private queue of already-sanitized summaries; never touches game storage. */
final class BriskReportBacklog {
    static final int WAITING_LIMIT = 3; // plus one active item
    static final int RECENT_LIMIT = 4;
    static final long DUPLICATE_WINDOW_MS = 600_000;

    static final class Entry {
        final String report, id;
        final long time;
        Entry(String report, String id, long time) {
            this.report = report;
            this.id = id;
            this.time = time;
        }
    }

    private final int limit;
    private final ArrayList<Entry> entries = new ArrayList<>();
    private BriskReportBacklog(int limit) { this.limit = limit; }

    static BriskReportBacklog read(String value, int limit, long now, long maxAge) {
        BriskReportBacklog queue = new BriskReportBacklog(limit);
        if (value == null || value.isEmpty() || value.length() > 6000) return queue;
        try {
            for (String line : value.split("\\n")) {
                String[] fields = line.split(",", 3);
                if (fields.length != 3 || !fields[1].matches("[0-9a-f]{32}"))
                    throw new IllegalArgumentException();
                long time = Long.parseLong(fields[0]);
                String report = new String(Base64.getDecoder().decode(fields[2]), StandardCharsets.UTF_8);
                if (report.isEmpty() || report.length() > 1024) throw new IllegalArgumentException();
                if (time > 0 && time <= now && now - time <= maxAge)
                    queue.offer(new Entry(report, fields[1], time));
            }
        } catch (IllegalArgumentException invalid) {
            return new BriskReportBacklog(limit); // refuse malformed storage
        }
        return queue;
    }

    boolean contains(String value) {
        for (Entry entry : entries) if (entry.report.equals(value)) return true;
        return false;
    }

    boolean offer(Entry entry) {
        if (entries.size() >= limit || contains(entry.report)) return false;
        entries.add(entry);
        return true;
    }

    void remember(Entry entry) {
        for (Iterator<Entry> iterator = entries.iterator(); iterator.hasNext(); )
            if (iterator.next().report.equals(entry.report)) iterator.remove();
        if (entries.size() == limit) entries.remove(0);
        entries.add(entry);
    }

    boolean isEmpty() { return entries.isEmpty(); }
    Entry poll() { return entries.isEmpty() ? null : entries.remove(0); }
    String encode() {
        StringBuilder out = new StringBuilder();
        for (Entry entry : entries) out.append(entry.time).append(',').append(entry.id).append(',')
                .append(Base64.getEncoder().encodeToString(entry.report.getBytes(StandardCharsets.UTF_8)))
                .append('\n');
        return out.toString();
    }
}
