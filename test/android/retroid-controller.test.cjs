const assert=require('node:assert/strict');
const test=require('node:test');
const controls=require('../../native-controls.js');

test('Android controller presses work without a WebView gamepad, honor mapping, and release',()=>{
  assert.deepEqual(controls.controllerState([]),{mask:0,connected:false});
  controls.readAndroidController({connected:true,buttons:(1<<0)|(1<<9)|(1<<14)});
  assert.deepEqual(controls.controllerState([]),{mask:(1<<0)|(1<<3)|(1<<5),connected:true});
  const swapped=[...controls.defaults.buttons];
  [swapped[0],swapped[1]]=[swapped[1],swapped[0]];
  assert.equal(controls.controllerState([],swapped).mask,(1<<1)|(1<<3)|(1<<5));
  controls.readAndroidController({connected:true,buttons:0});
  assert.deepEqual(controls.controllerState([]),{mask:0,connected:true});
  controls.readAndroidController({connected:false,buttons:0});
  assert.deepEqual(controls.controllerState([]),{mask:0,connected:false});
});

test('native input avoids double-counting WebView; Web and desktop fallback still works',()=>{
  const pad={connected:true,mapping:'standard',buttons:[{pressed:true}],axes:[.6,0]};
  assert.deepEqual(controls.controllerState([pad]),{mask:17,connected:true});
  controls.readAndroidController({connected:true,buttons:2});
  assert.deepEqual(controls.controllerState([pad]),{mask:2,connected:true});
  controls.readAndroidController({connected:true,buttons:-1});
  assert.deepEqual(controls.controllerState([pad]),{mask:2,connected:true});
  controls.readAndroidController({connected:false});
  assert.deepEqual(controls.controllerState([pad]),{mask:17,connected:true});
});

test('Android packaging preserves the Activity that forwards physical controller events',()=>{
  const fs=require('node:fs');
  const path=require('node:path');
  const root=path.resolve(__dirname,'../..');
  const read=file=>fs.readFileSync(path.join(root,file),'utf8');
  const java=read('android/app/src/main/java/com/briskemerald/briskdex/MainActivity.java');
  assert.match(java,/dispatchKeyEvent\(KeyEvent event\)/);
  assert.match(java,/dispatchGenericMotionEvent\(MotionEvent event\)/);
  assert.match(java,/AXIS_HAT_X/);
  assert.match(java,/brisk-android-controller/);
  assert.match(java,/onInputDeviceRemoved/);
  assert.match(read('tools/patch_android.mjs'),/MainActivity\.java'\), activity, \{flag:'wx'\}/);
  assert.match(read('index.html'),/BriskNativeControls\.controllerState\(/);
});
