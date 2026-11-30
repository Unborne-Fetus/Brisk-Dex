'use strict';
const test=require('node:test');
const assert=require('node:assert/strict');
const fs=require('node:fs');
const os=require('node:os');
const path=require('node:path');
const {spawnSync}=require('node:child_process');
const root=path.resolve(__dirname,'../..');
const installer=path.join(root,'tools/install_android_native.mjs');

function generate(channel) {
  const tmp=fs.mkdtempSync(path.join(os.tmpdir(),'brisk-update-generation-'));
  try {
    const put=(name,data)=>{
      const file=path.join(tmp,name);
      fs.mkdirSync(path.dirname(file),{recursive:true});
      fs.writeFileSync(file,data);
    };
    const java='android/app/src/main/java/com/briskemerald/briskdex/';
    put(java+'MainActivity.java','registerPlugin(SaveFilePickerPlugin.class);');
    put('tools/brisk-native-source.json',JSON.stringify({brisk_commit:'a'.repeat(40)}));
    for (const name of ['BriskNativeGamePlugin','BriskAndroidSaveStore','BriskAndroidSaveSlots','BriskAppUpdaterPlugin']) {
      put('android-native/java/'+name+'.java',fs.readFileSync(path.join(root,'android-native/java',name+'.java')));
    }
    put('android/app/build.gradle','android {\n    defaultConfig {\n    }\n}\n');
    put('android/app/src/main/AndroidManifest.xml','<manifest><application></application></manifest>');
    const env={...process.env};
    for(const key of ['BRISK_ANDROID_UPDATE_CHANNEL','BRISK_ANDROID_GAME_ARCHIVE','BRISK_ANDROID_SDL2_SOURCE','BRISK_ANDROID_SDL2_LIBRARY'])delete env[key];
    if(channel!==undefined)env.BRISK_ANDROID_UPDATE_CHANNEL=channel;
    const result=spawnSync(process.execPath,[installer],{cwd:tmp,env,encoding:'utf8'});
    const file=path.join(tmp,java,'BriskAppUpdaterPlugin.java');
    return {status:result.status,stderr:result.stderr,updater:fs.existsSync(file)?fs.readFileSync(file,'utf8'):''};
  } finally {
    fs.rmSync(tmp,{recursive:true,force:true});
  }
}
test('legacy update endpoint remains the default',()=>{
  const result=generate();
  assert.equal(result.status,0,result.stderr);
  assert.match(result.updater,/releases\/download\/android-updates\//);
  assert.doesNotMatch(result.updater,/releases\/download\/android-updates-v2\//);
});
test('migration build selects only the separate V2 release endpoint',()=>{
  const result=generate('android-updates-v2');
  assert.equal(result.status,0,result.stderr);
  assert.match(result.updater,/releases\/download\/android-updates-v2\//);
  assert.doesNotMatch(result.updater,/releases\/download\/android-updates\//);
  assert.match(result.updater,/sameSignature\(old,target\)/);
});
test('arbitrary update channels cannot replace the trusted release endpoint',()=>{
  const result=generate('https://untrusted.invalid');
  assert.notEqual(result.status,0);
  assert.match(result.stderr,/Unsupported Android update channel/);
  assert.equal(result.updater,'');
});
