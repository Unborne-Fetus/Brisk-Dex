#!/usr/bin/env node
'use strict';
const fs=require('node:fs');
const path=require('node:path');
const os=require('node:os');
const {spawnSync}=require('node:child_process');
const {createHash}=require('node:crypto');
const assert=require('node:assert/strict');
const root=path.resolve(__dirname,'..');
const source=process.env.BRISK_NATIVE_SOURCE_DIR||path.join(root,'native-src','brisk-emerald-native');
const exe=process.env.BRISK_NATIVE_EXECUTABLE||path.join(root,'native-game','linux','pokeemerald-native');
const stock=fs.readFileSync(path.join(source,'tests','smoke','opening_start.replay'),'utf8');
const split=stock.indexOf('# ---- 4. The truck:');
assert.ok(split>0,'Pinned opening replay heading changed');
const prefix=stock.slice(0,split);
const begin=prefix.replace('wait-until task_first=Task_HandleMainMenuInput max 600',
  'wait-until task_first=Task_HandleMainMenuInput max 1000\nexpect native_heap_bytes=16777216');
const work=fs.mkdtempSync(path.join(os.tmpdir(),'brisk-truck-dedicated-'));
const out=path.join(work,'out');
fs.mkdirSync(out);
const save=path.join(work,'fresh-control.sav');
const rtc=path.join(work,'fresh-control.rtc');
function run(name,body){
  const replay=path.join(work,name+'.replay');
  fs.writeFileSync(replay,body);
  const env={...process.env};
  delete env.BRISK_FRAME_STREAM;
  const r=spawnSync(exe,[
    '--headless','--silent','--unthrottled','--rtc-fixed','1700000000',
    '--save',save,'--rtc-offset',rtc,'--replay',replay,'--out',out
  ],{cwd:source,env,encoding:'utf8',timeout:150000,maxBuffer:1024*1024});
  if(r.status!==0||r.error) {
    const dumps=fs.readdirSync(out).filter(f=>f.endsWith('.txt')).slice(-6);
    for(const file of dumps)console.error(file+'\n'+fs.readFileSync(path.join(out,file),'utf8').slice(-4500));
    throw Error(name+' '+(r.error||r.signal||r.status)+'\n'+(r.stdout||'').slice(-3500)+'\n'+(r.stderr||'').slice(-3500));
  }
}
const digest=()=>createHash('sha256').update(fs.readFileSync(save)).digest('hex');
const facts=f=>Object.fromEntries(fs.readFileSync(path.join(out,f+'.txt'),'utf8').split('\n').filter(x=>x.includes('=')).map(x=>x.split('=',2)));
try {
  run('completely-new-save',begin+`
wait-until controls_locked=0 max 3000
wait 20
expect map_name=MAP_INSIDE_OF_TRUCK
press START
wait 40
# Cursor starts on the first entry. Wrap to Return to Title, then Options, then Save.
press UP
wait 8
press UP
wait 8
press UP
wait 8
press A
wait 30
mash A until controls_locked=0 max 3000
wait 30
expect save_counter=1
expect map_name=MAP_INSIDE_OF_TRUCK
dump fresh_truck_saved
`);
  assert.equal(fs.statSync(save).size,131100,'ordinary native save exists');
  const before=facts('fresh_truck_saved');
  const hash=digest();
  run('separate-cold-continue-process',`
wait-until callback2=MainCB2_Intro max 1000
wait-until callback2=MainCB2 max 20000
wait-until task_first=Task_TitleScreenPhase3 max 600
press START
wait-until task_first=Task_HandleMainMenuInput max 1000
press A
wait-until callback2=CB2_Overworld max 1500
wait 20
wait-until controls_locked=0 max 1000
expect map_name=MAP_INSIDE_OF_TRUCK
expect player_name=Ab
expect save_counter=1
dump fresh_truck_continued
hold RIGHT
wait-until map_name=MAP_LITTLEROOT_TOWN max 600
release RIGHT
dump walked_out_of_truck
`);
  const after=facts('fresh_truck_continued');
  assert.ok(before.pos,'replay exposed actual saved tile');
  assert.equal(before.pos,after.pos,'Continue restores the same tile');
  assert.equal(digest(),hash,'cold Continue did not rewrite the save');
  console.log('DESKTOP CONTROL ONLY: ordinary truck save, separate process Continue, identical saved tile, controls and exit verified; original test-save bytes unchanged.');
} finally {
  fs.rmSync(work,{recursive:true,force:true});
}
