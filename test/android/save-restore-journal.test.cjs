'use strict';
const assert=require('node:assert/strict'),fs=require('node:fs'),os=require('node:os'),path=require('node:path');
const {execFileSync}=require('node:child_process'),test=require('node:test');
test('Interrupted Android save restores preserve exact existing saves before and after both renames',()=>{
  const tmp=fs.mkdtempSync(path.join(os.tmpdir(),'brisk-restore-test-'));
  const base='android/app/src/main/java/com/briskemerald/briskdex/';
  const template='android-native/java/';
  try{
    assert.equal(fs.readFileSync(base+'BriskSaveRestoreJournal.java','utf8'),
      fs.readFileSync(template+'BriskSaveRestoreJournal.java','utf8'));
    for(const folder of [base,template]){
      assert.match(fs.readFileSync(folder+'BriskAndroidSaveSlots.java','utf8'),
        /BriskSaveRestoreJournal.recover\(directory\(root\)\);[\s\S]*ensure\(directory\(root\)\)/);
      assert.match(fs.readFileSync(folder+'BriskAndroidSaveSlots.java','utf8'),
        /BriskSaveRestoreJournal.swap\(folder,staging,recovery\)/);
      assert.match(fs.readFileSync(folder+'BriskAndroidSaveStore.java','utf8'),
        /BriskSaveRestoreJournal.swap\(gameDir,staged,previous\)/);
    }
    execFileSync('java',['-m','jdk.compiler/com.sun.tools.javac.Main','-d',tmp,template+'BriskSaveRestoreJournal.java','test/android/BriskSaveRestoreJournalCheck.java']);
    execFileSync('java',['-cp',tmp,'com.briskemerald.briskdex.BriskSaveRestoreJournalCheck',tmp]);
  }finally{fs.rmSync(tmp,{recursive:true,force:true});}
});
