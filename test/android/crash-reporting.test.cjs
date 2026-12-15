const test=require('node:test');
const assert=require('node:assert/strict');
const fs=require('node:fs');
const base='android/app/src/main/java/com/briskemerald/briskdex/';
const reporter=fs.readFileSync(base+'BriskCrashReports.java','utf8');
const plugin=fs.readFileSync(base+'BriskNativeGamePlugin.java','utf8');
test('reporting is opt-in before accessing app exit records, with supported SDK gating',()=>{
  assert.match(reporter,/if \(Build.VERSION.SDK_INT < 30\) return;[\s\S]*?if \(!p.getBoolean\(OPT, false\)\) return;[\s\S]*?getHistoricalProcessExitReasons\(context.getPackageName\(\), pid, 5\)/);
  assert.match(reporter,/Turn on[\s\S]*?putBoolean\(OPT, true\)/);
  assert.match(reporter,/Turn off[\s\S]*?edit\(\).clear\(\).apply\(\)/);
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
