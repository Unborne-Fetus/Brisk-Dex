package com.briskemerald.briskdex;

final class BriskReportPolicyCheck {
    private static void require(boolean b) { if (!b) throw new AssertionError(); }
    public static void main(String[] args) {
        long created=10_000L, now=created, next=0;
        require(!BriskReportPolicy.due(now,created,next,0,false,true,false)); // opted out
        require(!BriskReportPolicy.due(now,created,next,0,true,false,false)); // unpaired
        for (int attempts=0; attempts<5; attempts++) {
            require(BriskReportPolicy.due(now,created,next,attempts,true,true,false));
            next=BriskReportPolicy.nextAttempt(now,attempts);
            require(!BriskReportPolicy.accepts(503,"x","y","x","y")); // offline/server failure
            require(!BriskReportPolicy.due(now,created,next,attempts+1,true,true,false));
            now=next;
        }
        require(!BriskReportPolicy.due(now,created,next,5,true,true,false)); // restart is still capped
        require(BriskReportPolicy.accepts(201,"x","y","x","y"));
        require(BriskReportPolicy.accepts(200,"x","y","x","y")); // idempotent receipt
        require(!BriskReportPolicy.accepts(200,"x","y","other","y"));
        require(!BriskReportPolicy.accepts(201,"x","y","x","other"));
        require(!BriskReportPolicy.due(now,created,next,2,true,true,true)); // already accepted
        require(!BriskReportPolicy.due(created+BriskReportPolicy.MAX_AGE+1,created,0,0,true,true,false));
        require(!BriskReportPolicy.due(created-1,created,0,0,true,true,false)); // backward clock
        require(BriskReportPolicy.validMetadata("266",30,"save_update","save_failed",0));
        require(!BriskReportPolicy.validMetadata("/private/save",30,"save_update","save_failed",0));
        require(!BriskReportPolicy.validMetadata("266",30,"raw-file","save_failed",0));
        require(!BriskReportPolicy.validMetadata("266",30,"native_game","save_failed",0));
        String first = "00000000000000000000000000000001";
        String second = "00000000000000000000000000000002";
        String third = "00000000000000000000000000000003";
        BriskReportBacklog backlog=BriskReportBacklog.read(null,BriskReportBacklog.WAITING_LIMIT,now,BriskReportPolicy.MAX_AGE);
        require(backlog.offer(new BriskReportBacklog.Entry("save_restore", first, now)));
        require(backlog.offer(new BriskReportBacklog.Entry("save_backup", second, now)));
        require(!backlog.offer(new BriskReportBacklog.Entry("save_restore", second, now))); // same sanitized diagnostic
        require(backlog.offer(new BriskReportBacklog.Entry("save_update", third, now)));
        require(!backlog.offer(new BriskReportBacklog.Entry("save_switch", third, now))); // 3 waiting + 1 active
        backlog=BriskReportBacklog.read(backlog.encode(),BriskReportBacklog.WAITING_LIMIT,now+20,BriskReportPolicy.MAX_AGE);
        require(backlog.poll().id.equals(first));
        require(backlog.poll().id.equals(second));
        require(backlog.poll().id.equals(third)); // exact FIFO identities survive a relaunch
        require(backlog.poll()==null);
        require(BriskReportBacklog.read("malformed",3,now,600_000).isEmpty());
        BriskReportBacklog recent=BriskReportBacklog.read(null,BriskReportBacklog.RECENT_LIMIT,now,600_000);
        recent.remember(new BriskReportBacklog.Entry("save_restore",first,now));
        require(BriskReportBacklog.read(recent.encode(),4,now+5,600_000).contains("save_restore"));
        require(BriskReportBacklog.read(recent.encode(),4,now+600_001,600_000).isEmpty());
    }
}
