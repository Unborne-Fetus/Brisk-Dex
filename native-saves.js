'use strict';
const fs=require('node:fs/promises'),path=require('node:path');
const {randomUUID}=require('node:crypto');
const SAVE_BYTES=131072+28,MAX_BACKUP_BYTES=1000000;
function crc32(bytes){
  let crc=0xffffffff;
  for(const byte of bytes){crc^=byte;for(let bit=0;bit<8;bit++)crc=(crc>>>1)^((crc&1)?0xedb88320:0);}
  return (crc^0xffffffff)>>>0;
}
function validateSave(save,profile){
  if(save.length!==SAVE_BYTES||save.subarray(0,8).toString('ascii')!=='PENSAVE\0')
    throw new Error('This is not a native Pokemon Brisk Emerald save. GBA saves require conversion.');
  if(save.readUInt32LE(8)!==1||save.readUInt32LE(12)!==64||save.readUInt32LE(16)!==(profile==='brisk'?0x42524b31:1)||save.readUInt32LE(20)!==131072)
    throw new Error('This save uses an incompatible game layout or platform.');
  if(save.readUInt32LE(24)!==crc32(save.subarray(28)))throw new Error('Save checksum failed; the backup is damaged.');
}
function validateClock(rtc){
  if(rtc!==null&&(typeof rtc!=='string'||! /^-?\d{1,16}\n$/.test(rtc)||Math.abs(Number(rtc))>2**50))
    throw new Error('The backup clock data is invalid.');
}
function saveDirectory(userData,profile){
  if(!['brisk','expansion'].includes(profile))throw new Error('Unknown game profile.');
  return path.join(userData,profile==='brisk'?'native-brisk-emerald':'native-expansion');
}
async function createBackup(userData,profile){
  const dir=saveDirectory(userData,profile);
  if(profile==='brisk')await recoverRestore(dir);
  const save=await fs.readFile(path.join(dir,'pokeemerald.sav'));
  validateSave(save,profile);
  let rtc=null;
  try{rtc=await fs.readFile(path.join(dir,'pokeemerald.rtc'),'utf8');}catch(error){if(error.code!=='ENOENT')throw error;}
  validateClock(rtc);
  return JSON.stringify({format:'brisk-native-backup',version:1,profile,createdAt:new Date().toISOString(),save:save.toString('base64'),rtc},null,2)+'\n';
}
function parseBackup(text,profile){
  // Legacy single-container backups retain their original bounded format.
  if(Buffer.byteLength(text)>200000)throw new Error('The backup is too large.');
  const backup=JSON.parse(text);
  if(!backup||backup.format!=='brisk-native-backup'||backup.version!==1||backup.profile!==profile||typeof backup.save!=='string')
    throw new Error('Choose a native backup for the currently installed game.');
  const save=Buffer.from(backup.save,'base64');
  if(save.toString('base64')!==backup.save)throw new Error('The backup save encoding is invalid.');
  validateSave(save,profile);validateClock(backup.rtc);
  return {save,rtc:backup.rtc};
}
async function restoreBackup(userData,profile,text){
  const backup=parseBackup(text,profile); // Validate everything before touching player files.
  const dir=saveDirectory(userData,profile);
  if(profile==='brisk')await recoverRestore(dir);
  const staging=dir+'.restore-'+randomUUID(),previous=dir+'.before-restore-'+randomUUID();
  let moved=false;
  await fs.mkdir(userData,{recursive:true});
  try{
    await fs.mkdir(staging);
    await fs.writeFile(path.join(staging,'pokeemerald.sav'),backup.save,{flag:'wx'});
    if(backup.rtc!==null)await fs.writeFile(path.join(staging,'pokeemerald.rtc'),backup.rtc,{flag:'wx'});
    try{await fs.copyFile(path.join(dir,'settings.ini'),path.join(staging,'settings.ini'));}catch(error){if(error.code!=='ENOENT')throw error;}
    if(profile==='brisk')return {previous:await installRestore(dir,staging,previous)};
    try{await fs.rename(dir,previous);moved=true;}catch(error){if(error.code!=='ENOENT')throw error;}
    try{await fs.rename(staging,dir);}catch(error){if(moved)await fs.rename(previous,dir);throw error;}
    return {previous:moved?previous:null};
  }finally{await discardUnjournaledStage(dir,staging);}
}
// Five app-managed slots. Pending state journals a complete slot switch.
const SLOT_COUNT=5;
const slotsDir=root=>path.join(root,'brisk-game-slots');
const stateFile=root=>path.join(slotsDir(root),'state.json');
const slotFile=(root,i,ext)=>path.join(slotsDir(root),'slot-'+(i+1)+'.'+ext);
const liveFile=(root,ext)=>path.join(saveDirectory(root,'brisk'),'pokeemerald.'+ext);
const validSlot=i=>Number.isInteger(i)&&i>=0&&i<SLOT_COUNT;
async function optional(file){try{return await fs.readFile(file);}catch(e){if(e.code==='ENOENT')return null;throw e;}}
async function atomic(file,data){
  await fs.mkdir(path.dirname(file),{recursive:true});
  const temp=file+'.tmp-'+randomUUID();
  try{const h=await fs.open(temp,'wx');try{await h.writeFile(data);await h.sync();}finally{await h.close();}
    await fs.rename(temp,file);
  }finally{await fs.rm(temp,{force:true});}
}
// The journal is a sibling: it survives either directory rename. If the
// previous directory was moved but the new one was not installed, roll back;
// if installation completed, retain its pending slot and the old backup.
const restoreJournal=dir=>dir+'.restore-journal.json';
const restoreId=/^[a-f0-9]{8}(?:-[a-f0-9]{4}){3}-[a-f0-9]{12}$/;
async function isDirectory(dir){
  try{if(!(await fs.lstat(dir)).isDirectory())throw Error('Unexpected save path; saves left unchanged');return true;}
  catch(error){if(error.code==='ENOENT')return false;throw error;}
}
async function recoverRestore(dir){
  const journal=restoreJournal(dir),raw=await optional(journal);
  if(!raw)return;
  const data=JSON.parse(raw.toString('utf8'));
  if(data?.version!==1||typeof data.staging!=='string'||!restoreId.test(data.staging)
      ||typeof data.previous!=='string'||!restoreId.test(data.previous))
    throw Error('Invalid restore journal; saves left unchanged');
  const staging=dir+'.restore-'+data.staging,previous=dir+'.before-restore-'+data.previous;
  if(!await isDirectory(dir)){
    if(await isDirectory(previous))await fs.rename(previous,dir);
    else if(await isDirectory(staging))await fs.rename(staging,dir);
    else throw Error('Interrupted restore is missing both save directories; saves left unchanged');
  }
  await fs.rm(staging,{recursive:true,force:true});
  await fs.rm(journal,{force:true});
}
async function installRestore(dir,staging,previous){
  const journal=restoreJournal(dir);
  await atomic(journal,JSON.stringify({version:1,staging:staging.slice((dir+'.restore-').length),
    previous:previous.slice((dir+'.before-restore-').length)}));
  let moved=false;
  try{
    try{await fs.rename(dir,previous);moved=true;}catch(error){if(error.code!=='ENOENT')throw error;}
    await fs.rename(staging,dir);
  }catch(error){
    await recoverRestore(dir);
    throw error;
  }
  await fs.rm(journal,{force:true});
  return moved?previous:null;
}
async function discardUnjournaledStage(dir,staging){
  if(!await optional(restoreJournal(dir)))await fs.rm(staging,{recursive:true,force:true});
}
async function setFile(file,data){if(data===null)await fs.rm(file,{force:true});else await atomic(file,data);}
async function validSaveFile(file){const data=await optional(file);if(data)validateSave(data,'brisk');return data;}
async function validClockFile(file){const data=await optional(file);if(data)validateClock(data.toString('ascii'));return data;}
function compact(save){if(!save)return false;for(let i=0;i<32;i++)if(save.readUInt32LE(28+i*4096+0xff8)===0x32534b42)return true;return false;}
async function writeState(root,active,pending=-1){await atomic(stateFile(root),JSON.stringify({version:1,active,...(pending>=0?{pending}:{})}));}
async function applySlot(root,index){
  const save=await validSaveFile(slotFile(root,index,'sav')),clock=await validClockFile(slotFile(root,index,'rtc'));
  await setFile(liveFile(root,'sav'),save);await setFile(liveFile(root,'rtc'),clock);
}
async function initSlots(root){
  await recoverRestore(saveDirectory(root,'brisk'));
  await recoverRestore(slotsDir(root));
  await fs.mkdir(slotsDir(root),{recursive:true});
  const raw=await optional(stateFile(root));
  if(raw){
    const s=JSON.parse(raw.toString());
    if(s.version!==1||!validSlot(s.active)||(s.pending!==undefined&&!validSlot(s.pending)))throw Error('Invalid native slot metadata; saves left unchanged');
    if(s.pending!==undefined){await applySlot(root,s.pending);await writeState(root,s.pending);return {active:s.pending};}
    return s;
  }
  const saved=path.join(slotsDir(root),'pre-migration-compact.sav');
  const original=await validSaveFile(saved)||await validSaveFile(liveFile(root,'sav'));
  const clock=await validClockFile(liveFile(root,'rtc'));
  if(compact(original)){
    const reader=require('./native-profile-reader');
    const {slots}=reader.parseCompactFlash(original.subarray(28));
    const active=slots.findIndex(Boolean);
    if(active<0)throw Error('No valid compact profile; original left unchanged');
    if(!await optional(saved))await atomic(saved,original);
    for(let i=0;i<2;i++){
      if(!slots[i])continue;
      const image=Buffer.from(original);
      reader.makeVirtualSave(slots[i].raw).copy(image,28);
      image.writeUInt32LE(crc32(image.subarray(28)),24);
      validateSave(image,'brisk');
      await atomic(slotFile(root,i,'sav'),image);
      if(clock)await atomic(slotFile(root,i,'rtc'),clock);
    }
    await writeState(root,active,active);
    await applySlot(root,active);await writeState(root,active);return {active};
  }
  if(original)await atomic(slotFile(root,0,'sav'),original);
  if(clock)await atomic(slotFile(root,0,'rtc'),clock);
  await writeState(root,0);return {active:0};
}
async function syncSlot(root,state){
  const save=await validSaveFile(liveFile(root,'sav'));
  if(compact(save))throw Error('Unexpected compact save; preserved without overwriting slot');
  if(save)await atomic(slotFile(root,state.active,'sav'),save);
  await setFile(slotFile(root,state.active,'rtc'),await validClockFile(liveFile(root,'rtc')));
}
async function listSlots(root){
  const state=await initSlots(root);await syncSlot(root,state);
  const saves=await Promise.all(Array.from({length:SLOT_COUNT},(_,i)=>validSaveFile(slotFile(root,i,'sav'))));
  return {activeSlot:state.active,saves};
}
async function selectSlot(root,index){
  if(!validSlot(index))throw Error('Select save slot 1 through 5');
  const state=await initSlots(root);await syncSlot(root,state);
  if(index!==state.active){await validSaveFile(slotFile(root,index,'sav'));await validClockFile(slotFile(root,index,'rtc'));await writeState(root,state.active,index);await applySlot(root,index);await writeState(root,index);}
  return index;
}
async function getManagedProfiles(root){
  const {activeSlot,saves}=await listSlots(root);
  return {available:true,format:'brisk-dex-managed',activeSlot,profiles:saves.map((s,slot)=>s?{slot,occupied:true,virtualSave:Uint8Array.from(s.subarray(28))}:{slot,occupied:false})};
}
async function backupSlots(root){
  const {activeSlot,saves}=await listSlots(root);
  const profiles=await Promise.all(saves.map(async(s,i)=>({save:s?s.toString('base64'):null,rtc:s?(await validClockFile(slotFile(root,i,'rtc')))?.toString('ascii')||null:null})));
  return JSON.stringify({format:'brisk-dex-slots-backup',version:3,profile:'brisk',activeSlot,profiles},null,2)+'\n';
}
async function restoreSlots(root,text){
  if(Buffer.byteLength(text)>MAX_BACKUP_BYTES)throw Error('Backup too large');
  const doc=JSON.parse(text);
  if(doc.format==='brisk-native-backup'){
    const data=parseBackup(text,'brisk');
    if(compact(data.save))throw Error('Compact backup requires migration before restore');
    const state=await initSlots(root);await syncSlot(root,state);
    const result=await restoreBackup(root,'brisk',text);await syncSlot(root,state);return result;
  }
  const count=doc.version===2?2:doc.version===3?SLOT_COUNT:0;
  if(doc.format!=='brisk-dex-slots-backup'||doc.profile!=='brisk'||!count||!Array.isArray(doc.profiles)||doc.profiles.length!==count||!validSlot(doc.activeSlot)||doc.activeSlot>=count)throw Error('Invalid slot backup');
  const profiles=doc.profiles.map(p=>{
    if(!p||!Object.hasOwn(p,'save')||!Object.hasOwn(p,'rtc'))throw Error('Missing backup fields');
    validateClock(p.rtc);if(p.save===null){if(p.rtc!==null)throw Error('Clock without save');return {save:null,rtc:null};}
    if(typeof p.save!=='string')throw Error('Invalid save encoding');const save=Buffer.from(p.save,'base64');
    if(save.toString('base64')!==p.save||compact(save))throw Error('Invalid or compact backup save');validateSave(save,'brisk');return {save,rtc:p.rtc};
  });
  const state=await initSlots(root);await syncSlot(root,state);
  const previous=slotsDir(root)+'.before-restore-'+randomUUID(),staging=slotsDir(root)+'.restore-'+randomUUID();
  await fs.mkdir(staging);
  try{
    for(let i=0;i<profiles.length;i++){const p=profiles[i];if(p.save)await atomic(path.join(staging,'slot-'+(i+1)+'.sav'),p.save);if(p.rtc)await atomic(path.join(staging,'slot-'+(i+1)+'.rtc'),p.rtc);}
    await atomic(path.join(staging,'state.json'),JSON.stringify({version:1,active:state.active,pending:doc.activeSlot}));
    const old=await installRestore(slotsDir(root),staging,previous);
    await initSlots(root);return {previous:old};
  }finally{await discardUnjournaledStage(slotsDir(root),staging);}
}
module.exports={MAX_BACKUP_BYTES,crc32,validateSave,saveDirectory,createBackup,parseBackup,restoreBackup,SLOT_COUNT,listSlots,selectSlot,getManagedProfiles,backupSlots,restoreSlots};
