'use strict';
if(!Element.prototype.replaceChildren)Element.prototype.replaceChildren=function(...items){this.textContent='';this.append(...items);};
const $=id=>document.getElementById(id);
const paused=Options.paused(), state=JSON.parse(Options.read());
if(!state.packs)state.packs=[];
const rates={30:'30 FPS',60:'60 FPS'};
function normalizeRate(settings){
 delete settings.refresh;
 delete settings.experimentalRate;
 settings.fps=settings.fps===30?30:60;
}
normalizeRate(state);
if(state.touchMode!==1)state.touchMode=0;
const drivers={0:'System',1:'Imported'};
for(const entry of JSON.parse(Options.drivers()))drivers[entry.id]=entry.name;
const tabs={
 'Graphics':[
  ['ftLight','Future Tone shaders'],
  ['ftFull','Extra FT effects (heavy, legacy lighting)'],
  ['dim','Screen dim',0,85,0],['shadowStrength','Shadow intensity',0,100,100],
  ['reflectQuality','Reflection quality',0,100,100]],
 'Color':[
  ['tone','Tone mapping',{0:'YCC EXP',1:'RGB LIN',2:'RGB LIN2',3:'Off'}],
  ['exposure','Exposure',0,500,100],['gamma','Gamma',10,300,100],
  ['saturation','Saturation',0,100,100],['pse','PSE exposure',0,100,49]],
 'Effects':[
  ['aa','Anti-aliasing',{0:'Off',1:'MLAA',2:'FXAA'}],
  ['filter','Filter',{0:'Nearest',1:'Bilinear',2:'Sharpen 5-tap',3:'Sharpen 4-tap',4:'Cone 4-tap',5:'Cone 2-tap'}],
  ['reflect','Reflection map',{256:'256 × 128',512:'512 × 256',1024:'1024 × 512'}],
  ['refract','Refraction map',{256:'256 × 128',512:'512 × 256',1024:'1024 × 512'}],
  ['noReflections','Disable reflections'],['noDof','Disable depth of field'],
  ['noShadows','Disable shadows'],['noSelfShadow','Disable self shadows'],
  ['sss','Subsurface scattering'],['taa','Temporal AA (experimental)'],
  ['shadowMap','Shadow maps',{512:'512 × 512',768:'768 × 768',2048:'2048px (Heavy)'}]],
 'FXAA':[['subpixel','Subpixel',0,100,75],['edge','Edge threshold',1,100,17],['edgeMin','Minimum edge',0,100,8]],
 'Speed':[['fps','Frame rate',rates],
  ['modelFix','Missing models workaround',{0:'Off',1:'On'}],
  ['startup','Compatibility startup',{0:'Off',1:'On'}],['memory','Memory saver',{0:'Off',1:'On'}],
  ['ramTarget','RAM limit (soft)',{2048:'2 GB',2304:'2.25 GB',2560:'2.5 GB',2816:'2.75 GB',3072:'3 GB',3328:'3.25 GB',3584:'3.5 GB',3840:'3.75 GB',4096:'4 GB',4608:'4.5 GB',5120:'5 GB',5632:'5.5 GB',6144:'6 GB',6656:'6.5 GB',7168:'7 GB',7680:'7.5 GB',8192:'8 GB',10240:'10 GB',12288:'12 GB'}],
  ['driver','Vulkan driver',drivers],['profilePasses','Log GPU timings'],
  ['directPresent','Low latency (test)'],
  ['enableMemoryHooks','Expanded mod memory (experimental)'],
  ['enableExtSave','Extended mod save data (experimental)'],
  ['disablePvLoader','Disable extra song limit patch'],
  ['disableStrArray','Disable custom mod names'],
  ['disableStability','Disable mod stability fixes']],
 'Game':[['controlLayout','Control layout',{0:'Switch (X A B Y)',1:'PlayStation (△ ○ × □)'}],['touchMode','Input at launch',{0:'Virtual gamepad',1:'Touch input (unrecommended)'}],['skipLogos','Skip startup logos'],['noMovie','Disable PV movies'],['noLyrics','Hide lyrics'],['noHands','Disable hand scaling'],
  ['difficultyTest','Unlock existing charts for testing'],
  ['ftUi','Future Tone menus (Japanese)'],
  ['ghostTest','Ghost Rule: reduce stage effects (test)'],
  ['challenge','Challenge Time on all difficulties'],['japanese','Japanese language and mod priority'],
  ['autoPlay','Auto-play charts (watch mode)'],
  ['ftExpressions','Arcade facial expressions (Future Tone)'],
  ['backMv','Play background music videos during songs']],
 'Mods':[]
};
if(paused){
 const live={
  'Quick':[
   ['autoPlay','Auto-play charts (watch mode)'],
   ['controlLayout','PlayStation button icons',{0:'Switch (X A B Y)',1:'PlayStation (△ ○ × □)'}],
   ['backMv','Play background music videos during songs']
  ]
 };
 tabs.Graphics=tabs.Graphics.filter(row=>!['ftLight','ftFull'].includes(row[0]));
 delete tabs.Mods;delete tabs.Game;delete tabs.Speed;
 const ordered=Object.assign(live,tabs);
 for(const k of Object.keys(tabs))delete tabs[k];
 Object.assign(tabs,ordered);
 $('caption').textContent='Quick Settings';
}
function node(tag,text){const e=document.createElement(tag);if(text!=null)e.textContent=text;return e;}
function button(title,fn){const b=node('button',title);b.className='bevel';b.onclick=fn;return b;}
function statusText(message){$('feedback').textContent=message;}
function check(text,on,fn){
 const label=node('label'),c=node('input');c.type='checkbox';c.checked=on;c.onchange=()=>fn(c.checked);
 label.append(c,document.createTextNode(text));return label;
}
function field([key,title,spec,max,normal]){
 const val=state[key]!=null?state[key]:(key==='fps'?60:(key==='touchMode'||key==='controlLayout')?0:-1);
 if(spec===undefined){
  const control=check(title,val===1,v=>{
   state[key]=v?1:-1;
   if(key==='ftFull' && v)state.ftLight=1;
   if(key==='ftLight' && !v)state.ftFull=-1;
   if(key==='ftLight'||key==='ftFull'){draw();statusText('Save and restart to apply Future Tone lighting.');}
  });
  if(key!=='ftFull')return control;
  const row=node('div'), info=button('',()=>$('ftDetails').showModal());
  row.className='ftRow';info.className='ftInfo';info.setAttribute('aria-label','About Extra FT effects');
  const icon=node('img');icon.src='icons/msg_information.png';icon.alt='';
  info.append(icon);row.append(control,info);return row;
 }
 if(typeof spec==='object'){
  const label=node('label',title),select=node('select');
  if(key!=='fps'&&key!=='touchMode'&&key!=='controlLayout')select.add(new Option(({memory:'Auto',driver:'Auto',startup:'Auto',ramTarget:'Unlimited'})[key]||'Game default',-1));
  for(const [k,v] of Object.entries(spec))select.add(new Option(v,k));
  select.value=String(val);select.onchange=()=>{
   const choice=Number(select.value);
   state[key]=choice;
   if(key==='touchMode'&&state[key]===1)ask('Also enable Tap Play once per save in Customization → Game/Control Config → Arcade Mode → Tap Play. Use touch input?',yes=>{
       if(!yes){state.touchMode=0;select.value='0';}
   });
   if(key==='ramTarget')statusText(choice<0?'No RAM target. Restart to apply.':'Trims idle memory near this target. Required game data may exceed it. Restart to apply.');
   if(key==='startup')statusText('Restart with system driver, memory saver, logo skip and basic effects. Settings stay saved.');
   if(key==='driver')statusText('Auto checks the GPU. Bundled drivers are for Adreno only.');
  };
  label.append(select);return label;
 }
 const wrap=node('div'),slider=node('input'),out=node('output');
 const enable=check(title,val>=0,v=>{state[key]=v?Number(slider.value):-1;update();});
 slider.type='range';slider.min=spec;slider.max=max;slider.value=val>=0?val:normal;slider.setAttribute('aria-label',title);
 function update(){
  slider.disabled=!(state[key]>=0);out.textContent=slider.disabled?'Auto':key==='dim'?slider.value+'%':(slider.value/100).toFixed(2);
 }
 slider.oninput=()=>{state[key]=Number(slider.value);update();};
 wrap.className='slider';wrap.append(enable,slider,out);update();return wrap;
}
let current=paused?'Quick':Options.profileTab()?'Profiles':Options.gameTab()?'Game':'Graphics';
if(!paused)tabs.Profiles=[];
if(!state.modSource)state.modSource='container';
if(!state.externalModsPath)state.externalModsPath='/storage/emulated/0/DivaMixPlus/mods';
if(!state.externalPacks)state.externalPacks=[];
function move(index,by){
 const list=state.packs;[list[index],list[index+by]]=[list[index+by],list[index]];draw();
}
function moveExternal(index,by){
 const list=state.externalPacks;[list[index],list[index+by]]=[list[index+by],list[index]];draw();
}
function syncExternalList(scan){
 const prev=new Map(state.externalPacks.map(p=>[p.id,p]));
 const byId=new Map(scan.mods.map(m=>[m.id,m]));
 const next=[];
 for(const p of state.externalPacks){
  const m=byId.get(p.id);
  if(m)next.push({id:m.id,name:m.name,enabled:p.enabled!==false});
 }
 for(const m of scan.mods){
  if(!prev.has(m.id))next.push({id:m.id,name:m.name,enabled:m.enabled!==false});
 }
 state.externalPacks=next;
}
function refreshStorageStatus(){
 if(current==='Mods' && state.modSource==='external')draw();
}
function setExternalPath(path){
 state.externalModsPath=path;
 draw();
 statusText('Shared folder updated. Press Save to apply.');
}
function mods(box){
 box.append(check('Enable data mods',!!state.mods,v=>state.mods=v));
 const srcRow=node('label','Mod source');
 const srcSel=node('select');
 srcSel.add(new Option('App container (default)','container'));
 srcSel.add(new Option('Shared folder (read-only, no copy)','external'));
 srcSel.value=state.modSource==='external'?'external':'container';
 srcSel.onchange=()=>{state.modSource=srcSel.value;draw();};
 srcRow.append(srcSel);
 box.append(srcRow);
 if(state.modSource==='external'){
  const granted=typeof Options.hasAllFilesAccess==='function'?Options.hasAllFilesAccess():false;
  const permRow=node('div');permRow.className='mod';
  if(granted){
   permRow.append(node('span','Storage access granted (read-only).'));
  }else{
   permRow.append(node('span','Storage access is needed to read your shared folder.'));
   permRow.append(button('Grant storage access',()=>Options.requestAllFilesAccess()));
  }
  box.append(permRow);
  const pathRow=node('div');pathRow.className='mod';
  const pathInput=node('input');
  pathInput.type='text';
  pathInput.value=state.externalModsPath||'/storage/emulated/0/DivaMixPlus/mods';
  pathInput.style.flex='1';
  pathInput.setAttribute('aria-label','Shared mods folder path');
  pathInput.onchange=()=>{state.externalModsPath=pathInput.value.trim()||'/storage/emulated/0/DivaMixPlus/mods';};
  pathRow.append(pathInput,
   button('Browse…',()=>Options.pickExternalFolder()),
   button('Scan folder',()=>{state.externalModsPath=pathInput.value.trim()||'/storage/emulated/0/DivaMixPlus/mods';draw();statusText('Scanned shared folder.');}));
  box.append(pathRow);
  const iso=node('div','Mods are read directly from this folder without copying. Saves, shader caches, and merged databases stay inside DivaMix+ Dev.');
  iso.className='note';
  box.append(iso);
  if(granted && typeof Options.scanExternalMods==='function'){
   const scan=JSON.parse(Options.scanExternalMods(state.externalModsPath));
   if(!scan.exists){
    box.append(node('div','Folder not found: '+scan.path));
   }else{
    syncExternalList(scan);
    if(!state.externalPacks.length){
     box.append(node('div','No unpacked mod folders found in '+scan.path));
    }else for(const [i,p] of state.externalPacks.entries()){
     const line=node('div');line.className='mod';
     const up=button('▲',()=>moveExternal(i,-1)),down=button('▼',()=>moveExternal(i,1));
     up.disabled=!i;down.disabled=i===state.externalPacks.length-1;
     line.append(check(p.name,p.enabled,v=>p.enabled=v),up,down);
     box.append(line);
    }
   }
  }
  return;
 }
 box.append(button('Import mod folder…',()=>Options.add()));
 for(const [i,p] of state.packs.entries()){
  const line=node('div');line.className='mod';
  const up=button('▲',()=>move(i,-1)),down=button('▼',()=>move(i,1));
  up.disabled=!i;down.disabled=i===state.packs.length-1;
  const remove=button('Remove',()=>{state.packs.splice(i,1);draw();statusText('Save to delete the imported copy. Cancel to undo.');});
  const suffix=p.songs?' ('+p.songs+(p.songs===1?' song)':' songs)'):'';
  line.append(check(p.name+suffix,p.enabled,v=>p.enabled=v),up,down,remove);box.append(line);
 }
}
function importing(active){
 for(const id of ['fields','tabs','bottom','close'])$(id).inert=active;
 if(active){statusText('Importing mod…');return;}
 draw();
}
function ask(message,respond){
 const box=$('confirm');$('question').textContent=message;
 box.returnValue='no';box.onclose=()=>respond(box.returnValue==='yes');
 box.showModal();
}
function reviewMod(count){
 if(!count){Options.confirmSong(true);return;}
 const what=count===1?'This song needs converting.':count+' songs need converting.';
 ask(what+' Prepare compatible song data and videos at next Start? This uses extra storage. The original folder stays unchanged.',yes=>Options.confirmSong(yes));
}
function finishMod(mod){
 if(mod){state.packs.push(mod);state.mods=true;}
 importing(false);
 statusText(mod?'Imported. Press Save to keep the mod.':'Import cancelled.');
}
function profileResult(values,message){
 if(values){
  normalizeRate(values);
  const importDraft=()=>{
   for(const name of Object.keys(state)){
    if(!['driver','packs','mods','modSource','externalModsPath','externalPacks'].includes(name))delete state[name];
   }
   Object.assign(state,values);
   draw();statusText(message);
  };
  const warnings=[];
  if(values.touchMode===1)warnings.push('Enable Tap Play in Customization → Game/Control Config → Arcade Mode.');
  if(warnings.length){ask(warnings.join(' ')+' Load this profile?',yes=>{if(yes)importDraft();});return;}
  importDraft();return;
 }
 statusText(message);
}
function saveFiles(box){
 const list=JSON.parse(Options.saveProfiles());
 if(!list){box.append(node('p','Could not open save profiles. Check available storage.'));return;}
 list.sort((a,b)=>b.date-a.date);
 const row=node('label','Game save');
 row.className='saveProfile';
 const select=node('select');
 select.setAttribute('aria-label','Game save profile');
 for(const p of list){
  select.add(new Option(p.name+' · '+new Date(p.date).toLocaleString(),p.id));
 }
 if(!list.length){select.add(new Option('No saves yet',''));select.disabled=true;}
 row.append(select);
 const send=button('Export save…',()=>Options.saveFile(select.value,false));
 const load=button('Import save…',()=>Options.saveFile(null,false));
 const previous=button('Export previous save…',()=>Options.saveFile(select.value,true));
 send.disabled=!list.length;
 select.onchange=()=>{previous.hidden=!list.some(p=>p.id===select.value&&p.previous);};
 select.onchange();
 box.append(row,send,load,previous);
}
function draw(){
 const box=$('fields');box.replaceChildren();box.scrollTop=0;
 for(const b of $('tabs').children)b.setAttribute('aria-pressed',String(b.textContent===current));
 const info=node('div',{
  Quick:'Changes apply immediately without restarting the game.',
  Graphics:'Future Tone uses skin shading and smaller maps. Extra effects restore legacy lighting. Restart to apply.',
  Color:'Check a value to override it. Uncheck to return control to the game.',
  Effects:'Restart to apply. Missing hair highlights? Try Disable self shadows.',
  FXAA:'These overrides apply when FXAA is active. Select FXAA on the Effects tab.',
  Speed:'Choose 30 FPS for less heat or 60 FPS for smoother motion.',
  Game:'Touch uses handheld mode. Future Tone uses a separate save. Restart to apply.',
  Profiles:'Settings use .mikusettings files. Game progress uses a separate DivaMix+ ZIP for each profile.',
  Mods:'Import one unpacked mod at a time. The first enabled mod wins conflicts.'
 }[current]);info.className='note';box.append(info);
 $('reset').hidden=current==='Mods'||current==='Profiles';
 if(current==='Mods')mods(box);else for(const row of tabs[current])box.append(field(row));
 if(current==='Graphics'){
  const pfDefs=[
   ['postfxSharp','Adaptive Sharpening',0,100],
   ['postfxFilmic','Highlight Roll-Off',0,100],
   ['postfxVibrance','Perceptual Vibrance',-50,50],
   ['postfxContrast','Shadow Depth',-25,25]
  ];
  const pfVal=k=>Number(state[k]||0);
  const pfPresets=[['Off',[0,0,0,0]],['Crisp FT',[35,30,12,6]],['Cinema',[25,55,18,12]]];
  const curVals=pfDefs.map(([k])=>pfVal(k));
  const activePreset=pfPresets.find(([,v])=>v.every((x,i)=>x===curVals[i]));
  const hdr=node('div','Post-FX (Vulkan) — '+(activePreset?activePreset[0]:'Custom'));
  hdr.className='note';
  const prow=node('div');prow.style.display='flex';prow.style.gap='8px';prow.style.flexWrap='wrap';
  for(const [pname,vals] of pfPresets){
   const pb=button(pname,()=>{
    pfDefs.forEach(([k],i)=>{if(vals[i])state[k]=vals[i];else delete state[k];});
    draw();statusText('Post-FX preset: '+pname+'. Save and restart.');
   });
   if(activePreset && activePreset[0]===pname)pb.setAttribute('aria-pressed','true');
   prow.append(pb);
  }
  box.append(hdr,prow);
  for(const [key,label,min,max] of pfDefs){
   const row=node('label',label);
   const wrap=node('span');wrap.className='slider';
   const sl=document.createElement('input');sl.type='range';sl.min=min;sl.max=max;sl.value=pfVal(key);
   const out=node('span',String(pfVal(key)));
   sl.oninput=()=>{const v=Number(sl.value);if(v)state[key]=v;else delete state[key];out.textContent=String(v);};
   wrap.append(sl,out);row.append(wrap);box.append(row);
  }
  const pnote=node('div','Single-pass Vulkan post-processing (0 ms when Off).');
  pnote.className='note';box.append(pnote);
  const afRow=node('label','Anisotropic Filtering');
  const afSel=node('select');
  for(const [val,lbl] of [[0,'Off'],[4,'4x'],[8,'8x'],[16,'16x']])afSel.add(new Option(lbl,String(val)));
  afSel.value=String([4,8,16].includes(Number(state.anisoFilter))?Number(state.anisoFilter):0);
  afSel.onchange=()=>{const v=Number(afSel.value);if(v)state.anisoFilter=v;else delete state.anisoFilter;};
  afRow.append(afSel);box.append(afRow);
  const mbRow=node('label','3D Texture Mip Bias');
  const mbWrap=node('span');mbWrap.className='slider';
  const mbVal=Math.max(-100,Math.min(0,Number(state.mipLodBias||0)));
  const mbSl=document.createElement('input');mbSl.type='range';mbSl.min=-100;mbSl.max=0;mbSl.value=mbVal;
  const mbOut=node('span',(mbVal/100).toFixed(2));
  mbSl.oninput=()=>{const v=Number(mbSl.value);if(v)state.mipLodBias=v;else delete state.mipLodBias;mbOut.textContent=(v/100).toFixed(2);};
  mbWrap.append(mbSl,mbOut);mbRow.append(mbWrap);box.append(mbRow);
 }
 if(current==='Game'||current==='Profiles'){
  const share=button('Share settings…',()=>Options.profile(JSON.stringify(state)));
  const load=button('Import settings…',()=>Options.profile(null));
  share.className+=' share profileButton';load.className+=' profileButton';
  box.append(share,load);
 }
 if(!paused && current==='Game' && typeof Options.rootSharedStatus==='function'){
  let rs={};
  try{rs=JSON.parse(Options.rootSharedStatus()||'{}');}catch(e){}
  if(rs.supported){
   const rnote=node('div',rs.linked
    ?'Shared game data (Root): Linked to '+rs.pack+(rs.mounted?' (mounted)':' (unmounted)')+'. Saves and shader cache stay separate.'
    :'Share game data with original DivaMix+ (Root): Bind-mount the prepared pack from xyz.divamix.meow without copying.');
   rnote.className='note';
   box.append(rnote);
   if(rs.linked){
    box.append(button('Unlink shared game data (Root)',()=>{
     ask('Unmount the shared game data link? Your original DivaMix+ files will not be modified or deleted.',ok=>{
      if(ok){statusText('Unlinking shared game data…');Options.unlinkOriginalData();}
     });
    }));
   }else{
    box.append(button('Link original DivaMix+ data (Root)',()=>{
     ask('Use root access to share the prepared game pack from original DivaMix+ (xyz.divamix.meow) without copying? Saves and shader caches remain separate.',ok=>{
      if(ok){statusText('Linking original DivaMix+ data…');Options.linkOriginalData();}
     });
    }));
   }
  }
 }
 if(current==='Profiles')saveFiles(box);
 if(current==='Speed'){
  box.append(button('720p · 30 FPS cooling preset',()=>{
    Object.assign(state,{fps:30,scale:1000,upscale:-1,oversample:-1,aa:2,noDof:1,shadowMap:512,directPresent:1});
    draw();statusText('720p, 30 FPS target, FXAA, 512px shadows, low latency. Save and restart.');
  }));
  box.append(button(Options.hasDriver()?'Replace driver ZIP…':'Import driver ZIP…',()=>{
    ask('Adreno or MaliSX2. Drivers run native code with access to app data. Only import a ZIP from a source you trust. Replace the stored driver now?',ok=>{if(ok)Options.pickDriver();});
  }));
  box.append(button('Restore lighting defaults',()=>{
    for(const key of ['ftLight','ftFull','noReflections','noShadows','noSelfShadow','shadowMap','reflect','refract','reflectQuality','shadowStrength','sss','tone','exposure','pse','gamma','dim','saturation'])state[key]=-1;
    draw();statusText('Original lighting and color settings restored. Save and restart.');
  }));
 }
 statusText(current==='Profiles'?'Save ZIPs restore their own profile after confirmation.':current==='Mods'?'Custom songs use a separate save. DLL mods are unsupported.':paused && current!=='Effects'?'Save, then resume to see changes.':'Save to keep your selections.');
}
function rootSharedResult(err){
 draw();
 statusText(err?err:'Shared game data updated. Return to Library to refresh.');
}
for(const name of Object.keys(tabs))$('tabs').append(button(name,()=>{current=name;draw();}));
$('reset').onclick=()=>{for(const [key] of tabs[current])delete state[key];draw();};
$('cancel').onclick=$('close').onclick=()=>Options.close();
$('save').onclick=()=>{const error=Options.save(JSON.stringify(state));if(error)statusText(error);else Options.close();};
draw();

document.addEventListener('contextmenu',e=>{
    if(e.target.closest('button,summary,[role="button"],label,img') && !e.target.closest('input,textarea'))e.preventDefault();
});
