const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');

const html = fs.readFileSync(path.join(__dirname, '../../index.html'), 'utf8');

function source(start, end) {
  const l = html.indexOf(start), r = html.indexOf(end, l);
  assert(l >= 0 && r > l, 'load the real renderer handlers');
  return html.slice(l, r);
}

function renderer({ result = { ok: true, message: 'Restored.' }, saveSource = 'integrated', occupied = true, error = null } = {}) {
  const elements = new Map(), handlers = {};
  const state = { available: true, activeSlot: 4, profiles: Array.from({ length: 5 }, (_, i) => ({ occupied: occupied && i === 4 })) };
  const getElementById = name => {
    if (!elements.has(name)) elements.set(name, {
      textContent: '', value: '0', style: {}, options: Array.from({length: 5}, () => ({})),
      addEventListener: (_, fn) => { handlers[name] = fn; }
    });
    return elements.get(name);
  };
  let reads = 0, cleared = false, slot = 0;
  const c = vm.createContext({
    document: { getElementById },
    window: { briskDexAPI: {
      selectNativeGameSlot: async () => ({}),
      restoreNativeSaves: async () => result, backupNativeSaves: async () => ({ ok: true, message: 'Backed up.' }),
      getNativeGameProfiles: async () => { reads++; if (error) throw Error(error); return state; }
    } },
    nativeRunning: false, gameSlotBusy: false, nativeEngineReady: true,
    saveSource, sourceBusy: false, nativeActiveSlot: 0,
    loadNativeProfile: i => { slot = i; return true; },
    showNoSourceSave: () => { cleared = true; }
  });
  vm.runInContext([
    source('async function refreshNativeProfiles(', "document.getElementById('native-profile-choice').addEventListener"),
    source('async function refreshGameSlotPicker(', "document.getElementById('native-game-slot').addEventListener"),
    source("for(const action of ['backup','restore'])document.getElementById('native-game-'+action).addEventListener", "document.querySelectorAll('#native-touch-keys")
  ].join('\n'), c);
  return { handlers, getElementById, metrics: () => ({ reads, cleared, slot }) };
}

test('successful restore updates both slot pickers from the stored active slot and refreshes Dex once', async () => {
  const r = renderer();
  await r.handlers['native-game-restore']();
  assert.deepEqual(r.metrics(), { reads: 1, cleared: false, slot: 4 });
  assert.equal(r.getElementById('native-game-slot').value, '4');
  assert.equal(r.getElementById('native-game-slot').options[4].textContent, 'Slot 5 (saved)');
  assert.equal(r.getElementById('native-profile-choice').value, '4');
  assert.equal(r.getElementById('native-game-status').textContent, 'Restored.');
});

test('restoring an empty integrated backup clears the stale Dex snapshot', async () => {
  const r = renderer({ occupied: false });
  await r.handlers['native-game-restore']();
  assert.equal(r.metrics().cleared, true);
  assert.equal(r.getElementById('native-profile-status').textContent, 'No integrated save slot has been saved yet.');
});

test('restore updates the game picker without switching a manual Dex save', async () => {
  const r = renderer({ saveSource: 'manual' });
  await r.handlers['native-game-restore']();
  assert.deepEqual(r.metrics(), { reads: 1, cleared: false, slot: 0 });
  assert.equal(r.getElementById('native-game-slot').value, '4');
});

test('backup or cancel does not reload profiles, and failed restore reports its error', async () => {
  const r = renderer({ result: { canceled: true } });
  await r.handlers['native-game-backup']();
  await r.handlers['native-game-restore']();
  assert.equal(r.metrics().reads, 0);
  assert.equal(r.getElementById('native-game-status').textContent, 'Backed up.');
  const f = renderer({ result: { ok: false, error: 'Invalid backup.' } });
  await f.handlers['native-game-restore']();
  assert.equal(f.metrics().reads, 0);
  assert.equal(f.getElementById('native-game-status').textContent, 'Invalid backup.');
});

test('restore acknowledges successful disk changes even when profile refresh errors', async () => {
  const r = renderer({ error: 'Read failed.' });
  await r.handlers['native-game-restore']();
  assert.equal(r.getElementById('native-game-status').textContent, 'Restored. The profiles could not be refreshed: Read failed.');
});
