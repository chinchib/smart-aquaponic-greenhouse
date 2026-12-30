#!/usr/bin/env python3
"""
Smart Aquaponics Greenhouse - control panel (its own window)

Take manual control of the greenhouse. Switch Manual on for a value and the dashboard shows
and reacts to it (states, heater, pumps, fan, window, alerts), with or without SimulIDE. Switch
it off and the sensor / potentiometer is back in charge. Values stay until you release them.

    this window -> dashboard.py  (always)
                -> hub Mega -> zone Arduino  (as well, when the SimulIDE link is up)

Run order:  SimulIDE (play)  ->  python dashboard.py --port COM11  ->  python control_panel.py
No SimulIDE?  python dashboard.py --demo   ->   python control_panel.py

Needs only Python. The window opens in Edge or Chrome app mode (no tabs, no address bar).
This panel listens on 127.0.0.1 only, so phones on the WiFi cannot reach it.
"""
import argparse, json, os, shutil, subprocess, threading, time, webbrowser
import urllib.request, urllib.error
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

DASH = "http://localhost:8000"


PAGE = r"""<!doctype html>
<html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Greenhouse Control Panel</title>
<link rel="icon" href="data:image/svg+xml,%3Csvg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 100 100'%3E%3Ctext y='.9em' font-size='90'%3E%F0%9F%8E%9B%EF%B8%8F%3C/text%3E%3C/svg%3E">
<style>
:root{
 --bg1:#e6f3ec;--bg2:#f8f6ee;--card:rgba(255,255,255,.84);--text:#13261c;--mute:#5b6f64;--line:rgba(19,38,28,.10);
 --ok:#1f9d6b;--warn:#e29a12;--crit:#df4b4b;--off:#8a948e;--shadow:0 12px 34px rgba(20,70,45,.13);
 --track:rgba(19,38,28,.13);--chip:rgba(19,38,28,.05);--term:#10231a;--termtxt:#bfeed5;
}
@media (prefers-color-scheme:dark){:root{
 --bg1:#0b1812;--bg2:#101b19;--card:rgba(22,37,30,.82);--text:#e8f3ec;--mute:#93a99b;--line:rgba(255,255,255,.09);
 --shadow:0 12px 34px rgba(0,0,0,.5);--track:rgba(255,255,255,.16);--chip:rgba(255,255,255,.06);--term:#08130e}}
*{box-sizing:border-box}
html,body{margin:0}
body{min-height:100vh;color:var(--text);font:15px/1.45 system-ui,-apple-system,"Segoe UI",Roboto,sans-serif;
 background:radial-gradient(1100px 560px at 8% -10%,rgba(31,157,107,.18),transparent 60%),
 radial-gradient(900px 500px at 100% 0,rgba(62,150,200,.16),transparent 55%),linear-gradient(160deg,var(--bg1),var(--bg2));background-attachment:fixed;
 user-select:none;-webkit-user-select:none}
.wrap{max-width:1240px;margin:0 auto;padding:18px 18px 40px}
.hero{display:flex;flex-wrap:wrap;align-items:center;justify-content:space-between;gap:14px;margin:4px 2px 18px}
.brand{display:flex;align-items:center;gap:14px}
.logo{width:52px;height:52px;border-radius:16px;background:linear-gradient(135deg,#7a5af0,#1a8fb0);display:grid;place-items:center;box-shadow:var(--shadow)}
h1{font-size:clamp(20px,3.2vw,29px);line-height:1.1;margin:0;letter-spacing:-.02em}
.sub{color:var(--mute);font-size:13px;margin-top:3px}
.actions{display:flex;gap:10px;align-items:center;flex-wrap:wrap}
.pill{display:inline-flex;align-items:center;gap:8px;font-weight:600;font-size:13px;padding:8px 14px;border-radius:99px;background:var(--card);border:1px solid var(--line);box-shadow:var(--shadow)}
.dot{width:9px;height:9px;border-radius:50%;background:var(--off)}
.pill.on .dot{background:var(--ok);box-shadow:0 0 0 4px rgba(31,157,107,.22);animation:pulse 2s infinite}
.pill.amber .dot{background:var(--warn)}.pill.red .dot{background:var(--crit)}
@keyframes pulse{50%{box-shadow:0 0 0 7px rgba(31,157,107,0)}}
.btn{font:inherit;font-weight:700;font-size:13px;border:0;border-radius:99px;padding:9px 16px;cursor:pointer;transition:transform .12s,box-shadow .2s,background .2s}
.btn:active{transform:scale(.96)}
.btn.danger{background:var(--crit);color:#fff;box-shadow:0 6px 16px rgba(223,75,75,.32)}
.btn.danger:hover{box-shadow:0 8px 22px rgba(223,75,75,.45)}
.btn.ghost{background:var(--chip);color:var(--text)}
.btn.ghost:hover{background:var(--line)}
.help{background:var(--card);border:1px solid var(--line);border-left:6px solid var(--warn);border-radius:16px;padding:14px 20px 12px;margin:0 0 18px;box-shadow:var(--shadow)}
.help[hidden]{display:none}
.help b.t{font-size:15px}
.help ol{margin:8px 0 2px 18px;padding:0}
.help li{margin:6px 0;font-size:13.5px}
.help code{background:var(--chip);padding:1px 6px;border-radius:6px;font:12.5px ui-monospace,Consolas,monospace}
.zones{display:grid;grid-template-columns:repeat(auto-fit,minmax(330px,1fr));gap:18px}
.zone{--accent:#1a8fb0;position:relative;background:var(--card);backdrop-filter:blur(10px);-webkit-backdrop-filter:blur(10px);border:1px solid var(--line);border-radius:22px;box-shadow:var(--shadow);overflow:hidden;padding:0 0 10px}
.zone::before{content:"";position:absolute;left:0;right:0;top:0;height:5px;background:var(--accent)}
.zhead{display:flex;align-items:center;gap:12px;padding:20px 18px 6px}
.zicon{width:42px;height:42px;border-radius:14px;background:color-mix(in srgb,var(--accent) 16%,transparent);display:grid;place-items:center;font-size:22px}
.ztitle{flex:1}
.ztitle b{font-size:17px;letter-spacing:-.01em;display:block}
.ztitle small{color:var(--mute);font-size:12px}
.badge{font-size:11.5px;font-weight:800;letter-spacing:.05em;color:#fff;padding:4px 11px;border-radius:99px;background:var(--off)}
.badge.OK{background:var(--ok)}.badge.WARN{background:var(--warn)}.badge.CRIT{background:var(--crit)}
.zrel{font:inherit;font-size:12px;font-weight:700;color:var(--accent);background:transparent;border:1px solid color-mix(in srgb,var(--accent) 40%,transparent);border-radius:99px;padding:4px 11px;cursor:pointer}
.zrel:hover{background:color-mix(in srgb,var(--accent) 12%,transparent)}
.rows{padding:4px 18px 4px}
.row{padding:14px 0 12px;border-top:1px solid var(--line)}
.row:first-child{border-top:0}
.rtop{display:flex;align-items:baseline;justify-content:space-between;gap:10px}
.rlabel{font-weight:650;font-size:14px}
.rval{font-size:26px;font-weight:800;letter-spacing:-.02em;color:var(--accent);font-variant-numeric:tabular-nums}
.rval em{font-style:normal;font-size:14px;font-weight:600;color:var(--mute);margin-left:3px}
.track{position:relative;margin:8px 0 6px}
.slider{--f:.5;-webkit-appearance:none;appearance:none;display:block;width:100%;height:10px;margin:0;border-radius:99px;outline:none;cursor:pointer;
 background:linear-gradient(90deg,var(--accent) calc(12px + var(--f)*(100% - 24px)),var(--track) calc(12px + var(--f)*(100% - 24px)));transition:opacity .25s,filter .25s}
.slider::-webkit-slider-thumb{-webkit-appearance:none;width:24px;height:24px;border-radius:50%;background:#fff;border:4px solid var(--accent);box-shadow:0 3px 10px rgba(0,0,0,.28);transition:transform .15s}
.slider:active::-webkit-slider-thumb{transform:scale(1.18)}
.slider::-moz-range-thumb{width:16px;height:16px;border-radius:50%;background:#fff;border:4px solid var(--accent);box-shadow:0 3px 10px rgba(0,0,0,.28)}
.slider::-moz-range-track{background:transparent}
.mark{position:absolute;top:-7px;width:2px;height:24px;margin-left:-1px;border-radius:2px;background:var(--text);opacity:.4;pointer-events:none;left:calc(12px + var(--m,0) * (100% - 24px));transition:left .5s;display:none}
.row.manual .mark{display:block}
.row.auto .slider{filter:saturate(.3);opacity:.75}
.rbot{display:flex;align-items:center;justify-content:space-between;gap:10px;min-height:26px}
.tag{font-size:10.5px;font-weight:800;letter-spacing:.06em;padding:3px 9px;border-radius:99px;background:var(--chip);color:var(--mute)}
.row.manual .tag{background:var(--accent);color:#fff}
.meas{font-size:12px;color:var(--mute);font-variant-numeric:tabular-nums}
.switch{display:inline-flex;align-items:center;gap:9px;cursor:pointer;font-size:12.5px;font-weight:650;color:var(--mute)}
.switch input{position:absolute;opacity:0;pointer-events:none}
.switch .k{width:40px;height:23px;border-radius:99px;background:var(--track);position:relative;transition:background .2s;flex:none}
.switch .k::after{content:"";position:absolute;left:3px;top:3px;width:17px;height:17px;border-radius:50%;background:#fff;box-shadow:0 2px 5px rgba(0,0,0,.3);transition:transform .2s}
.switch input:checked + .k{background:var(--accent)}
.switch input:checked + .k::after{transform:translateX(17px)}
.switch input:focus-visible + .k{outline:2px solid var(--accent);outline-offset:2px}
.swrow{display:flex;align-items:center;justify-content:space-between;gap:12px}
.swrow .rlabel small{display:block;font-weight:400;color:var(--mute);font-size:12px}
.note{font-size:11.5px;color:var(--mute)}
.section{margin-top:26px}
.section h2{font-size:15px;margin:0 0 4px;letter-spacing:-.01em}
.section p{margin:0 0 12px;color:var(--mute);font-size:13px}
.scn{display:grid;grid-template-columns:repeat(auto-fill,minmax(190px,1fr));gap:12px}
.s{font:inherit;text-align:left;color:var(--text);background:var(--card);border:1px solid var(--line);border-radius:16px;padding:13px 14px;cursor:pointer;box-shadow:var(--shadow);transition:transform .14s,border-color .2s;display:flex;gap:11px;align-items:flex-start}
.s:hover{transform:translateY(-2px);border-color:var(--accent,#7a5af0)}
.s:active{transform:scale(.97)}
.s .ic{font-size:24px;line-height:1}
.s b{display:block;font-size:14px}
.s span{display:block;font-size:12px;color:var(--mute);margin-top:2px}
.term{margin-top:26px;background:var(--term);border-radius:18px;box-shadow:var(--shadow);overflow:hidden}
.term header{display:flex;align-items:center;gap:8px;padding:10px 14px;color:#8fb7a2;font-size:12px;font-weight:700;letter-spacing:.06em;border-bottom:1px solid rgba(255,255,255,.07)}
.term header i{width:10px;height:10px;border-radius:50%;background:#ff6159}.term header i:nth-child(2){background:#ffbd2e}.term header i:nth-child(3){background:#28c941}
.term pre{margin:0;padding:12px 16px;height:132px;overflow:auto;font:12.5px/1.6 ui-monospace,Consolas,"Cascadia Mono",monospace;color:var(--termtxt);user-select:text;-webkit-user-select:text}
.term .err{color:#ff8e8e}.term .t{color:#6f9a85}
.toast{position:fixed;left:50%;bottom:26px;transform:translate(-50%,30px);opacity:0;background:#13261c;color:#fff;padding:11px 18px;border-radius:14px;font-weight:600;font-size:13.5px;box-shadow:0 12px 30px rgba(0,0,0,.35);transition:.3s;pointer-events:none;z-index:9}
.toast.show{opacity:1;transform:translate(-50%,0)}.toast.bad{background:var(--crit)}
@media (prefers-reduced-motion:reduce){*{animation:none!important;transition:none!important}}
</style></head><body>
<div class="wrap">
 <div class="hero">
  <div class="brand">
   <div class="logo"><svg width="30" height="30" viewBox="0 0 24 24" fill="none" stroke="#fff" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"><line x1="4" y1="21" x2="4" y2="14"/><line x1="4" y1="10" x2="4" y2="3"/><line x1="12" y1="21" x2="12" y2="12"/><line x1="12" y1="8" x2="12" y2="3"/><line x1="20" y1="21" x2="20" y2="16"/><line x1="20" y1="12" x2="20" y2="3"/><line x1="1" y1="14" x2="7" y2="14"/><line x1="9" y1="8" x2="15" y2="8"/><line x1="17" y1="16" x2="23" y2="16"/></svg></div>
   <div><h1>Control panel</h1><div class="sub">Manual inputs for the greenhouse simulation</div></div>
  </div>
  <div class="actions">
   <div class="pill" id="conn"><span class="dot"></span><span id="connTxt">Connecting...</span></div>
   <button class="btn danger" id="relAll">Release everything</button>
  </div>
 </div>

 <div class="help" id="help" hidden>
  <b class="t">SimulIDE is not sending data</b>
  <div class="note">Manual values still control the dashboard. To bring the simulation back in, check these in order: each step proves one link of Mega &rarr; Serial Port component &rarr; SerialLoom &rarr; dashboard.py.</div>
  <ol>
   <li>SimulIDE must be <b>running</b>: the status says <b>Running</b>, not Paused or Stopped.</li>
   <li>Open the <b>Serial Port component</b> window. Its <b>Input</b> pane should fill with <code>FISH,...</code> lines. If it is empty, the Mega's <b>TX0 (pin 1)</b> must be wired to the component's <b>Rx</b>, and the hub firmware must be loaded.</li>
   <li>On the component, the button must read <b>Close</b>, which means COM10 is open at 9600 baud. If it still says Open, click it.</li>
   <li>In <b>SerialLoom</b>, the COM10 &harr; COM11 bridge must be <b>running</b>. Its traffic monitor should show the lines going through.</li>
   <li>The <code>dashboard.py</code> window must say <code>[serial] connected to COM11</code>, and no other program may hold COM11.</li>
  </ol>
 </div>
 <div class="zones" id="zones"></div>

 <div class="section">
  <h2>Scenarios</h2>
  <p>One click sets the values for a situation, then watch the hub react on the dashboard.</p>
  <div class="scn" id="scn"></div>
 </div>

 <div class="term"><header><i></i><i></i><i></i>&nbsp; COMMANDS SENT TO THE HUB</header><pre id="log"></pre></div>
</div>
<div class="toast" id="toast"></div>

<script>
const ZONES=[
 {id:"FISH",title:"Fish tank",sub:"Water quality and circulation",accent:"#1a8fb0",icon:"\u{1F41F}",rows:[
  {k:"temp",label:"Water temperature",unit:"\u00b0C",min:10,max:40,step:.1,kind:"slider"},
  {k:"lvl",label:"Water level",unit:"%",min:0,max:100,step:1,kind:"slider"},
  {k:"turb",label:"Turbidity",unit:"",min:0,max:100,step:1,kind:"slider"},
  {k:"ph",label:"pH",unit:"",min:0,max:14,step:.1,kind:"slider"},
  {k:"fault",label:"Simulate pump failure",sub:"Replaces the fault switch while it is on",kind:"switch"}]},
 {id:"PLANT",title:"Plant bed",sub:"Soil, light and irrigation",accent:"#2e9b5b",icon:"\u{1F331}",rows:[
  {k:"soil",label:"Soil moisture",unit:"%",min:0,max:100,step:1,kind:"slider"},
  {k:"ph",label:"Soil pH",unit:"",min:0,max:14,step:.1,kind:"slider"},
  {k:"light",label:"Light",unit:"%",min:0,max:100,step:1,kind:"slider"}]},
 {id:"CLIM",title:"Climate",sub:"Air, ventilation and window",accent:"#d98a14",icon:"\u{1F321}\uFE0F",rows:[
  {k:"temp",label:"Air temperature",unit:"\u00b0C",min:10,max:40,step:.1,kind:"slider"},
  {k:"hum",label:"Humidity",unit:"%",min:0,max:100,step:1,kind:"slider"}]}
];
const NORMAL={FISH:{temp:26,lvl:70,turb:20,ph:7,fault:0},PLANT:{soil:55,ph:6.5,light:60},CLIM:{temp:25,hum:55}};
const SCEN=[
 {ic:"\u2705",n:"All normal",d:"Hold every value in its OK range",v:NORMAL,c:"#1f9d6b"},
 {ic:"\u{1F4A7}",n:"Dirty water",d:"Turbidity 60: the pump starts",v:{FISH:{turb:60}},c:"#1a8fb0"},
 {ic:"\u{1F6B0}",n:"Change the water",d:"Turbidity 85: alert + CRIT",v:{FISH:{turb:85}},c:"#1a8fb0"},
 {ic:"\u{1F4C9}",n:"Tank low",d:"Level 12 %: irrigation blocked",v:{FISH:{lvl:12}},c:"#1a8fb0"},
 {ic:"\u{1F9CA}",n:"Cold water",d:"18 \u00b0C: the heater turns on",v:{FISH:{temp:18}},c:"#1a8fb0"},
 {ic:"\u2699\uFE0F",n:"Pump failure",d:"Fault switch on: pump off, CRIT",v:{FISH:{fault:1}},c:"#df4b4b"},
 {ic:"\u{1F3DC}\uFE0F",n:"Dry soil",d:"Soil 20 %: irrigation runs",v:{PLANT:{soil:20}},c:"#2e9b5b"},
 {ic:"\u{1F311}",n:"Dark greenhouse",d:"Light 10 %: grow lamp on",v:{PLANT:{light:10}},c:"#2e9b5b"},
 {ic:"\u2600\uFE0F",n:"Hot day",d:"29 \u00b0C: fan on, window opens",v:{CLIM:{temp:29}},c:"#d98a14"},
 {ic:"\u{1F525}",n:"Heat wave",d:"34 \u00b0C: critical alert",v:{CLIM:{temp:34}},c:"#d98a14"}
];
const $=s=>document.querySelector(s);
const R={};           // "FISH.temp" -> {z,r,manual,value,measured,dragging,el:{}}
const fmt=(v,st)=>st<1?Number(v).toFixed(1):String(Math.round(v));
const clamp=(v,a,b)=>Math.max(a,Math.min(b,v));

function build(){
 const host=$("#zones");
 ZONES.forEach(z=>{
  const card=document.createElement("section");card.className="zone";card.style.setProperty("--accent",z.accent);
  card.innerHTML='<div class="zhead"><div class="zicon">'+z.icon+'</div><div class="ztitle"><b>'+z.title+'</b><small>'+z.sub+'</small></div><span class="badge" id="b_'+z.id+'">OFFLINE</span><button class="zrel" data-z="'+z.id+'">Release</button></div><div class="rows"></div>';
  const rows=card.querySelector(".rows");
  z.rows.forEach(r=>{
   const id=z.id+"."+r.k,row=document.createElement("div");
   const o=R[id]={z:z.id,r:r,manual:false,value:null,measured:null,dragging:false,lock:0,el:{},row:row};
   if(r.kind==="switch"){
    row.className="row auto";
    row.innerHTML='<div class="swrow"><div class="rlabel">'+r.label+'<small>'+r.sub+'</small></div><label class="switch"><input type="checkbox"><span class="k"></span></label></div><div class="rbot" style="margin-top:6px"><span class="meas" id="m_'+id+'"></span></div>';
    o.el.cb=row.querySelector("input");o.el.meas=row.querySelector(".meas");
    o.el.cb.addEventListener("change",()=>{o.lock=performance.now()+5000;o.manual=o.el.cb.checked;send(z.id,r.k,o.manual?1:"auto",true);paint(id);});
   }else{
    row.className="row auto";
    row.innerHTML='<div class="rtop"><span class="rlabel">'+r.label+'</span><span class="rval"><span class="num">--</span><em>'+r.unit+'</em></span></div>'
     +'<div class="track"><input class="slider" type="range" min="'+r.min+'" max="'+r.max+'" step="'+r.step+'"><div class="mark"></div></div>'
     +'<div class="rbot">'+(r.kind==="slider"?'<label class="switch"><input type="checkbox"><span class="k"></span><span>Manual</span></label>':'<span class="note">'+r.note+'</span>')+'<span class="tag">FROM SENSOR</span><span class="meas"></span></div>';
    o.el.num=row.querySelector(".num");o.el.sl=row.querySelector(".slider");o.el.mark=row.querySelector(".mark");
    o.el.tag=row.querySelector(".tag");o.el.meas=row.querySelector(".meas");o.el.cb=row.querySelector("input[type=checkbox]");
    o.el.sl.addEventListener("pointerdown",()=>{o.dragging=true;});
    window.addEventListener("pointerup",()=>{o.dragging=false;});
    o.el.sl.addEventListener("input",()=>{
     o.value=parseFloat(o.el.sl.value);o.lock=performance.now()+5000;
     if(r.kind==="slider"&&!o.manual){o.manual=true;if(o.el.cb)o.el.cb.checked=true;}
     paint(id);send(z.id,r.k,Math.round(o.value*10)/10,false);
    });
    if(o.el.cb)o.el.cb.addEventListener("change",()=>{
     o.lock=performance.now()+5000;o.manual=o.el.cb.checked;
     if(o.manual){if(o.value===null)o.value=o.measured!==null?o.measured:r.min;send(z.id,r.k,Math.round(o.value*10)/10,true);}
     else send(z.id,r.k,"auto",true);
     paint(id);
    });
   }
   rows.appendChild(row);
  });
  host.appendChild(card);
 });
 document.querySelectorAll(".zrel").forEach(b=>b.addEventListener("click",()=>releaseZone(b.dataset.z)));
 $("#relAll").addEventListener("click",()=>{ZONES.forEach(z=>releaseZone(z.id,true));toast("Everything is back on the potentiometers");});
 const sc=$("#scn");
 SCEN.forEach(s=>{
  const b=document.createElement("button");b.className="s";b.style.setProperty("--accent",s.c);
  b.innerHTML='<span class="ic">'+s.ic+'</span><div><b>'+s.n+'</b><span>'+s.d+'</span></div>';
  b.addEventListener("click",()=>scenario(s));sc.appendChild(b);
 });
}

function paint(id){
 const o=R[id],r=o.r;
 if(r.kind==="switch"){o.el.cb.checked=o.manual;o.row.className="row "+(o.manual?"manual":"auto");return;}
 const v=o.value===null?(o.measured!==null?o.measured:r.min):o.value;
 o.el.num.textContent=fmt(v,r.step);
 o.el.sl.value=v;
 o.el.sl.style.setProperty("--f",clamp((v-r.min)/(r.max-r.min),0,1));
 if(o.measured!==null)o.el.mark.style.setProperty("--m",clamp((o.measured-r.min)/(r.max-r.min),0,1));
 o.row.className="row "+(o.manual?"manual":"auto");
 o.el.tag.textContent=o.manual?"MANUAL":(r.kind==="once"?"LIVE":"FROM SENSOR");
 if(r.kind==="once"){o.row.className="row auto";}
 o.el.meas.textContent=o.measured!==null?"sensor reads "+fmt(o.measured,r.step):"no sensor data";
 if(o.el.cb)o.el.cb.checked=o.manual;
}

/* ---------- sending ---------- */
const pend={};
function send(z,k,v,now){
 const id=z+"."+k;clearTimeout(pend[id]);
 const go=()=>post({zone:z,fields:{[k]:v}});
 if(now)go();else pend[id]=setTimeout(go,150);
}
function log(txt,bad){
 const pre=$("#log"),d=document.createElement("div");
 d.innerHTML='<span class="t">'+new Date().toLocaleTimeString()+'</span>  '+(bad?'<span class="err">':'<span>')+txt.replace(/[&<>]/g,c=>({"&":"&amp;","<":"&lt;",">":"&gt;"}[c]))+'</span>';
 pre.appendChild(d);while(pre.childNodes.length>150)pre.removeChild(pre.firstChild);pre.scrollTop=pre.scrollHeight;
}
let toastT;
function toast(msg,bad){const t=$("#toast");t.textContent=msg;t.className="toast show"+(bad?" bad":"");clearTimeout(toastT);toastT=setTimeout(()=>{t.className="toast"+(bad?" bad":"");},2600);}
const waiting={},seen={};let firstPoll=true,HW=false;
async function post(payload){
 const ctl=new AbortController(),to=setTimeout(()=>ctl.abort(),4000);
 try{
  const r=await fetch("/api/sim",{method:"POST",headers:{"Content-Type":"application/json"},body:JSON.stringify(payload),signal:ctl.signal});
  const j=await r.json();
  if(j.ok){log("sent    "+j.line+(j.hardware?"":"   (dashboard only, SimulIDE link is down)"));if(j.hardware&&HW)waiting[payload.zone]={t:Date.now()/1000,hub:false};}
  else{log("ERROR   "+(j.error||"failed"),true);toast(j.error||"The hub did not accept that",true);}
 }catch(e){
  if(e&&e.name==="AbortError"){log("ERROR   dashboard.py did not answer within 4 s",true);toast("dashboard.py is not answering",true);}
  else{log("ERROR   control server not reachable",true);toast("Control server not reachable",true);}
 }finally{clearTimeout(to);}
}
function releaseZone(zid,quiet){
 ZONES.filter(z=>z.id===zid)[0].rows.forEach(r=>{const o=R[zid+"."+r.k];o.manual=false;o.lock=performance.now()+5000;paint(zid+"."+r.k);});
 post({zone:zid,off:true});
 if(!quiet)toast("Back to the sensors: "+ZONES.filter(z=>z.id===zid)[0].title);
}
function scenario(s){
 for(const zid in s.v){
  const fields={};
  for(const k in s.v[zid]){
   const o=R[zid+"."+k],v=s.v[zid][k];o.lock=performance.now()+5000;
   if(o.r.kind==="switch"){o.manual=!!v;fields[k]=v?1:"auto";}
   else{o.value=v;if(o.r.kind==="slider")o.manual=true;fields[k]=v;}
   paint(zid+"."+k);
  }
  post({zone:zid,fields:fields});
 }
 toast("Scenario: "+s.n);
}

/* ---------- live readings from the hub ---------- */
async function poll(){
 const pill=$("#conn"),txt=$("#connTxt");
 try{
  const r=await fetch("/api/data",{cache:"no-store"});
  if(!r.ok)throw new Error("down");
  const d=await r.json(),now=Date.now()/1000,ovs=d.overrides||{},real=d.real||{};
  const live=d.mode==="demo"||!!d.hw_ok;HW=live;
  if(d.mode==="demo"){pill.className="pill on";txt.textContent="Connected (demo mode)";}
  else if(live){pill.className="pill on";txt.textContent="Connected to the hub";}
  else{pill.className="pill amber";txt.textContent="Controlling the dashboard (SimulIDE link is down)";}
  $("#help").hidden=live;
  (d.acks||[]).slice().reverse().forEach(a=>{
   const key=a.ts+a.zone+a.msg;if(seen[key])return;seen[key]=1;
   if(!firstPoll)log("ack     "+a.zone+" received: "+a.msg);
   if(waiting[a.zone]&&a.ts>=waiting[a.zone].t-2)delete waiting[a.zone];
  });
  (d.hubacks||[]).slice().reverse().forEach(h=>{
   const key="h"+h.ts+h.zone;if(seen[key])return;seen[key]=1;
   if(waiting[h.zone]&&h.ts>=waiting[h.zone].t-2){waiting[h.zone].hub=true;if(!firstPoll)log("hub     got the command for "+h.zone+" and passed it on");}
  });
  firstPoll=false;
  for(const zz in waiting){
   if(now-waiting[zz].t>6){
    let why;
    if(!waiting[zz].hub){
     why=d.hub_ver?"The command never reached the hub. In SimulIDE, the Serial Port component must be Open on COM10 with its Tx pin wired to the Mega's RX0 (pin 0)."
                  :"The hub is not running the new firmware (no HUB,alive heartbeat). Reload HUB_mega.ino on the Mega.";
    }else why="The hub passed it on, but the "+zz+" zone did not answer. Reload the new "+zz+"_zone firmware and check that zone's two wires to the hub.";
    log("NOTE    the dashboard already shows your value, but SimulIDE did not confirm it. "+why,true);delete waiting[zz];
   }
  }
  ZONES.forEach(z=>{
   const info=(d.zones||{})[z.id],f=info?info.fields:{},fresh=!!info&&info.age<=15;
   const st=fresh?(f.state||"OK"):"OFFLINE",b=$("#b_"+z.id);
   b.textContent=st;b.className="badge "+st;
   const ov=ovs[z.id]||{},rf=real[z.id]||{};
   z.rows.forEach(rw=>{
    const id=z.id+"."+rw.k,o=R[id];
    if((rw.kind==="slider"||rw.kind==="switch")&&performance.now()>o.lock){
     const on=Object.prototype.hasOwnProperty.call(ov,rw.k);
     if(o.manual!==on){
      o.manual=on;
      if(on&&rw.kind==="slider")o.value=ov[rw.k];
      paint(id);
      log("synced  "+z.id+"."+rw.k+(on?" is held by a manual value":" is back on its sensor"));
     }
    }
    if(rw.kind==="switch"){
     o.el.meas.textContent="sensor: "+((rw.k in rf)?(parseFloat(rf[rw.k])>0.5?"FAULT":"none"):"no data");return;
    }
    o.measured=(rw.k in rf)?parseFloat(rf[rw.k]):null;     // the real sensor reading, if SimulIDE is connected
    if(!o.manual&&!o.dragging){
     if(o.measured!==null)o.value=o.measured;
     else if(rw.k in f)o.value=parseFloat(f[rw.k]);
    }
    paint(id);
   });
  });
 }catch(e){
  pill.className="pill red";txt.textContent="dashboard.py is not running";
 }
}

build();poll();setInterval(poll,1000);
log("Panel ready. Switch Manual on, or move a slider, to take over a value.");
</script></body></html>"""


class Handler(BaseHTTPRequestHandler):
    dash = DASH

    def log_message(self, *a):
        pass

    def _send(self, code, body, ctype="application/json"):
        if isinstance(body, str):
            body = body.encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        if self.path in ("/", "/index.html"):
            self._send(200, PAGE, "text/html; charset=utf-8")
        elif self.path.startswith("/api/data"):
            try:
                with urllib.request.urlopen(self.dash + "/data", timeout=2) as r:
                    self._send(200, r.read())
            except Exception as e:
                self._send(502, json.dumps({"error": str(e)}))
        else:
            self.send_error(404)

    def do_POST(self):
        if self.path != "/api/sim":
            self.send_error(404)
            return
        n = int(self.headers.get("Content-Length", "0"))
        data = self.rfile.read(n)
        try:
            req = urllib.request.Request(self.dash + "/sim", data=data, method="POST",
                                         headers={"Content-Type": "application/json"})
            with urllib.request.urlopen(req, timeout=3) as r:
                self._send(r.status, r.read())
        except urllib.error.HTTPError as e:
            self._send(e.code, e.read())
        except Exception as e:
            self._send(502, json.dumps({"ok": False, "error": f"cannot reach dashboard.py ({e})"}))


class Quiet(ThreadingHTTPServer):
    daemon_threads = True

    def handle_error(self, request, client_address):
        import sys
        if isinstance(sys.exc_info()[1], (ConnectionResetError, BrokenPipeError, ConnectionAbortedError)):
            return
        super().handle_error(request, client_address)


def open_window(url):
    """Open the panel as its own app-style window (Edge or Chrome, no tabs or address bar)."""
    cands = []
    if os.name == "nt":
        for base in (os.environ.get("ProgramFiles(x86)"), os.environ.get("ProgramFiles"), os.environ.get("LocalAppData")):
            if base:
                cands += [os.path.join(base, r"Microsoft\Edge\Application\msedge.exe"),
                          os.path.join(base, r"Google\Chrome\Application\chrome.exe")]
    else:
        for name in ("microsoft-edge", "google-chrome", "chromium", "chromium-browser"):
            p = shutil.which(name)
            if p:
                cands.append(p)
    for exe in cands:
        if os.path.exists(exe):
            subprocess.Popen([exe, f"--app={url}", "--window-size=1180,880", "--window-position=70,30"])
            return True
    webbrowser.open(url)
    return False


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--url", default=DASH, help="where dashboard.py is running")
    ap.add_argument("--port", type=int, default=8001, help="port of this panel")
    ap.add_argument("--no-window", action="store_true", help="do not open a window, just serve")
    a = ap.parse_args()
    Handler.dash = a.url.rstrip("/")
    srv = Quiet(("127.0.0.1", a.port), Handler)
    url = f"http://127.0.0.1:{a.port}"
    print(f"Control panel:  {url}   (dashboard at {Handler.dash})")
    print("Manual values stay on the dashboard until you release them. Ctrl+C here to stop.")
    if not a.no_window:
        threading.Timer(0.6, open_window, args=(url,)).start()
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        pass
