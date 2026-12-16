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
  assert.match(transport,/https:\/\/crackshot-playtest-inbox\.r4f86c2gzg\.chatgpt\.site\/v1\/crashes/);
  assert.match(transport,/setInstanceFollowRedirects\(false\)/);
  assert.match(transport,/digest.equals\(accepted.optString\("sha256"\)\)/);
});

const template=fs.readFileSync('android-native/java/BriskNativeGamePlugin.java','utf8');
test('the packaging template keeps the reporting bridge and lifecycle hooks',()=>{
  const installer=fs.readFileSync('tools/install_android_native.mjs','utf8');
  assert.match(installer,/android-native','java','BriskNativeGamePlugin.java/);
  assert.match(template,/@PluginMethod\s+public void crashReporting\(PluginCall call\)/);
  assert.match(template,/BriskCrashReports\.show\(getActivity\(\)\);\s*call\.resolve\(\)/);
  assert.match(template,/gameStarted\(getContext\(\)\);\s*try\s*\{\s*code=nativeRun[\s\S]*?finally\s*\{\s*BriskCrashReports\.gameStopped/);
});
