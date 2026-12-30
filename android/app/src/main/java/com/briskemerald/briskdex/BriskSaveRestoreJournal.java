package com.briskemerald.briskdex;

import java.io.File;
import java.io.FileInputStream;
import java.io.FileOutputStream;
import java.io.IOException;
import java.nio.charset.StandardCharsets;
import java.util.UUID;

/** A sibling intent file survives both renames of a native save directory. */
final class BriskSaveRestoreJournal {
    private static final String ID="[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}";
    private BriskSaveRestoreJournal() {}
    private static File journal(File target) {
        return new File(target.getParentFile(),target.getName()+".restore-journal");
    }
    private static File child(File target,String marker,String id) {
        return new File(target.getParentFile(),target.getName()+marker+id);
    }
    static boolean pending(File target) { return journal(target).exists(); }
    static void begin(File target,File staged,File previous) throws IOException {
        File marker=journal(target), temp=child(target,".restore-journal-",UUID.randomUUID().toString());
        String prefix=target.getName();
        String stage=part(staged,prefix+".restore-"), old=part(previous,prefix+".before-restore-");
        if(marker.exists())throw new IOException("A save restore is already pending");
        try {
            try(FileOutputStream stream=new FileOutputStream(temp)) {
                stream.write((stage+"\n"+old+"\n").getBytes(StandardCharsets.US_ASCII));
                stream.getFD().sync();
            }
            if(!temp.renameTo(marker))throw new IOException("Unable to record native save restore intent");
        } finally { if(temp.exists())temp.delete(); }
    }
    private static String part(File file,String prefix) throws IOException {
        String name=file.getName();
        if(!name.startsWith(prefix)||!name.substring(prefix.length()).matches(ID))
            throw new IOException("Unexpected restore path; native saves were not changed");
        return name.substring(prefix.length());
    }
    static void recover(File target) throws IOException {
        File marker=journal(target);
        if(!marker.exists())return;
        byte[] raw=new byte[75];
        try(FileInputStream stream=new FileInputStream(marker)) {
            int total=0;
            while(total<raw.length){
                int count=stream.read(raw,total,raw.length-total);
                if(count<0)break;
                total+=count;
            }
            if(total!=74)throw new IOException("Invalid native save restore intent");
        }
        String[] state=new String(raw,0,74,StandardCharsets.US_ASCII).split("\n",-1);
        if(state.length!=3||!state[0].matches(ID)||!state[1].matches(ID)||!state[2].isEmpty())
            throw new IOException("Invalid native save restore intent");
        File staged=child(target,".restore-",state[0]), previous=child(target,".before-restore-",state[1]);
        if(!target.isDirectory()) {
            if(target.exists())throw new IOException("Unexpected native save path");
            File source=previous.isDirectory()?previous:staged.isDirectory()?staged:null;
            if(source==null||!source.renameTo(target))
                throw new IOException("Interrupted native restore could not recover its save directory");
        }
        // Keep original/recovery folders and any orphan stage; never delete player bytes here.
        if(!marker.delete())throw new IOException("Unable to clear native save restore intent");
    }
    static void swap(File target,File staged,File previous) throws IOException {
        begin(target,staged,previous);
        try {
            if(target.exists()&&(!target.isDirectory()||!target.renameTo(previous)))
                throw new IOException("Cannot preserve previous native saves");
            if(!staged.renameTo(target))throw new IOException("Cannot activate restored native saves");
        } catch(IOException problem){
            try { recover(target); } catch(IOException recovery){problem.addSuppressed(recovery);}
            throw problem;
        }
        recover(target);
    }
}
