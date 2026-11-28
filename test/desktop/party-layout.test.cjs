'use strict';
const {test}=require('node:test'),assert=require('node:assert/strict'),fs=require('node:fs'),path=require('node:path');
const html=fs.readFileSync(path.join(__dirname,'../../index.html'),'utf8');
function extract(start,end){const i=html.indexOf(start),j=html.indexOf(end,i+start.length);assert.ok(i>=0&&j>i);return html.slice(i,j);}
const source=extract('function readPartyLayout(','function parseSav(')+extract('function decodePokemon(','function speciesGrowthRate(');
const read=new Function('u32','u16','u8','decodeGen3String','SUB_ORDERS','NATURES','GAME_SHINY_ODDS',source+';return readPartyLayout;')((v,o)=>v.getUint32(o,true),(v,o)=>v.getUint16(o,true),(v,o)=>v.getUint8(o),()=>'',Array(24).fill('GAEM'),Array(25).fill('Hardy'),8);
function record(species,level=8){
  const bytes=new Uint8Array(100),v=new DataView(bytes.buffer);
  v.setUint32(0,24,true);v.setUint32(4,24,true);bytes[0x13]=2;
  v.setUint16(0x20,species,true);v.setUint16(0x1c,species,true);
  bytes[0x54]=level;v.setUint16(0x56,22,true);v.setUint16(0x58,24,true);
  return bytes;
}
function fixture(offset=0x238,count=2){let s=new Uint8Array(3968);s[offset-4]=count;for(let i=0;i<count;i++)s.set(record(10+i),offset+i*100);return s;}
test('party count ignores nonzero alignment padding',()=>{const s=fixture();s.set([0xcf,0xcf,0xcf],0x235);const r=read(s);assert.equal(r.verified,true);assert.deepEqual(r.party.map(x=>x.species),[10,11]);});
test('shifted party is recovered but not trusted for writing',()=>{const s=fixture(0x494);s.fill(0xcf,0x234,0x494-4);const r=read(s);assert.equal(r.offset,0x494);assert.equal(r.verified,false);assert.deepEqual(r.party.map(x=>x.level),[8,8]);});
test('garbage records do not turn into six fake party members',()=>{const s=new Uint8Array(3968);s.fill(0xcf,0x234,0x490);const r=read(s);assert.equal(r.offset,null);assert.deepEqual(r.party,[]);});
test('invalid checksum and impossible levels fail closed',()=>{const s=fixture();s[0x238+0x20]^=1;assert.equal(read(s).offset,null);const t=fixture();t[0x238+0x54]=207;assert.equal(read(t).offset,null);});
test('ambiguous shifted parties fail closed',()=>{const s=fixture(0x38,1);s.set(fixture(0x494,1).subarray(0x490,0x494+600),0x490);s[0x234]=0xcf;assert.equal(read(s).offset,null);});
test('empty party remains valid',()=>{const r=read(new Uint8Array(3968));assert.equal(r.verified,true);assert.equal(r.party.length,0);});
