package com.briskemerald.briskdex;

import java.io.File;
import java.io.IOException;
import java.nio.file.Files;

final class BriskSaveRestoreJournalCheck {
    private static final String STAGE="11111111-1111-1111-1111-111111111111";
    private static final String OLD="22222222-2222-2222-2222-222222222222";
    private static void check(boolean value,String why) {
        if(!value)throw new AssertionError(why);
    }
    public static void main(String[] args) throws Exception {
        for (String targetName : new String[]{"native-brisk-emerald","brisk-game-slots"}) {
            for(int interruption=0;interruption<4;interruption++) {
                File root=new File(args[0],targetName+"-"+interruption);
                Files.createDirectories(root.toPath());
                File target=new File(root,targetName);
                File staged=new File(root,targetName+".restore-"+STAGE);
                File previous=new File(root,targetName+".before-restore-"+OLD);
                File marker=new File(root,targetName+".restore-journal");
                check(staged.mkdir(),"staged creation");
                Files.writeString(staged.toPath().resolve("save"),"new save");
                if(interruption!=3){
                    check(target.mkdir(),"original creation");
                    Files.writeString(target.toPath().resolve("save"),"original save");
                }
                BriskSaveRestoreJournal.begin(target,staged,previous);
                if(interruption==1||interruption==2)check(target.renameTo(previous),"first rename");
                if(interruption==2)check(staged.renameTo(target),"second rename");
                BriskSaveRestoreJournal.recover(target);
                check(!marker.exists(),"marker should be gone");
                String expected=interruption>=2?"new save":"original save";
                check(Files.readString(target.toPath().resolve("save")).equals(expected),"wrong active save");
                if(interruption==2)
                    check(Files.readString(previous.toPath().resolve("save")).equals("original save"),"original backup overwritten");
                BriskSaveRestoreJournal.recover(target);
                Files.writeString(marker.toPath(),"malformed");
                try {
                    BriskSaveRestoreJournal.recover(target);
                    throw new AssertionError("malformed restore intent accepted");
                } catch(IOException expectedError) {
                    check(marker.exists(),"invalid intent was erased");
                    check(Files.readString(target.toPath().resolve("save")).equals(expected),"invalid intent wrote save");
                }
            }
        }
    }
}
