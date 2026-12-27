'use strict';
if(!Element.prototype.replaceChildren)Element.prototype.replaceChildren=function(...items){this.textContent='';this.append(...items);};

const SWITCH_NAMES = {
    a:'A', b:'B', x:'X', y:'Y', l:'L', r:'R', zl:'ZL', zr:'ZR',
    minus:'−', plus:'+', ls:'L3', rs:'R3', stick_l:'Left stick',
    stick_r:'Right stick', dpad:'D-pad', menu:'Pause'
};
const PS_NAMES = {a:'○', b:'×', x:'△', y:'□', l:'L1', r:'R1', zl:'L2', zr:'R2'};
const names = {...SWITCH_NAMES};
const byId = id => document.getElementById(id);
const pad = byId('pad');
const selector = byId('which');
const data = JSON.parse(Editor.load(Math.round(innerWidth*devicePixelRatio), Math.round(innerHeight*devicePixelRatio)));
const aspect0 = Math.max(1, innerWidth / Math.max(1, innerHeight));
const fallback = {
    a:[.89,.57,.0895/aspect0,.0895], b:[.82,.65,.0895/aspect0,.0895],
    x:[.82,.48,.0895/aspect0,.0895], y:[.75,.57,.0895/aspect0,.0895],
    l:[.27/aspect0,.37,.168/aspect0,.074], r:[1-.27/aspect0,.37,.168/aspect0,.074],
    zl:[.11/aspect0,.37,.147/aspect0,.074], zr:[1-.11/aspect0,.37,.147/aspect0,.074],
    minus:[.084/aspect0,.26,.063/aspect0,.063], plus:[1-.084/aspect0,.26,.063/aspect0,.063],
    ls:[.40/aspect0,.51,.068/aspect0,.068], rs:[1-.40/aspect0,.51,.068/aspect0,.068],
    stick_l:[.21/aspect0,.58,.242/aspect0,.242], stick_r:[1-.43/aspect0,.76,.221/aspect0,.221],
    dpad:[.43/aspect0,.76,.226/aspect0,.226], menu:[.50,.04,.100/aspect0,.058]
};
if (data.psLayout) Object.assign(names, PS_NAMES);
const buttons = {};
const held = new Map();
const fields = [];
let selected = 'a';
let testing = false;
let drag = null;

function box(id) {
    return data.edits[id] || data.defaults[id] || [...fallback[id], 1];
}

function opacity(id, alpha) {
    const master = data.opacity / 100;
    return alpha * (id === 'menu' ? Math.max(.5, master) : master);
}

function setBox(values) {
    for (let axis = 0; axis < 2; axis++) {
        const half = values[axis + 2] / 2;
        values[axis] = Math.min(1 - half, Math.max(half, values[axis]));
    }
    data.edits[selected] = values;
    draw();
}

function draw() {
    for (const [id, button] of Object.entries(buttons)) {
        const [x,y,w,h,alpha] = box(id);
        const size = Math.min(pad.clientWidth*w, pad.clientHeight*h);
        const label = id === 'menu' ? '☰' : names[id];
        const maxSize = id.startsWith('stick') || id === 'dpad' ? size * .2 : size * .5;
        const font = Math.max(6, Math.min(23, maxSize, pad.clientWidth*w/(id.startsWith('stick') ? 1 : label.length)*1.35));
        Object.assign(button.style, {
            left:(x-w/2)*100+'%', top:(y-h/2)*100+'%', width:100*w+'%', height:100*h+'%',
            opacity:testing ? opacity(id, alpha) : Math.max(id === selected ? .85 : .30, opacity(id,alpha)),
            fontSize:font+'px'
        });
        button.classList.toggle('chosen', !testing && selected === id);
    }
    selector.value = selected;
    const effective = Math.round(100 * opacity(selected, box(selected)[4]));
    byId('status').textContent = 'Drag to move. In-game opacity ' + effective + '%.';
    fields.forEach(({slider,output},index) => {
        const pct = index < 2 ? Math.round(box(selected)[index+2]*1000)/10 : Math.round(box(selected)[index+2]*100);
        slider.value = pct;
        output.textContent = pct+'%';
    });
}

function updateDirection(id, event, origin) {
    const button = buttons[id];
    const rect = button.getBoundingClientRect();
    const stick = id.startsWith('stick');
    const x = 2*(event.clientX - (stick ? origin.x : rect.left+rect.width/2))/rect.width;
    const y = 2*(event.clientY - (stick ? origin.y : rect.top+rect.height/2))/rect.height;
    const length = Math.hypot(x,y);
    if (stick) {
        const knob = button.firstChild;
        let strength = Math.min(1,Math.max(0,(length-.05)/.95));
        if (id === 'stick_r') strength *= .7+.3*strength;
        const travel = length ? (id==='stick_r'?24:21)*strength/length : 0;
        knob.style.left = (50+travel*x)+'%';
        knob.style.top = (50+travel*y)+'%';
    } else if (id === 'dpad') {
        const directions = [-y,y,-x,x];
        Array.from(button.children).forEach((arrow,i) => {
            arrow.classList.toggle('active', length>.25 && directions[i]>length*Math.sin(Math.PI/8));
        });
    }
}

function release(pointer) {
    const current = held.get(pointer);
    held.delete(pointer);
    if (drag && drag.pointer === pointer) drag = null;
    if (!current || [...held.values()].some(touch => touch.id === current.id)) return;
    const button = buttons[current.id];
    button.classList.remove('held');
    for (const part of button.children) {
        part.classList.remove('active');
        if (part.classList.contains('knob')) part.style.cssText = '';
    }
}

// Use the runtime atlas, including its transparent margins and pressed states.
const device=innerWidth/innerHeight>=1.9?'phone':'tablet';
const rows=layout=>Editor.theme(layout).trim().split('\n').map(line=>line.split('\t'));
const atlas=rows(false);
const design=atlas.find(r=>r[0]==='layout' && r[1]===device);
const sizes=rows(true).filter(r=>r[0]===device);
const sheet=new Image();
let sheetFailed=false;
function sheetUrl(){return 'overlay/'+device+(data.psLayout&&!sheetFailed?'_ps':'')+'.png';}
function skinControl(id,button){
    if(data.psLayout && sheetFailed && ['a','b','x','y','l','r','zl','zr'].includes(id)){
        button.classList.add(id.length===1&&'abxy'.includes(id)?'ps-face':'ps-shoulder');
        if('abxy'.includes(id))button.classList.add('ps-'+id);
        return;
    }
    const bounds=sizes.find(r=>r[1]===id);
    if(!bounds || !design || !sheet.naturalWidth)return;
    const w=Number(bounds[6])*Number(design[3]),h=Number(bounds[7])*Number(design[3]);
    const scale=Number(design[5]);
    const directions=['up','down','left','right'];
    const frames=atlas.filter(r=>r[0]==='sprite' && r[1]===device && r[2]===id);
    if(!frames.length)return;
    button.classList.add('themed');
    if(!button.children.length)button.textContent='';
    const url=sheetUrl();
    for(const [, , ,part,state,x,y,sw,sh,dx,dy] of frames){
        const knob=state==='knob';
        const target=knob?button.firstChild:id==='dpad'?button.children[directions.indexOf(part)]:button;
        if(!target)continue;
        if(target!==button && !target.childElementCount)target.textContent='';
        const sprite=document.createElement('i');
        sprite.className='sprite '+(knob?'cap':state);
        const tw=sw/scale,th=sh/scale;
        Object.assign(sprite.style,{
            width:100*tw/w+'%',height:100*th/h+'%',
            left:50+100*Number(dx)/w+'%',top:50+100*Number(dy)/h+'%',
            backgroundImage:'url("'+url+'")',
            backgroundSize:(100*sheet.naturalWidth/sw)+'% '+(100*sheet.naturalHeight/sh)+'%',
            backgroundPosition:(100*x/(sheet.naturalWidth-sw))+'% '+(100*y/(sheet.naturalHeight-sh))+'%'
        });
        target.append(sprite);
    }
}
sheet.onload=()=>{applyLayoutLabels();};
sheet.onerror=()=>{if(data.psLayout&&!sheetFailed){sheetFailed=true;sheet.src=sheetUrl();}};
sheet.src=sheetUrl();

function makeControl(id,label) {
    const button = document.createElement('button');
    button.className = 'control';
    button.setAttribute('aria-label',label);
    if (id.startsWith('stick')) {
        button.classList.add('stick');
        const knob = document.createElement('span');
        knob.className = 'knob';
        knob.textContent = id === 'stick_l' ? 'L' : 'R';
        button.append(knob);
    } else if (id === 'dpad') {
        button.classList.add('dpad');
        for (const arrow of ['▲','▼','◀','▶']) {
            const direction = document.createElement('span');
            direction.textContent = arrow;
            button.append(direction);
        }
    } else {
        button.textContent = id === 'menu' ? '☰' : label;
        if (['a','b','x','y','plus','minus','ls','rs'].includes(id)) button.classList.add('round');
    }
    selector.add(new Option(label,id));
    pad.append(button);
    buttons[id] = button;
    button.onpointerdown = event => {
        event.preventDefault();
        button.setPointerCapture(event.pointerId);
        if (testing) {
            const origin = {id,x:event.clientX,y:event.clientY};
            held.set(event.pointerId,origin);
            button.classList.add('held');
            updateDirection(id,event,origin);
        } else if (!drag) {
            selected = id;
            drag = {pointer:event.pointerId,x:event.clientX,y:event.clientY,initial:[...box(id)]};
            draw();
        }
    };
    button.onpointermove = event => {
        if (testing) {
            const origin = held.get(event.pointerId);
            if (origin) updateDirection(id,event,origin);
            return;
        }
        if (!drag || drag.pointer !== event.pointerId) return;
        const next = [...drag.initial];
        next[0] += (event.clientX-drag.x)/pad.clientWidth;
        next[1] += (event.clientY-drag.y)/pad.clientHeight;
        setBox(next);
    };
    button.onlostpointercapture = event => release(event.pointerId);
}

function makeSetting(label,index) {
    const row = document.createElement('div');
    row.className = 'setting';
    const title = document.createElement('label');
    const slider = document.createElement('input');
    const output = document.createElement('output');
    const track = document.createElement('div');
    title.textContent = label;
    title.htmlFor = slider.id = label.toLowerCase();
    track.className = 'track';
    slider.type = 'range';
    slider.min = index === 4 ? 0 : 1;
    slider.max = 100;
    slider.step = index === 4 ? 1 : 0.1;
    slider.oninput = () => {
        const values = [...box(selected)];
        values[index] = Number(slider.value)/100;
        setBox(values);
    };
    function step(delta) {
        const button = document.createElement('button');
        button.textContent = delta < 0 ? '−' : '+';
        button.setAttribute('aria-label',(delta<0?'Decrease ':'Increase ')+label.toLowerCase());
        button.onclick = () => {
            slider.value = Number(slider.value)+delta;
            slider.oninput();
        };
        return button;
    }
    track.append(step(-1),slider,step(1));
    row.append(title,output,track);
    byId('sliders').append(row);
    fields.push({slider,output});
}

function fit() {
    const workspace = byId('workspace');
    const aspect = innerWidth/innerHeight;
    const width = Math.min(workspace.clientWidth-8,(workspace.clientHeight-8)*aspect);
    pad.style.width = width+'px';
    pad.style.height = width/aspect+'px';
    draw();
}

function profileResult(values,message){
    if(values){
        data.edits=values;
        draw();
    }
    byId('status').textContent=message;
}
byId('shareControls').onclick=()=>Editor.profile(JSON.stringify(data.edits));
byId('loadControls').onclick=()=>Editor.profile(null);

function testMode(active) {
    for (const pointer of held.keys()) release(pointer);
    drag = null;
    testing = active;
    document.body.classList.toggle('testing',active);
    byId('exitTest').hidden = !active;
    fit();
}

function applyLayoutLabels() {
    Object.assign(names, SWITCH_NAMES);
    if (data.psLayout) Object.assign(names, PS_NAMES);
    byId('togglePs').textContent = data.psLayout ? 'Layout: PlayStation' : 'Layout: Switch';
    for (let i = 0; i < selector.options.length; i++) {
        const id = selector.options[i].value;
        selector.options[i].textContent = names[id];
    }
    for (const [id, button] of Object.entries(buttons)) {
        button.classList.remove('themed', 'ps-face', 'ps-shoulder', 'ps-a', 'ps-b', 'ps-x', 'ps-y');
        button.querySelectorAll('.sprite').forEach(s => s.remove());
        if (!id.startsWith('stick') && id !== 'dpad') {
            button.textContent = id === 'menu' ? '☰' : names[id];
        }
        button.setAttribute('aria-label', names[id]);
        skinControl(id, button);
    }
}

for (const [id,label] of Object.entries(names)) makeControl(id,label);
['Width','Height','Opacity'].forEach((label,i) => makeSetting(label,i+2));
applyLayoutLabels();
selector.onchange = () => { selected = selector.value; draw(); };
byId('reset').onclick = () => { delete data.edits[selected]; draw(); };
byId('resetAll').onclick = () => {
    data.edits = {};
    const fresh = JSON.parse(Editor.load(Math.round(innerWidth*devicePixelRatio), Math.round(innerHeight*devicePixelRatio)));
    data.defaults = fresh.defaults || data.defaults;
    draw();
    byId('status').textContent = 'All controls reset to responsive defaults.';
};
byId('togglePs').onclick = () => {
    data.psLayout = !data.psLayout;
    sheetFailed = false;
    if (Editor.setPsLayout) Editor.setPsLayout(data.psLayout);
    const prevOnload = sheet.onload;
    sheet.onload = () => {
        sheet.onload = prevOnload;
        applyLayoutLabels();
        draw();
    };
    sheet.src = sheetUrl();
    byId('status').textContent = data.psLayout ? 'PlayStation layout active.' : 'Switch layout active.';
};
byId('close').onclick = byId('cancel').onclick = () => Editor.close();
byId('save').onclick = () => {
    if (!Editor.save(JSON.stringify(data.edits))) byId('status').textContent = 'Could not save this layout.';
};
byId('test').onclick = () => testMode(true);
byId('exitTest').onclick = () => testMode(false);
addEventListener('resize',fit);
fit();

document.addEventListener('contextmenu',e=>{
    if(e.target.closest('button,summary,[role="button"],label,img') && !e.target.closest('input,textarea'))e.preventDefault();
});
