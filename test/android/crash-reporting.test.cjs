const test=require('node:test');
const assert=require('node:assert/strict');
const fs=require('node:fs');
const base='android/app/src/main/java/com/briskemerald/briskdex/';
const reporter=fs.readFileSync(base+'BriskCrashReports.java','utf8');
const plugin=fs.readFileSync(base+'BriskNativeGamePlugin.java','utf8');
test('reporting is opt-in before accessing app exit records, with supported SDK gating',()=>{
  assert.match(reporter,/if \(Build.VERSION.SDK_INT < 30\) return;[\s\S]*?if \(!p.getBoolean\(OPT, false\)\) return;[\s\S]*?getHistoricalProcessExitReasons\(context.getPackageName\(\), pid, 5\)/);
  assert.match(reporter,/Turn on[\s\S]*?putBoolean\(OPT, true\)/);
  assert.match(reporter,/Turn off and clear local report[\s\S]*?edit\(\).clear\(\).apply\(\)/);
  assert.match(reporter,/p.getBoolean\(OPT, false\)[\s\S]*?putLong\(START/);
});
test('report emits a strict metadata allowlist and only shares after an explicit button press',()=>{
  const fields=Array.from(reporter.matchAll(/\.put\("([^"]+)"/g),m=>m[1]);
  assert.deepEqual(fields,['schema','app_version','android_api','phase','exit_reason','exit_status']);
  assert.doesNotMatch(reporter,/getTraceInputStream|getDescription|getFilesDir|getExternalFilesDir|HttpClient|HttpURLConnection|https?:\/\//);
  assert.match(reporter,/setPositiveButton\("Share report"[\s\S]*Intent.ACTION_SEND[\s\S]*Intent.createChooser/);
  assert.match(reporter,/default: continue;/);
});
test('start is persisted before native entry and normal return clears the attempt',()=>{
  assert.match(plugin,/gameStarted\(getContext\(\)\);\s*try \{ code=nativeRun[\s\S]*?finally \{ BriskCrashReports.gameStopped/);
  assert.match(reporter,/started > 0 && recordedPid > 0 && exitPid == recordedPid[\s\S]*?exited >= started && exited <= now/);
});

test('automatic delivery remains separately paired and restricted to the private inbox schema',()=>{
  const transport=fs.readFileSync(base+'BriskInboxTransport.java','utf8');
  assert.deepEqual(Array.from(transport.matchAll(/\.put\("([^"]+)"/g), m=>m[1]),
    ['id','format','game','type','version','platform','reason','stage','android_api','exit_status']);
  assert.match(reporter,/if \(!p.getBoolean\(OPT, false\) \|\| !BriskInboxTransport.validToken\(token\)/);
  assert.match(transport,/https:\/\/project-desk-game-api\.r4f86c2gzg\.chatgpt\.site\/v1\/crashes/);
  assert.match(transport,/setInstanceFollowRedirects\(false\)/);
  assert.match(transport,/BriskReportPolicy.accepts\(status, id, digest, accepted.optString\("id"\), accepted.optString\("sha256"\)\)/);
});

const template=fs.readFileSync('android-native/java/BriskNativeGamePlugin.java','utf8');
test('the packaging template keeps the reporting bridge and lifecycle hooks',()=>{
  const installer=fs.readFileSync('tools/install_android_native.mjs','utf8');
  assert.match(installer,/android-native','java','BriskNativeGamePlugin.java/);
  assert.match(template,/@PluginMethod\s+public void crashReporting\(PluginCall call\)/);
  assert.match(template,/BriskCrashReports\.show\(getActivity\(\)\);\s*call\.resolve\(\)/);
  assert.match(template,/gameStarted\(getContext\(\)\);\s*try\s*\{\s*code=nativeRun[\s\S]*?finally\s*\{\s*BriskCrashReports\.gameStopped/);
});


test('packaged and source Java bridges report only enumerated save stages',()=>{
  const stages=["save_preflight","save_update","save_switch","save_backup","save_restore","save_migration"];
  for(const bridge of [plugin, template]){
    const found=Array.from(bridge.matchAll(/BriskCrashReports.saveFailed\(getContext\(\), "([^"]+)"\)/g),m=>m[1]);
    assert.deepEqual([...new Set(found)].sort(),stages.sort());
  }
  const activity=fs.readFileSync(base+'MainActivity.java','utf8');
  assert.match(activity,/onResume\(\)[\s\S]*?BriskCrashReports.sendPending\(this\)/);
  assert.match(reporter,/putInt\(ATTEMPTS, attempts \+ 1\)[\s\S]*?commit\(\)/);
  assert.match(reporter,/backlog.offer\(entry\)/);
  assert.match(reporter,/BriskReportPolicy.validMetadata\(version, api, phase, reason, status\)/);
});

test('pure Java retry, revocation and mocked accepted delivery policy',()=>{
  const cp=require('node:child_process'), os=require('node:os'), path=require('node:path');
  const temp=fs.mkdtempSync(path.join(os.tmpdir(),'brisk-report-test-'));
  try {
    cp.execFileSync('java',['-m','jdk.compiler/com.sun.tools.javac.Main','-d',temp,base+'BriskReportPolicy.java',base+'BriskReportBacklog.java','test/android/BriskReportPolicyCheck.java']);
    cp.execFileSync('java',['-cp',temp,'com.briskemerald.briskdex.BriskReportPolicyCheck']);
  } finally { fs.rmSync(temp,{recursive:true,force:true}); }
});

test('actual Android installer preserves reporting policy, settings, and native hooks',()=>{
  const cp=require('node:child_process'), os=require('node:os'), path=require('node:path');
  const temp=fs.mkdtempSync(path.join(os.tmpdir(),'brisk-report-packaging-'));
  try {
    const files=['tools/install_android_native.mjs','tools/brisk-native-source.json',
      'android-native/java/BriskNativeGamePlugin.java','android-native/java/BriskAndroidSaveSlots.java',
      'android-native/java/BriskAndroidSaveStore.java','android-native/java/BriskSaveRestoreJournal.java','android-native/java/BriskAppUpdaterPlugin.java',
      'android/app/build.gradle','android/app/src/main/AndroidManifest.xml',
      ...['MainActivity','BriskCrashReports','BriskInboxTransport','BriskReportPolicy','BriskReportBacklog'].map(name=>base+name+'.java')];
    for(const file of files){
      const target=path.join(temp,file);fs.mkdirSync(path.dirname(target),{recursive:true});fs.copyFileSync(file,target);
    }
    const env={...process.env};for(const key of ['BRISK_ANDROID_GAME_ARCHIVE','BRISK_ANDROID_SDL2_SOURCE','BRISK_ANDROID_SDL2_LIBRARY']) delete env[key];
    cp.execFileSync(process.execPath,['tools/install_android_native.mjs'],{cwd:temp,env});
    const picked=fs.readFileSync(path.join(temp,base+'BriskNativeGamePlugin.java'),'utf8');
    assert.match(picked,/public void crashReporting/);
    assert.match(picked,/BriskCrashReports\.saveFailed\(getContext\(\), "save_update"\)/);
    assert.doesNotMatch(picked,/__BRISK_SOURCE_COMMIT__/);
    assert.equal(fs.readFileSync(path.join(temp,base+'BriskSaveRestoreJournal.java'),'utf8'),
      fs.readFileSync('android-native/java/BriskSaveRestoreJournal.java','utf8'));
    for(const name of ['MainActivity','BriskCrashReports','BriskInboxTransport','BriskReportPolicy','BriskReportBacklog']){
      const file=base+name+'.java';assert.equal(fs.readFileSync(path.join(temp,file),'utf8'),fs.readFileSync(file,'utf8'));
    }
  } finally { fs.rmSync(temp,{recursive:true,force:true}); }
});
