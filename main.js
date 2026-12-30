const { app, BrowserWindow, ipcMain, dialog, protocol, net } = require('electron');
// Both native engines and their save journals share this app's userData.
// Exit the second process before installing any IPC handlers or touching files.
if (!app.requestSingleInstanceLock()) { app.quit(); return; }
const path = require('path');
const fs = require('fs/promises');
const fsSync = require('fs');
const {EmbeddedNativeGame,embeddedStatus}=require('./native-embedded');
const nativeSaves=require('./native-saves');
const {getNativeProfiles}=require('./native-profile-reader');
const {NativeUpdater}=require('./native-updater');
const nativeUpdater=new NativeUpdater({userData:app.getPath('userData'),bundledRoot:process.env.BRISK_BUNDLED_ROOT||__dirname});
function nativeResources(){
  const exe=process.platform==='win32'?'pokeemerald-native.exe':'pokeemerald-native';
  return fsSync.existsSync(path.join(__dirname,'native-game',process.platform,exe))?__dirname:(app.isPackaged?process.resourcesPath:__dirname);
}

const {assetPath}=require('./desktop-content');
const {pathToFileURL}=require('node:url');
let mainWindow;
app.on('second-instance',()=>{
  if(!mainWindow||mainWindow.isDestroyed()){if(app.isReady())createWindow();return;}
  if(mainWindow.isMinimized())mainWindow.restore();
  mainWindow.show();mainWindow.focus();
});
let openedSavePath=null;
const {translateText}=require('./translation-service');
ipcMain.handle('translate-text',(_,text,language)=>translateText(text,language));
function lastSavePath(){return path.join(app.getPath('userData'),'briskdex-last-save.json');}
async function rememberSave(filePath){openedSavePath=filePath;await writeFileAtomically(lastSavePath(),JSON.stringify({filePath}));}
ipcMain.handle('load-last-sav',async()=>{
 try{const {filePath}=JSON.parse(await fs.readFile(lastSavePath(),'utf8'));const buffer=await fs.readFile(filePath);openedSavePath=filePath;return {filePath,buffer:new Uint8Array(buffer)};}
 catch(e){if(e.code==='ENOENT')return null;return {error:e.message};}
});

function createWindow(){
  mainWindow = new BrowserWindow({
    width: 1180,
    height: 820,
    minWidth: 720,
    minHeight: 560,
    backgroundColor: '#0b0b0c',
    autoHideMenuBar: true,
    webPreferences: {
      preload: path.join(__dirname, 'preload.js'),
      contextIsolation: true,
      nodeIntegration: false,
      sandbox: true
    }
  });
  // Use Electron's native window fullscreen; the renderer displays only the
  // game framebuffer in its immersive overlay, not the surrounding Dex UI.
  for(const [eventName,fullscreen] of [['enter-full-screen',true],['leave-full-screen',false]])
    mainWindow.on(eventName,()=>{if(!mainWindow.isDestroyed())mainWindow.webContents.send('native-game-fullscreen-changed',fullscreen);});
  mainWindow.loadURL('brisk://app/index.html');
}

app.whenReady().then(async () => {
  // New runtime packages never require another installer. Downloads are staged
  // in user-data without touching saves and become active on the next launch.
  // Restart here, before opening any game or Dex UI, so unsaved progress is safe.
  try {
    const config=await nativeUpdater.config();
    if(config.automatic && (await nativeUpdater.state()).pending){
      await nativeUpdater.activate();
      app.relaunch();
      app.exit(0);
      return;
    }
  } catch(error){console.warn('Automatic update activation:',error.message);}
  protocol.handle('brisk',request=>{const target=assetPath(request.url,__dirname);return target?net.fetch(pathToFileURL(target).href):new Response('Not found',{status:404});});
  createWindow();
  const checkAutomatic=async()=>{try{if((await nativeUpdater.config()).automatic){const result=await nativeUpdater.check();if(!result.ok)console.warn('Update check:',result.message);}}catch(error){console.warn('Update check:',error.message);}};
  // Regularly download updates; never automatically stop an active game.
  setInterval(checkAutomatic,30*60*1000).unref();
  app.on('activate', () => {
    if (BrowserWindow.getAllWindows().length === 0) createWindow();
  });
});

app.on('window-all-closed', () => {
  if(!mainWindow)return;
  if (process.platform !== 'darwin') app.quit();
});

function storagePath(){
  return path.join(app.getPath('userData'), 'briskdex-storage.json');
}

async function writeFileAtomically(filePath, data){
  const temporaryPath = `${filePath}.tmp-${process.pid}-${Date.now()}`;
  try{
    await fs.writeFile(temporaryPath, data, { flag: 'wx' });
    await fs.rename(temporaryPath, filePath);
  }catch(err){
    try{ await fs.unlink(temporaryPath); }catch(_){}
    throw err;
  }
}

/* ---- Open a .sav or .srm file via native dialog, return its path + raw bytes ---- */
ipcMain.handle('open-sav', async () => {
  const result = await dialog.showOpenDialog(mainWindow, {
    title: 'Open a Brisk Emerald save file',
    filters: [{ name: 'Game Boy Advance Save', extensions: ['sav', 'srm'] }],
    properties: ['openFile']
  });
  if (result.canceled || result.filePaths.length === 0) return null;
  const filePath = result.filePaths[0];
  const buffer = await fs.readFile(filePath);
  await rememberSave(filePath);
  return { filePath, buffer: new Uint8Array(buffer) };
});

/* ---- Write modified save bytes back to disk, keeping a timestamped backup ---- */
ipcMain.handle('write-sav', async (event, filePath, bytes) => {
  try{
    if(filePath!==openedSavePath)throw new Error('Open this save before writing it.');
    const dir = path.dirname(filePath);
    const base = path.basename(filePath, path.extname(filePath));
    const stamp = new Date().toISOString().replace(/[:.]/g, '-');
    const ext = path.extname(filePath) || '.sav';
    const backupPath = path.join(dir, `${base}.backup-${stamp}${ext}`);
    if (fsSync.existsSync(filePath)){
      await fs.copyFile(filePath, backupPath);
    }
    await writeFileAtomically(filePath, Buffer.from(bytes));
    return { ok: true, backupPath };
  }catch(err){
    return { ok: false, error: err.message };
  }
});

/* ---- External storage persisted as a JSON file outside the app bundle ---- */
ipcMain.handle('load-storage', async () => {
  try{
    const raw = await fs.readFile(storagePath(), 'utf8');
    const data = JSON.parse(raw);
    if (!Array.isArray(data)) throw new Error('External storage file is not a Pokémon list.');
    return data;
  }catch(err){
    if (err.code === 'ENOENT') return [];
    throw err;
  }
});

ipcMain.handle('save-storage', async (event, data) => {
  try{
    if (!Array.isArray(data)) throw new Error('Storage data must be a list.');
    for (const entry of data){
      if (!entry || typeof entry.id !== 'string' || typeof entry.raw80 !== 'string'){
        throw new Error('Storage contains an invalid Pokémon record.');
      }
      const raw = Buffer.from(entry.raw80, 'base64');
      if (raw.length !== 80) throw new Error('A Pokémon record must contain exactly 80 bytes.');
    }
    await writeFileAtomically(storagePath(), JSON.stringify(data));
    return { ok: true };
  }catch(err){
    return { ok: false, error: err.message };
  }
});

ipcMain.handle('load-game-data', async () => {
  const raw = await fs.readFile(path.join(__dirname, 'brisk-dex-data.json'), 'utf8');
  return JSON.parse(raw);
});

ipcMain.handle('load-trainer-data', async () => {
  const raw = await fs.readFile(path.join(__dirname, 'brisk-dex-trainer-teams.json'), 'utf8');
  return JSON.parse(raw);
});

ipcMain.handle('load-bundled-icons', async () => {
  const folderPath = path.join(__dirname, 'brisk-dex-icons');
  const icons = {};
  const shinyIcons = {};
  for (const entry of await fs.readdir(folderPath, { withFileTypes: true })){
    if (!entry.isFile() || !/^\d+(?:_shiny)?\.png$/i.test(entry.name)) continue;
    const data = await fs.readFile(path.join(folderPath, entry.name));
    const match = entry.name.match(/^(\d+)(_shiny)?\.png$/i);
    const target = match[2] ? shinyIcons : icons;
    target[match[1]] = `data:image/png;base64,${data.toString('base64')}`;
  }
  const manifest = JSON.parse(await fs.readFile(path.join(__dirname, 'brisk-dex-asset-patches/manifest.json'), 'utf8'));
  const packs = new Set(Object.entries(manifest).filter(([key]) => key.startsWith('brisk-dex-icons/')).map(([,file]) => file));
  for (const file of packs) {
    const compressed = JSON.parse(await fs.readFile(path.join(__dirname, 'brisk-dex-asset-patches', file), 'utf8'));
    const entries = JSON.parse(require('node:zlib').gunzipSync(Buffer.from(compressed, 'base64')).toString('utf8'));
    for (const [key, value] of Object.entries(entries)) {
      const match = /^brisk-dex-icons\/(\d+)(_shiny)?\.png$/i.exec(key);
      if (match) (match[2] ? shinyIcons : icons)[match[1]] = value;
    }
  }
  return { icons, shinyIcons };
});

/* ---- Load a folder of icon images. Supports two layouts:
   1) flat: <folder>/<speciesId>.png   (output of tools/extract_data.py)
   2) source tree: <folder>/<name>/icon.png (a graphics/pokemon checkout) --
      in this case we key by folder name; the renderer matches names to ids. */
ipcMain.handle('open-icon-folder', async () => {
  const result = await dialog.showOpenDialog(mainWindow, {
    title: 'Choose an icon folder (brisk-dex-icons, or graphics/pokemon)',
    properties: ['openDirectory']
  });
  if (result.canceled || result.filePaths.length === 0) return null;
  const folderPath = result.filePaths[0];
  const icons = {};
  const shinyIcons = {};

  const toDataUrl = async (filePath) => {
    const buf = await fs.readFile(filePath);
    const ext = path.extname(filePath).toLowerCase();
    const mime = ext === '.gif' ? 'image/gif' : ext === '.jpg' || ext === '.jpeg' ? 'image/jpeg' : 'image/png';
    return `data:${mime};base64,${buf.toString('base64')}`;
  };

  const walk = async (dir) => {
    const rel = path.relative(folderPath, dir).split(path.sep).join('').replace(/[_-]/g, '').toLowerCase();
    for (const entry of await fs.readdir(dir, { withFileTypes: true })){
      const filePath = path.join(dir, entry.name);
      if (entry.isDirectory()) await walk(filePath);
      else if (entry.isFile()){
        const numeric = entry.name.match(/^(\d+)(_shiny)?\.(png|gif|jpg|jpeg)$/i);
        const nameMatch = entry.name.match(/^icon(_shiny)?\.png$/i);
        if (numeric){
          const target = numeric[2] ? shinyIcons : icons;
          target[numeric[1]] = await toDataUrl(filePath);
        } else if (nameMatch && rel){
          const target = nameMatch[1] ? shinyIcons : icons;
          target['name:' + rel] = await toDataUrl(filePath);
        }
      }
    }
  };
  await walk(folderPath);
  return { folderPath, icons, shinyIcons };
});


ipcMain.handle('load-asset-patch', async (_, file) => {
 if(typeof file!=='string'||!/^brisk-dex-asset-patches\/(manifest|[0-9]+|tm-[0-9]+|sync-[0-9a-f]+)\.json$/.test(file))throw new Error('Invalid graphic pack');
 return fs.readFile(path.join(__dirname,file),'utf8');
});

function battleRelayAddresses(port){
  const interfaces=require('os').networkInterfaces();
  const candidates=[];
  for(const [name,entries] of Object.entries(interfaces)){
    for(const entry of entries||[]){
      if(entry.family!=='IPv4'||entry.internal)continue;
      const address=entry.address;
      const privateAddress=/^192\.168\./.test(address)||/^10\./.test(address)||/^172\.(1[6-9]|2\d|3[01])\./.test(address);
      const virtual=/virtual|vmware|vbox|hyper-v|vethernet|tailscale|zerotier|hamachi|docker|wsl/i.test(name);
      let score=privateAddress?100:25;
      if(/^192\.168\./.test(address))score+=20;
      if(/wi-?fi|wireless|ethernet|lan/i.test(name))score+=15;
      if(virtual)score-=80;
      candidates.push({name,address,url:'http://'+address+':'+port,score});
    }
  }
  candidates.sort((a,b)=>b.score-a.score||a.name.localeCompare(b.name));
  const lanUrls=candidates.map(item=>item.url);
  return {url:lanUrls[0]||('http://127.0.0.1:'+port),localUrl:'http://127.0.0.1:'+port,lanUrls};
}

ipcMain.handle('get-battle-relay-info',async()=>{
  const port=Number(process.env.PORT||8787);
  return battleRelayAddresses(port);
});

let localBattleRelay=null;
ipcMain.handle('start-battle-relay',async()=>{
  try{
    if(!localBattleRelay)localBattleRelay=require('./battle-server');
    const address=await localBattleRelay.ready;
    return Object.assign({ok:true},battleRelayAddresses(address.port));
  }catch(err){return {ok:false,error:err.message};}
});
app.on('will-quit',()=>{if(localBattleRelay)localBattleRelay.server.close();});



/* A single Pokemon Brisk Emerald installation owns this native process and its game tab.
   No executable selection, shell execution, or second SDL window. */
let nativeGame=null;
let nativeTransferBusy=false;
function getNativeGame(){
  if(!nativeGame){
    nativeGame=new EmbeddedNativeGame({
      webContents:mainWindow.webContents,
      resources:nativeResources(),
      userData:app.getPath('userData')
    });
  }
  nativeGame.webContents=mainWindow.webContents;
  return nativeGame;
}
function requireMainRenderer(event){
  if(!mainWindow||event.sender!==mainWindow.webContents||event.senderFrame!==mainWindow.webContents.mainFrame)
    throw new Error('Native game command must originate from the Pokemon Brisk Emerald main page');
}
ipcMain.handle('native-game-fullscreen',async(event,enabled)=>{
  requireMainRenderer(event);
  if(typeof enabled!=='boolean')return {ok:false,error:'Invalid fullscreen state.'};
  mainWindow.setFullScreen(enabled);
  return {ok:true,fullscreen:mainWindow.isFullScreen()};
});
ipcMain.handle('native-game-export-diagnostics',async event=>{
  requireMainRenderer(event);
  return getNativeGame().exportDiagnostics();
});
ipcMain.handle('native-game-status',async event=>{
  requireMainRenderer(event);
  return embeddedStatus({resources:nativeResources()});
});
// Read-only profile projection; the engine continues to own and save both
// independent Brisk profiles. Never write a synthetic Dex view to PENSAVE.
ipcMain.handle('native-game-profiles',async event=>{
  requireMainRenderer(event);
  try{
    if(nativeGame?.child||nativeGame?.starting||nativeGame?.stopping||nativeTransferBusy)return {available:false,reason:'Stop the game before refreshing saves.'};
    nativeTransferBusy=true;
    try{return await nativeSaves.getManagedProfiles(app.getPath('userData'));}finally{nativeTransferBusy=false;}
  }catch(error){return {available:false,error:error.message};}
});
ipcMain.handle('native-game-select-slot',async(event,slot)=>{
  requireMainRenderer(event);
  if(nativeTransferBusy||nativeGame?.child||nativeGame?.starting||nativeGame?.stopping)return {ok:false,error:'Stop the game before switching saves.'};
  nativeTransferBusy=true;try{return {ok:true,activeSlot:await nativeSaves.selectSlot(app.getPath('userData'),slot)};}catch(error){return {ok:false,error:error.message};}finally{nativeTransferBusy=false;}
});
ipcMain.handle('native-game-start',async event=>{
  requireMainRenderer(event);
  if(nativeTransferBusy)return {ok:false,error:'Finish the save backup or restore first.'};
  // Never re-read or sync a live save while its native engine can write it.
  if(nativeGame?.stopping)return {ok:false,error:'The game is still stopping. Try again in a moment.'};
  if(nativeGame?.child)return {ok:true,alreadyRunning:true};
  nativeTransferBusy=true;
  try{const status=await embeddedStatus({resources:nativeResources()});if(status.status==='ready'&&status.profile==='brisk')await nativeSaves.listSlots(app.getPath('userData'));return await getNativeGame().start();}catch(error){return {ok:false,error:error.message};}finally{nativeTransferBusy=false;}
});
ipcMain.handle('native-game-stop',event=>{
  requireMainRenderer(event);
  return nativeGame?nativeGame.stop():{ok:true};
});
ipcMain.on('native-game-input',(event,mask)=>{
  try{requireMainRenderer(event);if(nativeGame)nativeGame.input(mask);}catch(error){console.warn('native input ignored:',error.message);}
});
let nativeQuitPending=false;
app.on('before-quit',event=>{
  if(nativeQuitPending){event.preventDefault();return;}
  if(nativeTransferBusy){
    event.preventDefault();
    dialog.showErrorBox('Brisk save operation in progress','Finish the current save operation before closing Brisk Dex.');
    return;
  }
  if(!nativeGame?.child&&!nativeGame?.starting&&!nativeGame?.stopping)return;
  // Keep the lifetime single-instance lock until the native child really
  // exits. Merely sending a stop signal and quitting can leave a live writer.
  event.preventDefault();
  nativeQuitPending=true;
  void (async()=>{
    try{
      const result=await nativeGame.stop();
      if(!result.ok)throw new Error(result.error||'Native game did not stop.');
      nativeQuitPending=false;
      app.quit();
    }catch(error){
      nativeQuitPending=false;
      dialog.showErrorBox('Unable to close Brisk Dex',error.message);
    }
  })();
});

for(const action of ['backup','restore'])ipcMain.handle('native-game-'+action,async event=>{
  requireMainRenderer(event);
  if(nativeTransferBusy||nativeGame?.child||nativeGame?.starting||nativeGame?.stopping)
    return {ok:false,error:'Save in the game menu and stop the game before transferring saves.'};
  nativeTransferBusy=true;
  try{
    const status=await embeddedStatus({resources:nativeResources()});
    if(status.status!=='ready')throw new Error(status.message);
    const userData=app.getPath('userData');
    const filters=[{name:'Brisk native save backup',extensions:['briskbackup']}];
    if(action==='backup'){
      const backup=status.profile==='brisk'?await nativeSaves.backupSlots(userData):await nativeSaves.createBackup(userData,status.profile);
      const selected=await dialog.showSaveDialog(mainWindow,{title:'Back up all native save profiles',defaultPath:status.profile+'-'+new Date().toISOString().slice(0,10)+'.briskbackup',filters});
      if(selected.canceled)return {canceled:true};
      await writeFileAtomically(selected.filePath,backup);
      return {ok:true,message:'All save profiles and the game clock were backed up.'};
    }
    const selected=await dialog.showOpenDialog(mainWindow,{title:'Restore a native save backup',properties:['openFile'],filters});
    if(selected.canceled)return {canceled:true};
    const file=await fs.open(selected.filePaths[0],'r');
    let text;
    try{
      if((await file.stat()).size>nativeSaves.MAX_BACKUP_BYTES)throw new Error('The backup is too large.');
      const bytes=Buffer.alloc(nativeSaves.MAX_BACKUP_BYTES+1);
      const {bytesRead}=await file.read(bytes,0,bytes.length,0);
      if(bytesRead>nativeSaves.MAX_BACKUP_BYTES)throw new Error('The backup is too large.');
      text=bytes.subarray(0,bytesRead).toString('utf8');
    }finally{await file.close();}
    if(status.profile==='brisk')await nativeSaves.restoreSlots(userData,text);else await nativeSaves.restoreBackup(userData,status.profile,text);
    return {ok:true,message:'All save profiles and the game clock were restored. Your previous saves were kept as a recovery copy.'};
  }catch(error){return {ok:false,error:error.code==='ENOENT'?'No native save exists yet. Save using the in-game menu first.':error.message};}
  finally{nativeTransferBusy=false;}
});

ipcMain.handle('native-game-configure',(event,options)=>{requireMainRenderer(event);return getNativeGame().configure(options);});
ipcMain.handle('app-ready',async event=>{requireMainRenderer(event);await nativeUpdater.confirm();nativeUpdater.config().then(config=>{if(config.automatic)nativeUpdater.check();}).catch(console.warn);return {ok:true};});
ipcMain.handle('app-update-status',event=>{requireMainRenderer(event);return nativeUpdater.status();});
ipcMain.handle('app-update-check',event=>{requireMainRenderer(event);return nativeUpdater.check();});
ipcMain.handle('app-update-configure',(event,automatic)=>{requireMainRenderer(event);return nativeUpdater.configure(automatic);});
for(const action of ['apply','rollback'])ipcMain.handle('app-update-'+action,async event=>{
  requireMainRenderer(event);
  if(nativeTransferBusy||nativeGame?.child||nativeGame?.starting||nativeGame?.stopping)return {ok:false,message:'Save your game and stop it before restarting for an update.'};
  nativeTransferBusy=true;
  try{
    if(action==='apply')await nativeUpdater.activate();else await nativeUpdater.rollback();
    app.relaunch();app.exit(0);return {ok:true};
  }catch(error){return {ok:false,message:error.message};}
  finally{nativeTransferBusy=false;}
});
