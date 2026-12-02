'use strict';
const {test}=require('node:test'),assert=require('node:assert/strict');
const fs=require('node:fs/promises'),path=require('node:path'),os=require('node:os');
const {crc32,listSlots,selectSlot,backupSlots,restoreSlots,getManagedProfiles}=require('../../native-saves');
function image(n){const b=Buffer.alloc(131100);b.write('PENSAVE\0');b.writeUInt32LE(1,8);b.writeUInt32LE(64,12);b.writeUInt32LE(0x42524b31,16);b.writeUInt32LE(131072,20);b[28]=n;b.writeUInt32LE(crc32(b.subarray(28)),24);return b;}
async function setup(t){const root=await fs.mkdtemp(path.join(os.tmpdir(),'brisk-five-'));t.after(()=>fs.rm(root,{recursive:true,force:true}));const live=path.join(root,'native-brisk-emerald');await fs.mkdir(live);return {root,live};}
async function write(live,n){await fs.writeFile(path.join(live,'pokeemerald.sav'),image(n));await fs.writeFile(path.join(live,'pokeemerald.rtc'),String(n)+'\n');}
test('five desktop slots persist independent saves and clocks, including slot five',async t=>{
 const {root,live}=await setup(t);await write(live,1);
 assert.equal((await listSlots(root)).saves.length,5);
 for(let i=1;i<5;i++){await selectSlot(root,i);await assert.rejects(fs.readFile(path.join(live,'pokeemerald.sav')), {code:'ENOENT'});await write(live,i+1);}
 for(let i=0;i<5;i++){await selectSlot(root,i);assert.equal((await fs.readFile(path.join(live,'pokeemerald.sav')))[28],i+1);assert.equal(await fs.readFile(path.join(live,'pokeemerald.rtc'),'utf8'),String(i+1)+'\n');}
 assert.equal((await getManagedProfiles(root)).activeSlot,4);
 await assert.rejects(selectSlot(root,5),/1 through 5/);
});
test('journal completes a pending switch without overwriting the target',async t=>{
 const {root,live}=await setup(t);await write(live,9);await listSlots(root);await selectSlot(root,4);await write(live,55);await selectSlot(root,0);
 await fs.writeFile(path.join(root,'brisk-game-slots','state.json'),JSON.stringify({version:1,active:0,pending:4}));
 const profiles=await getManagedProfiles(root);assert.equal(profiles.activeSlot,4);assert.equal(profiles.profiles[0].virtualSave[0],9);assert.equal(profiles.profiles[4].virtualSave[0],55);
});
test('five-slot backup round trip and old two-slot import preserve prior files',async t=>{
 const {root,live}=await setup(t);await write(live,1);await listSlots(root);await selectSlot(root,4);await write(live,5);const backup=await backupSlots(root);
 assert.equal(JSON.parse(backup).profiles.length,5);await write(live,7);const restored=await restoreSlots(root,backup);assert.ok(restored.previous);assert.equal((await fs.readFile(path.join(live,'pokeemerald.sav')))[28],5);
 const old=JSON.parse(backup);old.version=2;old.activeSlot=0;old.profiles=old.profiles.slice(0,2);await restoreSlots(root,JSON.stringify(old));const list=await listSlots(root);assert.equal(list.activeSlot,0);assert.equal(list.saves[4],null);assert.equal(list.saves[0][28],1);
 const malformed=JSON.parse(backup);malformed.profiles[4].save='broken';await assert.rejects(restoreSlots(root,JSON.stringify(malformed)));assert.equal((await listSlots(root)).saves[0][28],1);
});

async function interruptRestore(root,backup,dir,phase){
 const {spawnSync}=require('node:child_process');
 const file=path.join(root,'test-restore.json');await fs.writeFile(file,backup);
 const modulePath=require.resolve('../../native-saves');
 const child=spawnSync(process.execPath,['-e',`
  const fs=require('node:fs/promises'),path=require('node:path');
  const [modulePath,root,file,kind,phase]=process.argv.slice(1);
  const target=path.join(root,kind),rename=fs.rename;
  fs.rename=async (src,dst)=>{
   await rename(src,dst);
   if((phase==='old-moved'&&src===target&&dst.startsWith(target+'.before-restore-'))||
      (phase==='new-installed'&&dst===target&&src.startsWith(target+'.restore-')))process.exit(91);
  };
  fs.readFile(file,'utf8').then(text=>require(modulePath).restoreSlots(root,text))
    .then(()=>process.exit(0)).catch(error=>{console.error(error);process.exit(1)});
 `,modulePath,root,file,dir,phase],{encoding:'utf8'});
 assert.equal(child.status,91,'expected to terminate at the actual directory rename: '+child.stderr);
}

test('interrupted five-slot restore after moving the old directory preserves all original slots and clocks',async t=>{
 const {root,live}=await setup(t);await write(live,1);await listSlots(root);
 await selectSlot(root,4);await write(live,55);await selectSlot(root,0);
 const backup=await backupSlots(root);await write(live,9);
 await interruptRestore(root,backup,'brisk-game-slots','old-moved');
 const recovered=await listSlots(root);
 assert.equal(recovered.activeSlot,0);
 assert.equal(recovered.saves[0][28],9);
 assert.equal(recovered.saves[4]?.[28],55);
 await selectSlot(root,4);
 assert.equal(await fs.readFile(path.join(live,'pokeemerald.rtc'),'utf8'),'55\n');
});

test('interrupted five-slot restore after installing the replacement completes the new active slot and retains prior saves',async t=>{
 const {root,live}=await setup(t);await write(live,1);await listSlots(root);
 await selectSlot(root,4);await write(live,55);const backup=await backupSlots(root);
 await selectSlot(root,0);await write(live,9);
 await interruptRestore(root,backup,'brisk-game-slots','new-installed');
 const recovered=await listSlots(root);
 assert.equal(recovered.activeSlot,4);
 assert.equal(recovered.saves[0][28],1);
 assert.equal((await fs.readFile(path.join(live,'pokeemerald.sav')))[28],55);
 assert.equal(await fs.readFile(path.join(live,'pokeemerald.rtc'),'utf8'),'55\n');
 const previous=(await fs.readdir(root)).find(x=>x.startsWith('brisk-game-slots.before-restore-'));
 assert.ok(previous);
 assert.equal((await fs.readFile(path.join(root,previous,'slot-1.sav')))[28],9);
 await assert.rejects(fs.access(path.join(root,'brisk-game-slots.restore-journal.json')),{code:'ENOENT'});
});

test('interrupted legacy Brisk restore retains the original active save, clock and settings',async t=>{
 const {root,live}=await setup(t);await write(live,23);await listSlots(root);
 const {createBackup}=require('../../native-saves');
 const backup=await createBackup(root,'brisk');await write(live,7);
 await fs.writeFile(path.join(live,'settings.ini'),'volume=20\n');
 await interruptRestore(root,backup,'native-brisk-emerald','old-moved');
 const recovered=await listSlots(root);
 assert.equal(recovered.saves[0][28],7);
 assert.equal((await fs.readFile(path.join(live,'pokeemerald.sav')))[28],7);
 assert.equal(await fs.readFile(path.join(live,'pokeemerald.rtc'),'utf8'),'7\n');
 assert.equal(await fs.readFile(path.join(live,'settings.ini'),'utf8'),'volume=20\n');
});
