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
