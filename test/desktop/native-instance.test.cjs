'use strict';
const {test}=require('node:test');
const assert=require('node:assert/strict');
const fs=require('node:fs');
const path=require('node:path');
const vm=require('node:vm');
const source=fs.readFileSync(path.resolve(__dirname,'../../main.js'),'utf8');

async function boot(lock=true){
  const handlers=new Map(), events=new Map(), calls=[];
  const app={
    requestSingleInstanceLock(){calls.push('lock');return lock;},
    quit(){calls.push('quit');},
    on(event,fn){events.set(event,fn);},
    getPath(){return '/unused';},
    whenReady(){return {then(fn){app.ready=fn;}};}
  };
  class BrowserWindow {
    constructor(){this.webContents={mainFrame:{}};app.window=this;}
    on(){}
    loadURL(){}
    isDestroyed(){return false;}
    isMinimized(){return true;}
    restore(){calls.push('restore');}
    show(){calls.push('show');}
    focus(){calls.push('focus');}
  }
  let game;
  class EmbeddedNativeGame {
    constructor(){game=this;}
    async start(){calls.push('start');this.child={};return {ok:true};}
  }
  const nativeSaves={async listSlots(){calls.push('sync-save');}};
  const modules={
    electron:{app,BrowserWindow,ipcMain:{handle:(k,v)=>handlers.set(k,v),on(){}},protocol:{handle(){}},dialog:{showErrorBox:(title,message)=>calls.push([title,message])}},
    './native-updater':{NativeUpdater:class {async config(){return {automatic:false};}}},
    './native-embedded':{EmbeddedNativeGame,embeddedStatus:async()=>({status:'ready',profile:'brisk'})},
    './native-saves':nativeSaves,
  };
  const req=name=>{if(Object.hasOwn(modules,name))return modules[name];if(name.startsWith('.'))return {};return require(name);};
  vm.runInNewContext('(function(){'+source+'\n})()', {require:req,process,__dirname:path.resolve(__dirname,'../..'),setInterval:()=>({unref(){}}),console});
  if(app.ready)await app.ready();
  return {app,calls,handlers,events,getGame:()=>game,event:()=>({sender:app.window.webContents,senderFrame:app.window.webContents.mainFrame})};
}
test('a second desktop instance exits before installing IPC handlers',async()=>{
  const h=await boot(false);
  assert.deepEqual(h.calls,['lock','quit']);
  assert.equal(h.handlers.size,0);
  assert.equal(h.app.window,undefined);
});
test('existing window is focused and an active or stopping engine cannot trigger a second save sync',async()=>{
  const h=await boot();
  h.events.get('second-instance')();
  assert.deepEqual(h.calls,['lock','restore','show','focus']);
  const start=h.handlers.get('native-game-start');
  assert.equal((await start(h.event())).ok,true);
  assert.equal((await start(h.event())).alreadyRunning,true);
  h.getGame().stopping=true;
  assert.equal((await start(h.event())).ok,false);
  assert.deepEqual(h.calls.slice(4),['sync-save','start']);
});

test('quitting waits for confirmed native engine exit before unlocking another instance',async()=>{
  const h=await boot();
  await h.handlers.get('native-game-start')(h.event());
  let finish;
  const game=h.getGame();
  game.stop=()=>new Promise(resolve=>{finish=()=>{game.child=null;resolve({ok:true});};});
  let prevented=0;
  const quit=h.events.get('before-quit');
  quit({preventDefault(){prevented++;}});
  quit({preventDefault(){prevented++;}});
  assert.equal(prevented,2,'both concurrent quit requests remain blocked');
  assert.ok(!h.calls.includes('quit'));
  finish();
  await new Promise(resolve=>setImmediate(resolve));
  assert.equal(h.calls.at(-1),'quit');
  quit({preventDefault(){prevented++;}});
  assert.equal(prevented,2,'once native engine has exited, normal shutdown proceeds');
});
test('failed native stop keeps the app open instead of granting another live writer access',async()=>{
  const h=await boot();
  await h.handlers.get('native-game-start')(h.event());
  const game=h.getGame();
  game.stop=async()=>({ok:false,error:'Native process did not exit'});
  let prevented=false;
  h.events.get('before-quit')({preventDefault(){prevented=true;}});
  await new Promise(resolve=>setImmediate(resolve));
  assert.equal(prevented,true);
  assert.ok(!h.calls.includes('quit'));
  assert.match(h.calls.at(-1)[1],/Native process did not exit/);
});
