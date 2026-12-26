/* MouFlencoder — module Dolby Vision : hybrides, contrôle et réparation des couches existantes. */
(function(){
  'use strict';
  var $=function(s,r){return (r||document).querySelector(s)}, $$=function(s,r){return Array.prototype.slice.call((r||document).querySelectorAll(s))};
  function api(p,o){o=o||{};o.credentials='same-origin';o.headers={'Content-Type':'application/json'};return fetch(p,o).then(function(r){if(r.redirected||r.status===401){location.href='/login';throw new Error('connexion')}return r.json()})}
  function post(p,b){return api(p,{method:'POST',body:JSON.stringify(b||{})})}
  var esc=function(s){return String(s==null?'':s).replace(/&/g,'&amp;').replace(/</g,'&lt;').replace(/>/g,'&gt;').replace(/"/g,'&quot;')};
  var toast=function(t){window.MF_toast?MF_toast(t):alert(t)};
  var modal=function(t,p,yes,lbl){window.MF_modal?MF_modal(t,p,yes,lbl):(confirm(t+'\n\n'+p)&&yes())};
  var fmtMo=function(m){return m>=1000?(m/1000).toFixed(1).replace('.',',')+' Go':Math.round(m)+' Mo'};
  var fmtDate=function(ts){if(!ts)return '';var d=new Date(ts*1000);return d.toLocaleDateString('fr-FR',{day:'numeric',month:'short'})+' '+d.toLocaleTimeString('fr-FR',{hour:'2-digit',minute:'2-digit'})};
  var fmtMin=function(f){var s=f/23.976,h=Math.floor(s/3600),m=Math.floor(s%3600/60);return h?h+' h '+String(m).padStart(2,'0'):m+' min'};
  var frac=function(x){var p=String(x||'').split('/');return p.length>1?(+p[0])/(+p[1]||1):+x};
  var ICON={ok:'✓',warn:'!',bad:'✕',mute:'·'};
  var KIND={check:'Contrôle',fix:'Réparation',hybrid:'Hybride',gen:'Couche depuis le HDR10+',strip:'Retrait de la couche',atelier:'Atelier de pistes',deplacer:'Déplacement'}, MODE={analyse:'analyse',test:'copie de test',replace:'remplacement'};
  var jobLim=400, ROOT=null, open_=false, tab='faire', timer=null, ST={jobs:[],current:null}, LIBD=null, libQ='', libF='all', libMax=400, libOpen={}, libSel={}, pick={base:null,src:null}, lastShown={}, H10=null, h10Q='', h10Open={}, h10T=0, lvN=0;

  var CSS='\
#v-dv .dvnav{display:flex;flex-wrap:wrap;gap:10px;align-items:center;max-width:100%}#v-dv .dvnav .seg{flex-wrap:wrap;max-width:100%}#v-dv .dvnav .lbl{align-self:center;padding:0 6px 0 8px;font-size:11.5px;text-transform:uppercase;letter-spacing:.05em;color:var(--fg3)}\
#v-dv .dvnav .nb{display:inline-grid;place-items:center;min-width:20px;height:20px;padding:0 6px;border-radius:999px;background:var(--accent);color:#fff;font-size:12px;font-weight:700;margin-left:4px}#v-dv .dvnav .nb:empty{display:none}\
#v-dv .dvaide{margin:2px 0 0;max-width:70ch}\
#v-dv .fgrp{margin-top:18px}#v-dv .fgrp:first-child{margin-top:4px}#v-dv .fgrp-h{display:flex;flex-wrap:wrap;justify-content:space-between;align-items:center;gap:8px;margin:0 0 8px}#v-dv .fgrp-h h3{margin:0;font-size:15px}#v-dv .fgrp-h h3 .sub{font-weight:400}\
#v-dv .fcard{border:1px solid var(--line);border-radius:14px;padding:14px 16px;background:var(--raised);display:grid;gap:8px;min-width:0;margin-top:10px;transition:opacity .3s}#v-dv .fcard.parti{opacity:.45}\
#v-dv .fcard .ft{font-weight:700;font-size:15.5px;overflow-wrap:anywhere}#v-dv .fcard .fq{margin:0;line-height:1.45;overflow-wrap:anywhere}\
#v-dv .fcard .ff{margin:0;line-height:1.45;padding:9px 12px;border-radius:10px;background:var(--accent-soft);overflow-wrap:anywhere}#v-dv .fcard .ff b{color:var(--accent)}\
#v-dv .fcard .fb{display:flex;flex-wrap:wrap;gap:8px;align-items:center}#v-dv .fcard .fb .btn.primary{min-height:40px}\
#v-dv .fcard details{font-size:12.5px;color:var(--fg2)}#v-dv .fcard summary{cursor:pointer;color:var(--fg3);min-height:28px;display:flex;align-items:center}#v-dv .fcard details .s{margin-top:6px;line-height:1.45;overflow-wrap:anywhere}\
#v-dv .feps{display:flex;flex-wrap:wrap;gap:6px}#v-dv .feps .chip{padding:6px 10px;border-radius:999px;border:1px solid var(--line);background:var(--bg);color:var(--fg);font-size:13px;min-height:34px}#v-dv .feps .chip:hover{border-color:var(--accent)}\
#v-dv .fql{margin:0;padding-left:18px;display:grid;gap:4px;line-height:1.45;overflow-wrap:anywhere}\
#v-dv .fimg{display:grid;gap:4px;max-width:520px;text-decoration:none}#v-dv .fimg img{width:100%;border-radius:10px;border:1px solid var(--line);display:block}\
#v-dv .fvide{padding:26px 10px;text-align:center}#v-dv .fvide b{display:block;font-size:17px;margin-bottom:6px}\
#v-dv .card h2{justify-content:flex-start}\
.dvrep table,#v-dv .dvrep table{min-width:0}\
.dvrep td,.dvrep th{min-width:0!important;white-space:normal;padding:9px 10px}\
#dv-p-ctl table{min-width:640px}\
#v-dv .tabl .s{display:none}\
#v-dv .dvsteps{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:16px}\
#v-dv .dvpick .res{display:grid;gap:4px;max-height:260px;overflow-y:auto;margin-top:8px;overscroll-behavior:contain}\
#v-dv .dvpick .res button{display:block;width:100%;text-align:left;padding:8px 10px;border-radius:9px;border:1px solid var(--line-soft);background:var(--raised);color:var(--fg);font-size:13px;line-height:1.35}\
#v-dv .dvpick .res button:hover{border-color:var(--accent)}\
#v-dv .dvpick .res small{display:block;color:var(--fg3);font-size:11.5px;word-break:break-all}\
#v-dv .dvpick .res button{overflow-wrap:anywhere;min-width:0}#v-dv .dvpick{min-width:0}\
#v-dv .btn.attend{opacity:.55}#v-dv .dvpick.manque{outline:2px solid var(--accent);outline-offset:2px;transition:outline-color .3s}\
.lot-eps{display:grid;gap:4px;max-height:420px;overflow-y:auto;overscroll-behavior:contain}.lot-ep{display:grid;grid-template-columns:auto minmax(0,1fr) auto;gap:10px;align-items:center;padding:8px 10px;border-radius:9px;background:var(--raised);border:1px solid var(--line-soft)}\
.lot-ep span{overflow-wrap:anywhere;font-size:13px}.lot-ep small{display:block;color:var(--fg3);font-size:12px}.lot-ep.bad span{color:var(--bad)}\
.pk{display:grid;gap:10px;min-width:0}.pk-g{display:grid;gap:6px;min-width:0}.pk-t{font-weight:700;margin-top:4px;overflow-wrap:anywhere}.pk-s{font-size:12px;color:var(--fg3);text-transform:uppercase;letter-spacing:.04em;margin-top:2px}\
.pk-r{display:flex;gap:10px;align-items:flex-start;padding:10px 12px;border-radius:10px;border:1px solid var(--line-soft);background:var(--raised);cursor:pointer;min-width:0}.pk-r.off{opacity:.6;cursor:not-allowed}\
.pk-r input{margin-top:3px;width:18px;height:18px;flex:none}.pk-c{display:grid;gap:3px;min-width:0}.pk-l{overflow-wrap:anywhere}.pk-tags{display:flex;flex-wrap:wrap;gap:5px}.pk-c small{color:var(--fg3);font-size:12px;line-height:1.4}.pk-c .pk-bad{color:var(--bad)}\
#v-dv #dv-lf{flex-wrap:wrap;max-width:100%}#v-dv .dvbr-go{margin-top:8px}#v-dv .dvbr{margin-top:8px;padding:10px;border-radius:12px;border:1px solid var(--line);background:var(--bg);display:grid;gap:8px;min-width:0}\
#v-dv .dvbr-top{display:flex;justify-content:space-between;align-items:center;gap:8px;min-width:0}#v-dv .dvbr-top b{overflow-wrap:anywhere;min-width:0}\
#v-dv .dvbr-f,#dv-modal .dvbr-f{width:100%}.mvrow{display:grid!important;gap:8px}.mvrow span{min-width:0;overflow-wrap:anywhere}.mvrow .btn{justify-self:start}\
#dv-modal .dvbr{margin-top:8px;padding:10px;border-radius:12px;border:1px solid var(--line);background:var(--bg);display:grid;gap:8px;min-width:0}#dv-modal .dvbr-top{display:flex;justify-content:space-between;align-items:center;gap:8px}#dv-modal .dvbr-path{font-size:11.5px;color:var(--fg3);word-break:break-all}\
#dv-modal .dvbr-rc{display:flex;flex-wrap:wrap;gap:6px}#dv-modal .dvbr-rc .chip{padding:6px 10px;border-radius:999px;border:1px solid var(--line);background:var(--raised);color:var(--fg);font-size:12.5px}#dv-modal .dvbr-rc .chip.on{border-color:var(--accent);color:var(--accent)}\
#dv-modal .dvbr-l{display:flex;flex-direction:column;gap:4px;max-height:50vh;overflow-y:auto;overscroll-behavior:contain}#dv-modal .dvbr-l>*{flex:none}#dv-modal .dvbr-l>[hidden]{display:none}\
#dv-modal .dvbr-i{display:block;width:100%;text-align:left;padding:10px;border-radius:9px;border:1px solid var(--line-soft);background:var(--raised);color:var(--fg);font-size:13.5px;line-height:1.35;overflow-wrap:anywhere;min-height:44px}#dv-modal .dvbr-i small{display:block;color:var(--fg3);font-size:11.5px;margin-top:2px}\
#v-dv .dvbr-f{width:100%}#v-dv .dvbr-l>[hidden]{display:none}\
#v-dv .dvbr-path{font-size:11.5px;color:var(--fg3);word-break:break-all}\
#v-dv .dvbr-rc{display:flex;flex-wrap:wrap;gap:6px}#v-dv .dvbr-rc .chip{padding:6px 10px;border-radius:999px;border:1px solid var(--line);background:var(--raised);color:var(--fg);font-size:12.5px}#v-dv .dvbr-rc .chip.on{border-color:var(--accent);color:var(--accent)}\
#v-dv .dvbr-l{display:flex;flex-direction:column;gap:4px;max-height:420px;overflow-y:auto;overscroll-behavior:contain}#v-dv .dvbr-l>*{flex:none}\
#v-dv .dvbr-i{display:block;width:100%;text-align:left;padding:10px;border-radius:9px;border:1px solid var(--line-soft);background:var(--raised);color:var(--fg);font-size:13.5px;line-height:1.35;overflow-wrap:anywhere;min-height:44px}\
#v-dv .dvbr-i:hover{border-color:var(--accent)}#v-dv .dvbr-i.up{color:var(--fg2)}#v-dv .dvbr-i.f{border-color:color-mix(in srgb,var(--accent) 30%,var(--line-soft))}\
#v-dv .dvbr-i small{display:block;color:var(--fg3);font-size:11.5px;margin-top:2px}\
#v-dv .chosen{margin-top:10px;padding:12px;border-radius:12px;border:1px solid var(--line);background:var(--raised);display:grid;gap:8px}\
#v-dv .chosen .fn{font-weight:600;word-break:break-word}\
#v-dv .chosen .pth{font-size:11.5px;color:var(--fg3);word-break:break-all}\
#v-dv .chips2{display:flex;flex-wrap:wrap;gap:6px}\
#v-dv .num-step{display:inline-grid;place-items:center;width:26px;height:26px;border-radius:50%;background:var(--accent-soft);color:var(--accent);font-weight:700;margin-right:8px;font-size:13px}\
#v-dv .verdict{display:flex;gap:12px;align-items:flex-start;padding:14px 16px;border-radius:14px;border:1px solid var(--line)}\
#v-dv .verdict.ok,#dv-modal .verdict.ok{background:var(--gain-soft);border-color:color-mix(in srgb,var(--gain) 35%,transparent)}\
#v-dv .verdict.warn,#dv-modal .verdict.warn{background:var(--warn-soft);border-color:color-mix(in srgb,var(--warn) 35%,transparent)}\
#v-dv .verdict.bad,#dv-modal .verdict.bad{background:var(--bad-soft);border-color:color-mix(in srgb,var(--bad) 35%,transparent)}\
#v-dv .verdict.mute,#dv-modal .verdict.mute{background:var(--raised)}\
.dvrep .verdict{display:flex;gap:12px;align-items:flex-start;padding:14px 16px;border-radius:14px;border:1px solid var(--line)}\
.dvrep .vic{flex:none;width:34px;height:34px;border-radius:50%;display:grid;place-items:center;font-weight:800;font-size:17px;background:var(--panel)}\
.dvrep .ok .vic{color:var(--gain)}.dvrep .warn .vic{color:var(--warn)}.dvrep .bad .vic{color:var(--bad)}.dvrep .mute .vic{color:var(--fg3)}\
.dvrep .vt b{display:block;font-size:15.5px;margin-bottom:3px}.dvrep .vt span{color:var(--fg2);font-size:13.5px;line-height:1.45}\
.dvrep .ctl{display:grid;gap:8px;margin-top:12px}\
.dvrep .ctl>div{display:grid;grid-template-columns:24px minmax(0,1fr);gap:10px;align-items:start;font-size:13.5px;line-height:1.45}\
.dvrep .ctl i{font-style:normal;width:22px;height:22px;border-radius:50%;display:grid;place-items:center;font-weight:800;font-size:12px}\
.dvrep .ctl i.ok{background:var(--gain-soft);color:var(--gain)}.dvrep .ctl i.warn{background:var(--warn-soft);color:var(--warn)}.dvrep .ctl i.bad{background:var(--bad-soft);color:var(--bad)}.dvrep .ctl i.mute{background:var(--raised);color:var(--fg3)}\
.dvrep .ctl b{display:block}\
.dvgs{display:grid;gap:6px}.dvg{border:1px solid var(--line);border-radius:10px;padding:8px 12px}.dvg summary{cursor:pointer;font-size:14px}\
.dvgi img{display:block;width:100%;height:auto;margin-top:8px;border-radius:6px;background:#fff}\
.dvlum{min-width:0}.lumbox{position:relative;overflow:hidden}.lumbox svg{display:block;touch-action:pan-y}\
.lumtip{position:absolute;top:4px;background:var(--panel);border:1px solid var(--line);border-radius:8px;padding:6px 8px;font-size:12px;pointer-events:none;box-shadow:var(--shadow)}\
.lumlg{display:flex;gap:14px;flex-wrap:wrap;font-size:12.5px;color:var(--fg2);margin:4px 0 6px}.lumlg i{display:inline-block;width:12px;height:3px;border-radius:2px;margin-right:6px;vertical-align:middle}\
.dvrep h4{margin:18px 0 8px;font-size:13px;text-transform:uppercase;letter-spacing:.06em;color:var(--fg3)}\
.dvrep table{width:100%;font-size:13px}\
.dvrep .dvacts{display:flex;flex-wrap:wrap;gap:10px;margin-top:16px;align-items:center}\
.dvrep .force{display:flex;gap:8px;align-items:flex-start;font-size:13px;color:var(--fg2);width:100%}\
#v-dv .steps.n3{grid-template-columns:repeat(3,minmax(0,1fr))}#v-dv .steps.n4{grid-template-columns:repeat(4,minmax(0,1fr))}#v-dv .steps.n5{grid-template-columns:repeat(5,minmax(0,1fr))}\
#v-dv .jrow{display:grid;grid-template-columns:minmax(0,1fr) auto;gap:10px;padding:12px 0;border-top:1px solid var(--line-soft);align-items:center}\
#v-dv .jrow:first-child{border-top:0}\
#v-dv .jrow .t{font-weight:600;word-break:break-word}\
#v-dv .jrow .s{font-size:12.5px;color:var(--fg2);margin-top:3px;line-height:1.4;overflow-wrap:anywhere}\
#v-dv .jrow .b{display:flex;gap:6px;flex-wrap:wrap;justify-content:flex-end}\
#v-dv .jrow.q{grid-template-columns:24px minmax(0,1fr) auto}#v-dv .jrow .qn{font-size:12px;color:var(--fg3);font-variant-numeric:tabular-nums;padding-top:2px;align-self:start}\
#dv-lbar .qgrid #dv-lgo{grid-column:1/-1}#v-dv .jic{display:flex;gap:2px}#v-dv .jic button{border:0;background:none;color:var(--fg3);padding:4px 7px;border-radius:6px;font-size:15px;line-height:1}#v-dv .jic button:hover{background:var(--raised);color:var(--fg)}\
#v-dv .jsel{display:flex;gap:8px;flex-wrap:wrap;align-items:center;margin:0 0 6px}#v-dv .jrow .t label{display:flex;gap:8px;align-items:flex-start}\
#v-dv .lnk{border:0;background:none;color:var(--accent);padding:4px 0 0;font:inherit;font-size:12.5px;cursor:pointer}#v-dv .jhist{margin:6px 0 0 4px;padding-left:10px;border-left:2px solid var(--line-soft);display:grid;gap:6px}\
#v-dv .kpis{display:grid;grid-template-columns:repeat(5,minmax(0,1fr));gap:12px}\
#v-dv .kpis .card{padding:14px}\
#v-dv .kpis b{display:block;font-size:24px;font-family:var(--f-display)}\
#v-dv .kpis span{font-size:12px;color:var(--fg2)}\
#v-dv tr.grp td{background:var(--raised);font-weight:600;cursor:pointer}\
#dv-p-ctl input[type=checkbox]:disabled{opacity:.28;cursor:not-allowed}\
#v-dv tr.grp td .sub{font-weight:400}\
#v-dv .lsum{font-size:12.5px;color:var(--fg2);margin-top:3px;line-height:1.4}\
#v-dv td.st{min-width:250px}\
#v-dv .lacts{display:flex;gap:6px;flex-wrap:wrap;margin-top:7px}\
#v-dv tr.grp .lacts{display:inline-flex;margin:0 0 0 10px;vertical-align:middle}\
#v-dv .help summary{cursor:pointer;font-weight:600}\
#v-dv .help dl{display:grid;grid-template-columns:max-content minmax(0,1fr);gap:6px 14px;margin:10px 0 0;font-size:13px}\
#v-dv .help dt{font-weight:600}\
#v-dv .help dd{margin:0;color:var(--fg2)}\
#dv-modal .box{max-width:760px;max-height:88vh;overflow-y:auto}\
.dvfrise .fz-verdict{padding:10px 12px;border-radius:10px;font-weight:600;margin:0 0 8px;border:1px solid var(--line)}\
.dvfrise .fz-verdict.ok{background:var(--gain-soft);color:var(--gain)}.dvfrise .fz-verdict.bad{background:var(--bad-soft);color:var(--bad)}.dvfrise .fz-verdict.warn{background:var(--warn-soft);color:var(--warn)}\
.dvfrise .fzspin{display:inline-block;width:12px;height:12px;margin-right:7px;vertical-align:-1px;border:2px solid currentColor;border-right-color:transparent;border-radius:50%;animation:fzspin .8s linear infinite}@keyframes fzspin{to{transform:rotate(360deg)}}@media (prefers-reduced-motion:reduce){.dvfrise .fzspin{animation:none;opacity:.6}}\
.dvfrise .fz-legende{margin:0 0 10px;line-height:1.5}.dvfrise .fz-g{color:var(--gain);font-weight:700}.dvfrise .fz-r{color:var(--bad);font-weight:700}\
.dvfrise .fz-bande{margin:0 0 10px}.dvfrise .fz-t{display:flex;justify-content:space-between;gap:8px;font-size:12px;color:var(--fg3);margin:0 0 3px}.dvfrise .fz-t span:first-child{white-space:nowrap}.dvfrise .fz-t span:last-child{text-align:right}\
.dvfrise .fz-grille{display:grid;grid-template-columns:auto minmax(0,1fr);gap:6px;align-items:stretch}\
.dvfrise .fz-lib{display:grid;grid-template-rows:1fr 1fr;font-size:11px;color:var(--fg3);text-align:right;align-items:center}\
.dvfrise svg{width:100%;height:64px;display:block;border-radius:6px}.dvfrise .fz-fond{fill:var(--raised)}\
.dvfrise .fz-c{stroke:var(--fg);stroke-width:2.5;vector-effect:non-scaling-stroke}.dvfrise .fz-ok{stroke:var(--gain);stroke-width:2.5;vector-effect:non-scaling-stroke}.dvfrise .fz-ko{stroke:var(--bad);stroke-width:2.5;vector-effect:non-scaling-stroke}\
.dvfrise .fz-rows{display:grid;gap:12px}.dvfrise .fz-pair{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:6px}\
.dvfrise .fz-cl{font-size:11.5px;color:var(--fg3);margin:0 0 3px;overflow-wrap:anywhere}.dvfrise .fz-img{width:100%;border-radius:8px;border:1px solid var(--line);background-repeat:no-repeat;background-color:#000}\
.dvfrise .fz-rt{font-size:12.5px;font-weight:600;color:var(--fg2);margin:0 0 4px}.dvfrise .fz-badge{margin-top:5px;font-size:13px;font-weight:600}.dvfrise .fz-badge.ok{color:var(--gain)}.dvfrise .fz-badge.bad{color:var(--bad)}\
#v-dv .lv{margin-top:12px;border:1px solid var(--line);border-radius:12px;background:var(--raised);padding:10px 12px;min-width:0}#v-dv .lv summary{cursor:pointer;min-height:32px;display:flex;flex-wrap:wrap;align-items:center;gap:4px;overflow-wrap:anywhere}\
#v-dv .lvl{display:grid;gap:6px;margin-top:8px;max-height:460px;overflow-y:auto;overscroll-behavior:contain}#v-dv .lvr,#v-dv .h10r{display:grid;gap:5px;padding:10px 12px;border-radius:10px;border:1px solid var(--line-soft);background:var(--bg);min-width:0}\
#v-dv .lvn,#v-dv .h10t{font-weight:600;overflow-wrap:anywhere;font-size:14px}#v-dv .lvm{display:flex;flex-wrap:wrap;gap:5px;align-items:center}#v-dv .lvp{font-size:11.5px;color:var(--fg3);word-break:break-all}#v-dv .lvb{display:flex;flex-wrap:wrap;gap:6px}\
#v-dv .h10x{margin:0;font-size:13px;color:var(--fg2);line-height:1.45;overflow-wrap:anywhere}#dv-p-h10 #h10-l{display:grid;gap:8px;margin-top:12px}#v-dv .h10r{background:var(--raised)}\
#v-dv .h10g{border:1px solid var(--line);border-radius:12px;background:var(--raised);min-width:0}#v-dv .h10gh{display:block;width:100%;text-align:left;border:0;background:none;color:var(--fg);padding:12px;font:inherit;cursor:pointer;overflow-wrap:anywhere;min-height:44px}\
#v-dv .h10eps{display:grid;gap:6px;padding:0 10px 10px}#v-dv .h10r.h10ep{background:var(--bg)}\
#dv-lbar{background:var(--bg)}#dv-lbar .qgrid{gap:10px}\
@media (max-width:820px){#v-dv .steps.n3,#v-dv .steps.n4,#v-dv .steps.n5{grid-template-columns:repeat(2,minmax(0,1fr))}#v-dv .tabl .l{display:none}#v-dv .tabl .s{display:inline}\
#dv-p-ctl table{min-width:0}#dv-p-ctl thead{display:none}#dv-p-ctl tbody,#dv-p-ctl tr,#dv-p-ctl td{display:block}\
#dv-p-ctl tr{display:grid;grid-template-columns:28px minmax(0,1fr) auto;gap:4px 10px;padding:10px 12px;border-bottom:1px solid var(--line-soft)}\
#dv-p-ctl td{padding:0;border:0;min-width:0}\
#dv-lbar .qgrid{grid-template-columns:minmax(0,1fr) minmax(0,1.6fr)}#dv-lbar #dv-lsel{display:none}#v-dv.dvhas{padding-bottom:120px}\
#dv-p-ctl td:nth-child(2){min-width:0;font-size:13px}\
#dv-p-ctl td:nth-child(4){grid-column:2/4}#v-dv td.st{min-width:0}#v-dv tr.grp .lacts{display:flex;margin:8px 0 0}\
#dv-p-ctl tr.grp{grid-template-columns:28px minmax(0,1fr)}#dv-p-ctl tr.grp td{background:none}#dv-p-ctl tr.grp{background:var(--raised)}\
#v-dv .dvsteps{grid-template-columns:minmax(0,1fr)}#v-dv .kpis{grid-template-columns:repeat(2,minmax(0,1fr))}#v-dv .help dl{grid-template-columns:minmax(0,1fr)}#v-dv .jrow{grid-template-columns:minmax(0,1fr)}#v-dv .jrow .b{justify-content:flex-start}#v-dv .jrow.q{grid-template-columns:22px minmax(0,1fr)}#v-dv .jrow.q .b{grid-column:2}}\
';

  function build(){
    ROOT=$('#v-dv');if(!ROOT||ROOT.dataset.built)return;ROOT.dataset.built='1';
    var st=document.createElement('style');st.textContent=CSS;document.head.appendChild(st);
    ROOT.innerHTML='\
<div class="head"><div><h1>Dolby Vision</h1><p><b>À faire</b> : ce qui attend ta décision, avec le bouton qui le fait. <b>Outils</b> : pour lancer toi-même un contrôle, un hybride ou un mélange de pistes.</p></div><div id="dv-pz"></div></div>\
<div class="dvnav" id="dv-tabs"><div class="seg" role="group" aria-label="Suivi"><button data-dvt="faire" aria-pressed="true">À faire <span class="nb" id="dv-nf"></span></button><button data-dvt="cours" aria-pressed="false">En cours <span class="sub" id="dv-jn"></span></button><button data-dvt="fini" aria-pressed="false">Terminé</button></div>\
<div class="seg" role="group" aria-label="Outils"><span class="lbl">Outils</span><button class="tabl" data-dvt="ctl" aria-pressed="false"><span class="l">Contrôler mes fichiers</span><span class="s">Contrôler</span></button><button class="tabl" data-dvt="hyb" aria-pressed="false"><span class="l">Créer un hybride</span><span class="s">Hybride</span></button><button class="tabl" data-dvt="h10" aria-pressed="false"><span class="l">HDR10+ → Dolby Vision</span><span class="s">HDR10+</span></button></div></div>\
<p class="sub dvaide" id="dv-aide"></p>\
<div id="dv-run"></div>\
<div id="dv-p-hyb"></div><div id="dv-p-ate" hidden></div><div id="dv-p-ctl" hidden></div><div id="dv-p-h10" hidden></div><div id="dv-p-job" hidden></div>\
<div class="modal" id="dv-modal" hidden><div class="box" role="dialog" aria-modal="true" aria-label="Rapport"><div id="dv-mbody"></div><div class="bts"><button class="btn" id="dv-mclose">Fermer</button></div></div></div>';
    buildHyb();buildAte();buildCtl();buildH10();
    $('#dv-tabs').addEventListener('click',function(e){var b=e.target.closest('[data-dvt]');if(b)setTab(b.dataset.dvt)});
    $('#dv-mclose').onclick=function(){$('#dv-modal').hidden=true};
    $('#dv-modal').addEventListener('click',function(e){if(e.target.id==='dv-modal')$('#dv-modal').hidden=true});
    ROOT.addEventListener('click',onClick);
    document.addEventListener('keydown',function(e){if(e.key==='Escape')$('#dv-modal').hidden=true});
  }
  // refonte du 03/12 : « À faire », « En cours » et « Terminé » sont trois vues du même panneau des travaux
  var AIDE={faire:'Chaque fichier dit ce qui se passe et ce qu\'il faut faire : un seul bouton, celui de l\'action conseillée. Les détails techniques sont repliés.',cours:'Ce qui tourne en ce moment et ce qui attend son tour (un travail à la fois, jamais pendant un encodage).',fini:'Les fichiers réglés, et ceux que tu as ignorés.',ctl:'Toute ta bibliothèque Dolby Vision : lance un contrôle de synchro sur un film, une saison ou tout.',hyb:'Mettre la couche Dolby Vision d\'un fichier sur un autre (l\'image n\'est jamais réencodée).',ate:'Garder l\'image d\'un fichier et reprendre les pistes audio / sous-titres d\'un autre.',h10:'Les fichiers HDR10 qui ont du HDR10+ : une couche Dolby Vision peut être générée à partir de leur HDR10+ (l\'image n\'est jamais réencodée).'};
  function setTab(t){if(t==='job'||t==='ate')t='faire';   /* 08/12 : l'Atelier est devenu la page « Pistes » */if(!AIDE[t])t='faire';tab=t;var pj=t==='faire'||t==='cours'||t==='fini';
    if(pj){jobVue={faire:'voir',cours:'att',fini:jobVue==='cote'?'cote':'ok'}[t]}
    $$('#dv-tabs [data-dvt]').forEach(function(b){b.setAttribute('aria-pressed',b.dataset.dvt===t)});['hyb','ate','ctl','h10'].forEach(function(x){$('#dv-p-'+x).hidden=x!==t});$('#dv-p-job').hidden=!pj;$('#dv-aide').textContent=AIDE[t];
    if(t==='ctl')loadLib();if(t==='h10')loadH10();if(pj)renderJobs();try{localStorage.setItem('mf-dv-tab',t)}catch(e){}}

  /* ---------- hybride ---------- */
  function pickCard(k,n,title,sub){return '<div class="card dvpick" id="dv-pk-'+k+'"><h2><span class="num-step">'+n+'</span>'+title+'</h2><p class="sub" style="margin:-4px 0 10px">'+sub+'</p>\
<input class="search" type="text" data-pq="'+k+'" placeholder="Rechercher un titre (ex. : 6 underground 2160p)" aria-label="'+title+'" style="width:100%">\
<div class="dvbr-go"><button class="btn sm" data-browse="'+k+'">📁 Parcourir mes dossiers</button></div>\
<div class="dvbr" data-pb="'+k+'" hidden></div>\
<div class="res" data-pr="'+k+'"></div><div data-pc="'+k+'"></div>\
<details style="margin-top:8px"><summary class="sub" style="cursor:pointer">Coller un chemin complet</summary><div style="display:flex;gap:6px;margin-top:6px"><input class="search" type="text" data-pp="'+k+'" placeholder="/mnt/media/…" style="flex:1;min-width:0"><button class="btn sm" data-ppgo="'+k+'">Choisir</button></div></details></div>'}
  function buildHyb(){
    $('#dv-p-hyb').innerHTML='\
<div class="seg" role="group" aria-label="Mode de l\'hybride" style="margin-bottom:14px"><button data-amode="un" aria-pressed="true">Un film ou un épisode</button><button data-amode="lot" aria-pressed="false">Une saison entière</button></div>\
<div id="hyb-lot" hidden></div><div id="hyb-un">\
<div class="note" style="margin-bottom:14px"><b>Comment ça marche :</b> choisissez la version que vous gardez (elle reçoit la couche, son image ne change pas), puis le fichier qui contient le Dolby Vision. L\'analyse vérifie tout <b>sans rien modifier</b> : profils, cadence, étalonnage, cadrage, et la synchro image par image (même si un logo ou une scène décale le film). Vous décidez ensuite de fabriquer une copie de test ou de remplacer le fichier (l\'original part en Corbeille).</div>\
<div class="dvsteps">'+pickCard('base',1,'Fichier de base','La version que vous gardez : HEVC HDR10, sans Dolby Vision (ou avec une couche à remplacer).')+pickCard('src',2,'Fichier qui contient le Dolby Vision','Un WEB-DL, un Blu-ray complet, une autre release… (profils 5, 7, 8 et 10.1 acceptés ; le 5 est converti en 8.1).')+'</div>\
<div class="card" style="margin-top:16px"><h2><span class="num-step">3</span>Analyse</h2><p class="sub" style="margin:-4px 0 12px">Lecture seule. En 2 à 5 minutes : possible ou non, adaptations prévues (calage, cadrage) et intérêt de l\'hybride (même couche que la vôtre ou pas) — affichés dans « En cours ». Puis 20 à 45 minutes pour vérifier la synchro image par image et les couleurs (les deux films sont relus en entier). Vous pouvez fermer la page : le résultat apparaîtra dans « À faire ».</p>\
<div style="display:flex;gap:10px;flex-wrap:wrap;align-items:center"><button class="btn primary attend" id="dv-analyse" aria-disabled="true">Analyser la paire</button><span class="sub" id="dv-ahint">Choisissez les deux fichiers.</span></div><div id="dv-hres" style="margin-top:14px"></div></div>\
<details class="card help" style="margin-top:16px"><summary>Comprendre les résultats</summary><dl>\
<dt>Décalage</dt><dd>Nombre d\'images d\'écart entre la couche et la vidéo. 24 images ≈ 1 seconde. La correction est calculée et appliquée automatiquement, avec le bon signe : plus besoin de VirtualDub.</dd>\
<dt>En avance</dt><dd>La couche change de réglage <b>avant</b> la coupe : on lui ajoute des images au début.</dd>\
<dt>En retard</dt><dd>La couche change de réglage <b>après</b> la coupe : on lui retire des images au début.</dd>\
<dt>Décalage variable</dt><dd>Une version a quelques images en plus ou en moins en cours de film (logo, coupe) : chaque morceau est recalé séparément.</dd>\
<dt>% des plans pile</dt><dd>Part des changements de plan de la couche qui tombent exactement sur une vraie coupe de l\'image. 80-95 % = excellent (les fondus ne comptent pas). Sous 35 % : la couche ne correspond pas à ce montage.</dd>\
<dt>Montage différent</dt><dd>Version longue contre version cinéma, scènes ajoutées… Les passages ajoutés n\'auraient aucune donnée Dolby Vision : refusé.</dd>\
<dt>Étalonnage</dt><dd>Les deux images, une fois alignées, doivent avoir la même luminosité et les mêmes couleurs. Sinon la couche donnerait des couleurs fausses.</dd>\
<dt>Cadrage</dt><dd>Les bandes noires de la base sont mesurées et la zone active de la couche est réglée en conséquence.</dd></dl></details></div>';
    buildLot('hyb');
    var tq={};
    $$('[data-pq]',ROOT).forEach(function(inp){inp.addEventListener('input',function(){var k=inp.dataset.pq;clearTimeout(tq[k]);tq[k]=setTimeout(function(){search(k,inp.value)},300)})});
  }
  /* ---------- atelier de pistes (03/12) ---------- */
  function buildAte(){
    $('#dv-p-ate').innerHTML='\
<div class="seg" role="group" aria-label="Mode de l\'atelier" style="margin-bottom:14px"><button data-amode="un" aria-pressed="true">Un film ou un épisode</button><button data-amode="lot" aria-pressed="false">Une saison entière</button></div>\
<div id="ate-lot" hidden></div><div id="ate-un">\
<div class="note" style="margin-bottom:14px"><b>Comment ça marche :</b> choisissez le fichier dont vous gardez l\'image (par exemple un encodage QTZ), puis une autre version du même film. L\'atelier cale les deux images l\'une sur l\'autre, décrit chaque piste en clair (format, débit, qualité) et vérifie au son que les pistes de l\'autre version tombent juste. Vous cochez ce que vous gardez ; <b>l\'image n\'est jamais réencodée</b> et l\'original part en Corbeille.</div>\
<div class="dvsteps">'+pickCard('abase',1,'Fichier gardé','Son image est conservée telle quelle (Dolby Vision compris), avec ses pistes si vous le voulez.')+pickCard('aautre',2,'Autre version du même film','Ses pistes audio et sous-titres peuvent être reprises (même un autre montage de quelques secondes).')+'</div>\
<div class="card" style="margin-top:16px"><h2><span class="num-step">3</span>Comparer les pistes</h2><p class="sub" style="margin:-4px 0 12px">Lecture seule : les deux images sont relues une fois (10 à 25 minutes, ou quelques secondes si elles ont déjà été lues pour un hybride), puis le son est vérifié à trois endroits. Le résultat s\'affiche ici et dans « À faire ».</p>\
<div style="display:flex;gap:10px;flex-wrap:wrap;align-items:center"><button class="btn primary attend" id="dv-aana" aria-disabled="true">Comparer les pistes</button><span class="sub" id="dv-ahint2">Choisissez les deux fichiers.</span></div><div id="dv-ares" style="margin-top:14px"></div></div></div>';
    buildLot('ate');
    var tq={};
    $$('#dv-p-ate [data-pq]').forEach(function(inp){inp.addEventListener('input',function(){var k=inp.dataset.pq;clearTimeout(tq[k]);tq[k]=setTimeout(function(){search(k,inp.value)},300)})});
  }
  /* ---------- saison entière : Atelier (03/12) et Hybride (05/12), même mécanique ---------- */
  var LOTS={ate:{b:null,a:null,id:null,etat:null,sel:{},vu:''},hyb:{b:null,a:null,id:null,etat:null,sel:{},vu:''}};
  var LK={ate:{p:'lot',kind:'atelier',kb:'lbase',ls:'mf-dv-lot',lm:'mf-dv-amode'},hyb:{p:'hlot',kind:'hybrid',kb:'hbase',ls:'mf-dv-hlot',lm:'mf-dv-hmode'}};
  try{LOTS.ate.id=+localStorage.getItem('mf-dv-lot')||null;LOTS.hyb.id=+localStorage.getItem('mf-dv-hlot')||null}catch(e){}
  function lotK(el){return el&&el.closest&&el.closest('#dv-p-hyb')?'hyb':'ate'}
  function lq(K,s){return $('#'+LK[K].p+'-'+s)}
  function amode(K,m){if(!$('#'+K+'-un'))return;$$('#dv-p-'+K+' [data-amode]').forEach(function(b){b.setAttribute('aria-pressed',b.dataset.amode===m)});$('#'+K+'-un').hidden=m!=='un';$('#'+K+'-lot').hidden=m!=='lot';
    try{localStorage.setItem(LK[K].lm,m)}catch(e){}if(m==='lot'){lotRecents(K);lotRefresh(K)}}
  function dirCard(k,n,titre,sub){return '<div class="card dvpick"><h2><span class="num-step">'+n+'</span>'+titre+'</h2><p class="sub" style="margin:-4px 0 10px">'+sub+'</p>\
<div class="dvbr-go" style="margin-top:0"><button class="btn sm" data-browse="'+k+'">📁 Choisir un dossier</button></div><div class="dvbr" data-pb="'+k+'" hidden></div><div data-pc="'+k+'"></div></div>'}
  function buildLot(K){var H=K==='hyb',P=LK[K].p;
    $('#'+K+'-lot').innerHTML=(H?'<div class="note" style="margin-bottom:14px"><b>Saison entière :</b> choisissez le dossier de la saison que vous gardez, puis celui de la version qui a le Dolby Vision (par exemple un WEB-DL). Les épisodes sont associés par leur numéro ; ceux dont la couche est déjà en synchro parfaite sont écartés. Chaque épisode est analysé séparément (synchro, couleurs, cadrage), puis ses pistes audio et sous-titres sont comparées : vous cochez les meilleures <b>une seule fois</b> pour toute la saison. <b>L\'image n\'est jamais réencodée.</b></div>':'<div class="note" style="margin-bottom:14px"><b>Saison entière :</b> choisissez le dossier de la saison dont vous gardez les images, puis le dossier de l\'autre version (par exemple une VOSTFR et une MULTI). Les épisodes sont associés par leur numéro, chacun est calé et vérifié au son séparément (le décalage peut changer d\'un épisode à l\'autre). Vous cochez les pistes <b>une seule fois</b> pour toute la saison.</div>')+
'<div class="dvsteps">'+(H?dirCard('hbase',1,'Saison gardée','Ses images sont conservées telles quelles et reçoivent la couche Dolby Vision (HEVC HDR10).')+dirCard('hautre',2,'Saison qui contient le Dolby Vision','WEB-DL, autre release… (profils 5, 7, 8 et 10.1). Ses pistes peuvent aussi être reprises.'):dirCard('lbase',1,'Saison gardée','Les images de ces épisodes sont conservées telles quelles.')+dirCard('lautre',2,'Autre version de la saison','Ses pistes audio et sous-titres peuvent être reprises.'))+'</div>\
<div class="card" style="margin-top:16px"><h2><span class="num-step">3</span>'+(H?'Analyser la saison':'Comparer la saison')+'</h2><div id="'+P+'-prev"><p class="sub" style="margin:0">Choisissez les deux dossiers.</p></div></div>\
<div id="'+P+'-panel" style="margin-top:16px"></div><div id="'+P+'-recents" style="margin-top:16px"></div>';
    var m='un';try{m=localStorage.getItem(LK[K].lm)||'un'}catch(e){}if(m==='lot')amode(K,'lot')}
  function lotChoisi(k,dir,nb){var K=k.charAt(0)==='h'?'hyb':'ate';LOTS[K][k===LK[K].kb?'b':'a']=dir;$('[data-pb="'+k+'"]').hidden=true;
    $('[data-pc="'+k+'"]').innerHTML='<div class="chosen"><div class="fn">📁 '+esc(dir.split('/').pop())+'</div><div class="pth">'+esc(dir)+'</div><div class="sub">'+nb+' vidéo'+(nb>1?'s':'')+'</div><div><button class="btn sm" data-browse="'+k+'">Changer</button></div></div>';lotApercu(K)}
  function lotApercu(K){var L=LOTS[K],H=K==='hyb',box=lq(K,'prev');if(!L.b||!L.a){box.innerHTML='<p class="sub" style="margin:0">Choisissez les deux dossiers.</p>';return}
    if(L.b===L.a){box.innerHTML='<p class="sub" style="margin:0">Choisissez deux dossiers différents.</p>';return}
    box.innerHTML='<p class="sub" style="margin:0"><span class="fzspin"></span> J\'associe les épisodes des deux dossiers…</p>';
    api('/api/atelier/apparier?kind='+LK[K].kind+'&b='+encodeURIComponent(L.b)+'&a='+encodeURIComponent(L.a)).then(function(r){if(r.error){box.innerHTML='<div class="note warn">'+esc(r.error)+'</div>';return}
      var n=r.paires.length,h='<p style="margin:0 0 8px"><b>'+n+' épisode'+(n>1?'s':'')+' '+(H?'à traiter':'associé'+(n>1?'s':''))+'</b>'+(n?' : '+r.paires.slice(0,40).map(epNom).join(', ')+(n>40?'…':''):'')+'</p>';
      if(H&&r.deja_bons&&r.deja_bons.length)h+='<p class="sub" style="margin:0 0 6px">✔ Couche déjà en synchro parfaite, écarté'+(r.deja_bons.length>1?'s':'')+' : '+r.deja_bons.map(epNom).join(', ')+'</p>';
      if(r.seul_base.length)h+='<p class="sub" style="margin:0 0 6px">Sans partenaire dans l\'autre version : '+esc(r.seul_base.slice(0,8).join(' · '))+(r.seul_base.length>8?'…':'')+'</p>';
      if(r.seul_autre.length)h+='<p class="sub" style="margin:0 0 6px">Seulement dans l\'autre version : '+esc(r.seul_autre.slice(0,8).join(' · '))+(r.seul_autre.length>8?'…':'')+'</p>';
      if(n)h+='<p class="sub" style="margin:0 0 10px">'+(H?'Lecture seule : les deux fichiers de chaque épisode sont relus en entier (5 à 10 minutes par épisode en 4K, moins s\'ils ont déjà été lus), puis les pistes sont comparées et vérifiées au son. Rien n\'est modifié à cette étape.':'Lecture seule : chaque paire d\'épisodes est relue une fois (1 à 3 minutes par épisode en 1080p), puis le son est vérifié. Rien n\'est modifié à cette étape.')+'</p><button class="btn primary" data-lotgo="'+K+'">'+(H?'Analyser la saison':'Comparer la saison')+' ('+n+' épisode'+(n>1?'s':'')+')</button>';
      box.innerHTML=h})}
  function lotRecents(K){api('/api/atelier/lots?kind='+LK[K].kind).then(function(l){var box=lq(K,'recents');if(!box)return;if(!l.length){box.innerHTML='';return}
    box.innerHTML='<div class="card"><h2 style="font-size:16px">Saisons récentes</h2><div class="dvbr-l" style="max-height:none">'+l.map(function(x){return '<button class="dvbr-i'+(x.id===LOTS[K].id?' f':'')+'" data-lotopen="'+x.id+'">📺 '+esc(x.serie)+' · '+x.n+' épisodes<small>'+esc(x.base)+' ← '+esc(x.autre)+' · '+fmtDate(x.created)+'</small></button>'}).join('')+'</div></div>'})}
  function lotRefresh(K){var L=LOTS[K],c=$('#'+K+'-lot');if(!L.id||!c||c.hidden||tab!==K)return;
    api('/api/atelier/lot/'+L.id).then(function(s){if(s.error){L.id=null;lq(K,'panel').innerHTML='';return}var k=JSON.stringify(s);if(k===L.vu)return;L.vu=k;L.etat=s;lotRender(K)})}
  function epNom(x){return (x.s?'S'+String(x.s).padStart(2,'0'):'')+'E'+String(x.e).padStart(2,'0')}
  function syncCourt(t){return (t||'').replace(/^Les deux versions sont calées à l'image près, sans décalage\.$/,'Calé à l\'image près').replace(/^L'autre version est décalée de \d+ image\(s\) \(([\d.]+) s\).*$/,'Recalé de $1 s')}
  function lotRender(K){var L=LOTS[K],s=L.etat,box=lq(K,'panel'),H=K==='hyb';if(!s||!box)return;
    var fini=s.episodes.filter(function(e){return e.ana&&(e.ana.status==='done'||e.ana.status==='error')}).length,n=s.episodes.length,ref=s.episodes.filter(function(e){return e.refus}).length;
    var h='<div class="card"><h2 style="font-size:16px;overflow-wrap:anywhere">📺 '+esc(s.base_dir.split('/').slice(-2).join(' / '))+'</h2><p class="sub" style="margin:-4px 0 10px;overflow-wrap:anywhere">'+(H?'Couche et pistes reprises de : ':'Pistes reprises de : ')+esc(s.autre_dir.split('/').slice(-2).join(' / '))+'</p>';
    h+='<p style="margin:0 0 10px">'+(fini<n?'<span class="fzspin"></span> ':'')+'<b>'+fini+' / '+n+'</b> épisodes '+(H?'analysés':'comparés')+' · <span style="color:var(--gain)">'+s.n_ok+' prêts</span>'+(ref?' · <span style="color:var(--bad)">'+ref+' '+(H?'à examiner ou refusé'+(ref>1?'s':''):'refusé'+(ref>1?'s':''))+'</span>':'')+'</p><div class="lot-eps">';
    h+=s.episodes.map(function(e){var a=e.ana,f=e.fab,ic,txt;
      if(!a){ic='·';txt='Pas encore ajouté'}else if(a.status==='queued'){ic='⏳';txt='En attente'}else if(a.status==='running'){ic='<span class="fzspin"></span>';txt=H?'Analyse en cours (couche, puis pistes)':'Comparaison en cours'}
      else if(e.refus||a.status==='error'){ic='⚠';txt=e.refus||a.summary||'Erreur'}else{ic='✔';txt=H?(e.dv||'Prêt')+(e.sync?' · son : '+syncCourt(e.sync).replace(/^Calé à l'image près$/,'calé').replace(/^Recalé de /,'recalé de '):''):(syncCourt(e.sync)||'Prêt')}
      var ft=f?(f.status==='queued'?'⏳ fabrication en attente':f.status==='running'?'fabrication en cours':f.status==='done'&&f.verdict==='FAIT'?(f.mode==='test'?'✔ copie de test prête':'✔ remplacé'):'⚠ '+(f.summary||f.status)):'';
      return '<div class="lot-ep'+(e.refus?' bad':'')+'"><b>'+epNom(e)+'</b><span>'+ic+' '+esc(txt)+(ft?'<small>'+esc(ft).replace('fabrication en cours','<span class="fzspin"></span> fabrication en cours')+'</small>':'')+'</span>'+(a&&a.status==='done'?'<button class="btn sm" data-rep="'+a.id+'">Détails</button>':'')+'</div>'}).join('')+'</div>';
    if(H&&s.ecartes&&s.ecartes.length)h+='<p class="sub" style="margin:8px 0 0">✔ Écarté'+(s.ecartes.length>1?'s':'')+', couche déjà en synchro parfaite : '+s.ecartes.map(epNom).join(', ')+'</p>';
    if(s.n_ok){var row=function(g){var on=L.sel[g.id]!==undefined?L.sel[g.id]:g.coche,bl=g.bloques>=g.n;
        return '<label class="pk-r'+(bl?' off':'')+'"><input type="checkbox" data-lotg="'+esc(g.id)+'"'+(on&&!bl?' checked':'')+(bl?' disabled':'')+'><span class="pk-c"><span class="pk-l"><b>'+(g.type==='audio'?'🔊 ':'💬 ')+esc(g.variante)+(g.force?' · forcés':'')+'</b> · '+esc(g.format)+'</span>'+
          '<span class="pk-tags"><span class="tag mute">'+g.n+' / '+s.n_ok+' épisodes</span>'+(g.mieux?'<span class="tag ok">Meilleure ('+g.mieux+')</span>':'')+(g.bloques?'<span class="tag bad">non recalable sur '+g.bloques+'</span>':'')+'</span>'+(g.avis?'<small>'+esc(g.avis)+'</small>':'')+'</span></label>'};
      var gb=s.groupes.filter(function(g){return g.cote==='base'}),ga=s.groupes.filter(function(g){return g.cote!=='base'});
      if(s.groupes.length)h+='<h4>Pistes à garder pour toute la saison</h4><div class="pk"><div class="pk-g"><div class="pk-t">Saison gardée</div>'+gb.map(row).join('')+'</div><div class="pk-g"><div class="pk-t">'+(H?'Version Dolby Vision':'Autre version')+'</div>'+ga.map(row).join('')+'</div></div>';
      h+='<p class="sub" style="margin:8px 0 0">'+(H?'Chaque épisode prêt reçoit la couche Dolby Vision de l\'autre version'+(s.groupes.length?' et les pistes cochées (un épisode qui n\'a pas une piste cochée est fabriqué sans elle)':', avec les pistes de ta saison')+'. Les épisodes à examiner ou refusés ne sont pas touchés.':'Les cases s\'appliquent à chaque épisode prêt. Un épisode qui n\'a pas une piste cochée est fabriqué sans elle ; un épisode refusé n\'est pas touché.')+'</p><div class="dvacts"><button class="btn" data-lotmake="test">Copies de test ('+s.n_ok+' épisode'+(s.n_ok>1?'s':'')+')</button><button class="btn primary" data-lotmake="replace">Remplacer les '+s.n_ok+' épisode'+(s.n_ok>1?'s':'')+'…</button></div>'}
    box.innerHTML=h+'</div>'}
  function lotGroupes(K){var g=[];$$('#'+LK[K].p+'-panel [data-lotg]').forEach(function(i){if(i.checked)g.push(i.dataset.lotg)});return g}
  var MANQUE={abase:'Choisissez d\'abord le fichier gardé (case 1).',aautre:'Choisissez l\'autre version du film (case 2).',base:'Choisissez d\'abord le fichier de base (case 1).',src:'Choisissez le fichier qui contient le Dolby Vision (case 2).'};
  function manque(k1,k2){return !pick[k1]?k1:!pick[k2]?k2:pick[k1].path===pick[k2].path?'meme':''}
  function phraseManque(m){return m==='meme'?'Les deux cases contiennent le même fichier : changez l\'une des deux.':MANQUE[m]}
  function signaler(m,k2){toast(phraseManque(m));var c=$('#dv-pk-'+(m==='meme'?k2:m));if(!c)return;c.scrollIntoView({block:'center',behavior:'smooth'});c.classList.add('manque');setTimeout(function(){c.classList.remove('manque')},1800)}
  function etatBouton(b,m){b.disabled=false;b.classList.toggle('attend',!!m);b.setAttribute('aria-disabled',m?'true':'false')}
  function updAte(){var b=$('#dv-aana');if(!b)return;var m=manque('abase','aautre');etatBouton(b,m);
    $('#dv-ahint2').textContent=m?phraseManque(m):'Les deux fichiers sont choisis.'}
  function showAte(){var box=$('#dv-ares');if(!box||!pick.abase||!pick.aautre)return;
    var l=ST.jobs.filter(function(j){return j.kind==='atelier'&&j.mode==='analyse'&&j.base===pick.abase.path&&j.src===pick.aautre.path});
    if(!l.length){box.innerHTML='';return}var j=l[0];
    if(j.status==='queued'||j.status==='running'){box.innerHTML='<div class="note"><span class="fzspin"></span> '+(j.status==='running'?'Comparaison en cours : l\'avancement est affiché en haut de la page.':'En attente de son tour dans les travaux.')+'</div>';lastShown.ate=null;return}
    if(lastShown.ate===j.id+'|'+j.finished)return;lastShown.ate=j.id+'|'+j.finished;
    api('/api/dv/job/'+j.id).then(function(d){box.innerHTML=rapport(d);friser()})}
  function tonNiv(n){return {'Sans perte':'ok','Très bonne':'ok','Bonne':'info','Moyenne':'warn','Faible':'bad'}[n]||'mute'}
  function pistesHtml(c,id){if(!c||c.erreur)return '<p class="sub">'+esc((c&&c.erreur)||'Comparaison indisponible.')+'</p>';
    var row=function(x,pf){var a=x.type==='audio';
      return '<label class="pk-r'+(x.bloque?' off':'')+'"><input type="checkbox" data-pk="'+pf+':'+x.id+'"'+(x.coche?' checked':'')+(x.bloque?' disabled':'')+'><span class="pk-c"><span class="pk-l"><b>'+(a?'🔊 ':'💬 ')+esc(x.variante)+(x.force?' · forcés':'')+'</b> · '+esc(x.format||'')+(a?' '+esc(x.canaux||'')+(x.kbps?' · '+x.kbps+' kb/s':''):'')+'</span>'+
        '<span class="pk-tags">'+(a&&x.niveau?'<span class="tag '+tonNiv(x.niveau)+'">'+esc(x.niveau)+'</span>':'')+(x.mieux?'<span class="tag ok">Meilleure</span>':'')+(x.defaut?'<span class="tag mute">par défaut</span>':'')+'</span>'+
        (x.titre?'<small>« '+esc(x.titre)+' »</small>':'')+(x.avis?'<small>'+esc(x.avis)+'</small>':'')+(x.son&&x.son.phrase&&!x.bloque?'<small>🎧 '+esc(x.son.phrase)+'</small>':'')+(x.bloque?'<small class="pk-bad">'+esc(x.bloque)+'</small>':'')+'</span></label>'};
    var grp=function(titre,l,pf){var au=l.filter(function(x){return x.type==='audio'}),st=l.filter(function(x){return x.type!=='audio'});
      return '<div class="pk-g"><div class="pk-t">'+titre+'</div>'+(au.length?'<div class="pk-s">Audio</div>'+au.map(function(x){return row(x,pf)}).join(''):'')+(st.length?'<div class="pk-s">Sous-titres</div>'+st.map(function(x){return row(x,pf)}).join(''):'')+'</div>'};
    return '<div class="pk" data-pistes="'+id+'"><div class="ctl"><div><i class="'+(c.sync.ok?'ok':'bad')+'">'+ICON[c.sync.ok?'ok':'bad']+'</i><div><b>Synchro des deux versions</b>'+esc(c.sync.phrase)+'</div></div></div>'+
      grp('Ton fichier (image gardée)',c.base,'b')+grp('Autre version · '+esc((c.src||'').split('/').pop()),c.autre,'a')+
      '<p class="sub" style="margin:8px 0 0">Après la fabrication, l\'harmonisation remet l\'audio français en premier et applique tes règles de sous-titres (une langue que tes réglages ne gardent pas sera retirée).</p></div>'}
  function pistesChoisies(id){var box=$('[data-pistes="'+id+'"]');if(!box)return null;var b=[],a=[],au=0;
    box.querySelectorAll('[data-pk]').forEach(function(i){if(!i.checked)return;var p=i.dataset.pk.split(':');(p[0]==='b'?b:a).push(+p[1]);if(/🔊/.test(i.parentNode.textContent))au++});
    return {base:b,autre:{ids:a},audio:au}}
  function hybPistes(){document.querySelectorAll('[data-hpistes]:not([data-fait])').forEach(function(el){el.setAttribute('data-fait','1');var id=el.dataset.hpistes;
    api('/api/atelier/hybride/'+id).then(function(c){el.innerHTML='<h4>Pistes audio et sous-titres</h4><p class="sub" style="margin:0 0 8px">Facultatif : tu peux reprendre au passage de meilleures pistes de la source. Par défaut, toutes les pistes de ton fichier sont gardées.</p>'+pistesHtml(c,id)}).catch(function(){el.innerHTML='<h4>Pistes audio et sous-titres</h4><p class="sub">Comparaison indisponible : l\'hybride gardera les pistes de ton fichier.</p>'})})}
  var sq={};   /* 07/12 : seule la réponse de la DERNIÈRE frappe s'affiche (« Wol » arrivé après « Wolverine » montrait des Wolves) */
  function search(k,q){var box=$('[data-pr="'+k+'"]');var n=sq[k]=(sq[k]||0)+1;if(q.trim().length<2){box.innerHTML='';return}
    box.innerHTML='<span class="sub">Recherche…</span>';
    api('/api/dv/search?k='+(k==='aautre'?'src':k)+'&q='+encodeURIComponent(q)).then(function(l){if(n!==sq[k])return;
      if(!l.length){box.innerHTML='<span class="sub">Aucun fichier trouvé (médiathèque, téléchargements, poubelles Sonarr/Radarr, Corbeille de MouFlencoder).</span>';return}
      box.innerHTML=l.map(function(r){var hint=(r.vr?r.vr+' · ':'')+(r.h?r.h+'p · ':'')+fmtMo(r.sz)+' · '+r.o;return '<button data-pick="'+k+'" data-path="'+esc(r.p)+'">'+esc(r.file)+'<small>'+esc(hint)+'</small></button>'}).join('')})}
  /* ---------- navigateur de dossiers (03/12 : choisir un fichier depuis le téléphone, sans taper de chemin) ---------- */
  function sansAcc(s){return (s||'').toLowerCase().normalize('NFD').replace(/[\u0300-\u036f]/g,'')}
  var MV={src:null};
  function srcLib(k){return k==='atelier'?'Pistes reprises de':'Couche prise dans'}   /* l'Atelier ne prend que des pistes, jamais la couche (03/12) */
  function deplacer(src){MV.src=src;var nom=src.split('/').pop();
    $('#dv-mbody').innerHTML='<h3 style="margin:0 0 4px;font-size:17px;line-height:1.35;overflow-wrap:anywhere">📦 Déplacer « '+esc(nom)+' »</h3><p class="sub" style="margin:0 0 10px">Choisissez le dossier de destination. <b>« Mettre ici »</b> range le fichier dans ce dossier ; <b>« Remplacer ce fichier »</b> le met à la place d\'un film déjà présent : l\'ancien part dans la Corbeille (restaurable), avec sa date d\'ajout gardée, le renommage et Emby prévenus.</p><div class="dvbr" data-pb="mv"></div>';
    $('#dv-modal').hidden=false;browse('mv',brLast('mv')||'/mnt/media/Emby-Media/Films 4k')}
  function brLast(k,v){try{if(v===undefined)return localStorage.getItem('mf-dv-br-'+k)||'';localStorage.setItem('mf-dv-br-'+k,v)}catch(e){return ''}}
  function browse(k,dir){var box=$('[data-pb="'+k+'"]');box.hidden=false;
    var cur=box.querySelector('.dvbr-l');(cur||box).insertAdjacentHTML(cur?'afterbegin':'beforeend','<p class="sub dvbr-wait"><span class="fzspin"></span> Ouverture du dossier…</p>');
    api('/api/dv/parcourir?dir='+encodeURIComponent(dir||'')).then(function(r){
      if(r.error){if(dir){brLast(k,'');return browse(k,'')}box.innerHTML='<p class="sub">'+esc(r.error)+'</p>';return}
      brLast(k,r.dir);
      var h='<div class="dvbr-top"><b>📁 '+esc(r.nom)+'</b><button class="btn sm" data-brclose="'+k+'">Fermer</button></div>';
      if(r.chemin)h+='<div class="dvbr-path">'+esc(r.chemin)+'</div>';
      h+='<div class="dvbr-rc">'+r.raccourcis.map(function(x){return '<button class="chip'+(x.p===r.dir?' on':'')+'" data-brdir="'+k+'" data-dir="'+esc(x.p)+'">'+esc(x.n)+'</button>'}).join('')+'</div>'+(r.dossiers.length+r.fichiers.length>12?'<input class="search dvbr-f" type="search" data-brf="'+k+'" placeholder="Filtrer ce dossier ('+(r.dossiers.length+r.fichiers.length)+' éléments)…" aria-label="Filtrer ce dossier">':'')+'<div class="dvbr-l">';
      var dossier=k==='lbase'||k==='lautre'||k==='hbase'||k==='hautre', mv=k==='mv';
      if(mv)h+='<button class="btn primary sm" data-mvici="'+esc(r.dir)+'" style="justify-self:start"'+(r.chemin?'':' disabled')+'>✔ Mettre ici</button>';
      if(dossier)h+='<button class="btn primary sm" data-brpick="'+k+'" data-dir="'+esc(r.dir)+'" data-nb="'+r.fichiers.length+'" style="justify-self:start"'+(r.fichiers.length?'':' disabled')+'>✔ Choisir ce dossier ('+r.fichiers.length+' vidéo'+(r.fichiers.length>1?'s':'')+')</button>';
      if(r.parent!==null)h+='<button class="dvbr-i up" data-brdir="'+k+'" data-dir="'+esc(r.parent)+'">⬆ Dossier parent</button>';
      h+=r.dossiers.map(function(x){return '<button class="dvbr-i d" data-brdir="'+k+'" data-dir="'+esc(x.p)+'">📁 '+esc(x.n)+'</button>'}).join('');
      h+=r.fichiers.map(function(x){return mv?'<div class="dvbr-i mvrow"><span>🎬 '+esc(x.n)+'<small>'+fmtMo(x.sz)+'</small></span><button class="btn sm" data-mvrep="'+esc(x.p)+'" data-dir="'+esc(r.dir)+'"'+(MV.src===x.p?' disabled':'')+'>Remplacer ce fichier</button></div>':dossier?'<div class="dvbr-i">🎬 '+esc(x.n)+'<small>'+fmtMo(x.sz)+'</small></div>':'<button class="dvbr-i f" data-pick="'+k+'" data-path="'+esc(x.p)+'">🎬 '+esc(x.n)+'<small>'+fmtMo(x.sz)+' · ajouté le '+fmtDate(x.mt)+'</small></button>'}).join('');
      if(!r.dossiers.length&&!r.fichiers.length)h+='<p class="sub" style="margin:6px 2px">Aucun dossier ni fichier vidéo ici.</p>';
      h+='<p class="sub dvbr-vide" style="margin:6px 2px" hidden>Rien ne correspond à ce filtre.</p>';
      if(r.trop)h+='<p class="sub" style="margin:6px 2px">Dossier immense : seuls les 5 000 premiers éléments sont affichés, utilisez le filtre.</p>';
      box.innerHTML=h+'</div>';var l=box.querySelector('.dvbr-l');if(l)l.scrollTop=0;
      var f=box.querySelector('.dvbr-f');if(f)f.addEventListener('input',function(){var q=sansAcc(f.value.trim()),n=0;
        box.querySelectorAll('.dvbr-l .dvbr-i:not(.up)').forEach(function(x){var ok=!q||sansAcc(x.textContent).indexOf(q)>=0;x.hidden=!ok;if(ok)n++});
        box.querySelector('.dvbr-vide').hidden=n>0;l.scrollTop=0})}).catch(function(){box.innerHTML='<p class="sub">Dossier illisible pour le moment.</p>'})}
  function choose(k,path){var pb=$('[data-pb="'+k+'"]');if(pb)pb.hidden=true;var c=$('[data-pc="'+k+'"]');$('[data-pr="'+k+'"]').innerHTML='';c.innerHTML='<div class="chosen"><span class="sub">Lecture des informations…</span></div>';
    api('/api/dv/probe?path='+encodeURIComponent(path)).then(function(s){
      if(s.error){c.innerHTML='<div class="note warn">'+esc(s.error)+'</div>';pick[k]=null;updAnalyse();return}
      pick[k]=s;c.innerHTML=chosenBox(k,s);updAnalyse();showPair();updAte();showAte()})}
  function chosenBox(k,s){var ch=[];
    ch.push('<span class="tag mute">'+esc((s.codec||'?').toUpperCase())+'</span>');ch.push('<span class="tag mute">'+s.w+'×'+s.h+'</span>');
    ch.push('<span class="tag mute">'+(frac(s.fps)||0).toFixed(3).replace('.',',')+' i/s</span>');
    ch.push(s.transfer==='smpte2084'?'<span class="tag info">HDR10'+(s.mast_max?' · '+Math.round(s.mast_max)+' nits':'')+'</span>':'<span class="tag warn">'+esc(s.transfer||'SDR')+'</span>');
    ch.push(s.dv?'<span class="tag '+(s.dv===5?(k==='src'?'warn':'bad'):'ok')+'">Dolby Vision '+s.dv+(s.dv_compat!=null?'.'+s.dv_compat:'')+'</span>':'<span class="tag mute">sans Dolby Vision</span>');
    if(s.hdr10plus)ch.push('<span class="tag info">HDR10+</span>');
    ch.push('<span class="tag mute">'+fmtMin(s.dur*23.976)+'</span>');ch.push('<span class="tag mute">'+fmtMo(s.size/1048576)+'</span>');
    var warn='';
    if(k==='base'&&s.codec!=='hevc')warn='Une couche ne peut être injectée que dans du HEVC.';
    else if(k==='base'&&s.transfer!=='smpte2084')warn='La base doit être en HDR10.';
    else if(k==='src'&&!s.dv)warn='Ce fichier n\'a pas de couche Dolby Vision.';
    else if(k==='src'&&s.dv===5)warn='Profil 5 : sa couche sera convertie en 8.1 ; ses couleurs ne pouvant pas être comparées, regarde la copie de test sur la télé.';
    else if(k==='base'&&s.dv)warn='Ce fichier a déjà une couche : elle sera remplacée. Pour simplement la vérifier, utilisez « Contrôler mes Dolby Vision ».';
    return '<div class="chosen"><div class="fn">'+esc(s.file)+'</div><div class="pth">'+esc(s.path)+'</div><div class="chips2">'+ch.join('')+'</div>'+(warn?'<div class="note warn" style="padding:8px 10px">'+esc(warn)+'</div>':'')+'<div style="display:flex;gap:6px;flex-wrap:wrap"><button class="btn sm" data-unpick="'+k+'">Changer</button><button class="btn sm" data-move="'+esc(s.path)+'">📦 Déplacer…</button></div></div>'}
  function updAnalyse(){var m=manque('base','src');etatBouton($('#dv-analyse'),m);
    $('#dv-ahint').textContent=m?phraseManque(m):'Les deux fichiers sont choisis.';
    try{localStorage.setItem('mf-dv-pick',JSON.stringify({base:pick.base&&pick.base.path,src:pick.src&&pick.src.path}))}catch(e){}}
  function pairJobs(){if(!pick.base||!pick.src)return [];return ST.jobs.filter(function(j){return j.kind==='hybrid'&&j.base===pick.base.path&&j.src===pick.src.path})}
  function showPair(){var box=$('#dv-hres');if(!box)return;var l=pairJobs();
    if(!l.length){box.innerHTML='';return}
    var j=l[0];
    if(j.status==='queued'||j.status==='running'){box.innerHTML='<div class="note">'+(j.status==='running'?'Analyse en cours : suivez l\'avancement en haut de la page.':'En attente : '+(KIND[j.kind])+' '+MODE[j.mode]+'.')+'</div>';return}
    var fini=l.filter(function(x){return x.status==='done'||x.status==='error'})[0];if(!fini){box.innerHTML='';return}
    if(lastShown.pair===fini.id+'|'+fini.finished)return;lastShown.pair=fini.id+'|'+fini.finished;
    api('/api/dv/job/'+fini.id).then(function(d){box.innerHTML=rapport(d);friser()})}

  /* ---------- rapport ---------- */
  function rapport(d){var r=d.result||{}, tone=d.status==='error'?'bad':(d.tone||'mute'), h='<div class="dvrep">';
    var titre=d.status==='error'?'Erreur':(d.label||d.status);
    h+='<div class="verdict '+tone+'"><div class="vic">'+(ICON[tone]||'·')+'</div><div class="vt"><b>'+esc(titre)+'</b><span>'+esc(d.summary||'')+'</span></div></div>';
    if(d.kind==='hybrid'&&r.inverser)h+='<div class="note" style="margin:12px 0;border-color:var(--accent)"><b>💡 Mieux qu\'un hybride :</b> la source a exactement la même image que ton fichier (même encodage) et sa couche Dolby Vision est bien calée. Garde-la, et reprends-y tes pistes (VO, VF, sous-titres, coréen) : l\'image ne change pas d\'un pixel. Ensuite, « 📦 Déplacer ce fichier… » la met à la place de ton fichier.<div style="margin-top:10px"><button class="btn primary" data-inverser="1" data-ib="'+esc(r.inverser.base)+'" data-ia="'+esc(r.inverser.autre)+'">Comparer les pistes dans ce sens</button></div></div>';
    if(d.gene){h+='<div class="ctl"><div><i class="'+d.gene.tone+'">'+ICON[d.gene.tone]+'</i><div><b>Faut-il chercher une autre version ?</b>'+esc(d.gene.texte)+'</div></div></div>'}
    if(r.controles&&r.controles.length){h+='<div class="ctl">'+r.controles.map(function(c){return '<div><i class="'+c.etat+'">'+ICON[c.etat]+'</i><div><b>'+esc(c.nom)+'</b>'+esc(c.texte)+'</div></div>'}).join('')+'</div>'}
    var a=r.synchro;
    if(a&&a.segments&&a.segments.length&&d.verdict!=='INCOMPATIBLE'){   /* une couche qui ne correspond pas n'a pas de « décalage » qui ait un sens */
      h+='<h4>Synchro, morceau par morceau</h4><div class="tblwrap"><table><thead><tr><th>Partie du film</th><th>Décalage</th><th class="r">Plans pile</th></tr></thead><tbody>';
      a.segments.forEach(function(s){var dd=s.d;var t=dd===0?'aucun':(dd>0?'couche en avance de '+dd+' image'+(dd>1?'s':''):'couche en retard de '+(-dd)+' image'+(dd<-1?'s':''));
        h+='<tr><td>'+fmtMin(s.debut)+' → '+fmtMin(s.fin)+'</td><td>'+esc(t)+'</td><td class="r">'+Math.round(s.pile*100)+' %</td></tr>'});
      h+='</tbody></table></div><p class="sub" style="margin:8px 0 0">Couche : '+a.n_couche+' images · vidéo : '+a.n_video+' images · '+a.n_plans+' plans annoncés, '+a.n_coupes+' coupes détectées'+(a.images_sans_donnees?' · '+a.images_sans_donnees+' image(s) recopiée(s)':'')+(a.images_ignorees?' · '+a.images_ignorees+' image(s) de couche ignorée(s)':'')+'.</p>'}
    else if(a&&a.phrase&&!(r.controles||[]).length){h+='<h4>Synchro</h4><p style="margin:0">'+esc(a.phrase)+'</p>'}
    if(r.couleurs&&r.couleurs.Y){var c=r.couleurs;h+='<h4>Étalonnage (base − source, sur 1023)</h4><div class="tblwrap"><table><thead><tr><th></th><th class="r">Écart médian</th><th class="r">90 % des images</th></tr></thead><tbody>'+
      [['Luminosité','Y'],['Bleu ↔ jaune','U'],['Rouge ↔ vert','V']].map(function(x){var v=c[x[1]];return '<tr><td>'+x[0]+'</td><td class="r mono">'+(v[0]>0?'+':'')+v[0].toFixed(1)+'</td><td class="r mono">'+v[1].toFixed(1)+' à '+v[2].toFixed(1)+'</td></tr>'}).join('')+'</tbody></table></div>'}
    if(r.couche){h+='<h4>Couche Dolby Vision</h4><p class="sub" style="margin:0">Profil '+esc(r.couche.profile)+' · '+esc(r.couche.dm||'')+' · '+r.couche.shots+' plans · écran : '+esc(r.couche.mastering||'?')+(r.couche.l5?' · zone active '+esc(r.couche.l5):'')+'</p>'}
    if(d.kind==='atelier'&&d.mode==='analyse'&&d.status==='done'&&r.pistes)h+='<h4>Pistes</h4>'+pistesHtml(r.pistes,d.id);
    if(d.kind==='hybrid'&&d.mode==='analyse'&&d.status==='done'&&(d.verdict==='HYBRIDE_OK'||d.verdict==='HYBRIDE_ATTENTION')&&d.id)h+='<div class="dvpistes" data-hpistes="'+d.id+'"><h4>Pistes audio et sous-titres</h4><p class="sub" style="margin:0"><span class="fzspin"></span> Je compare les pistes des deux fichiers et je vérifie la synchro au son (quelques secondes)…</p></div>';
    h+=hdrHtml(d,r);
    if(d.id&&(d.kind==='check'||d.kind==='fix')&&d.status==='done'&&r.cache)h+='<div class="dvfrise" data-frise="'+d.id+'" data-v="'+esc(d.verdict||'')+'" data-pl="'+(r.planche?1:0)+'"><h4>Preuve à l\'œil</h4><p class="sub" style="margin:0"><span class="fzspin"></span> Préparation de la frise…</p></div>';
    if(r.fin_images&&d.id){var fe=r.fin_images,fps=((r.base||{}).fps||'').split('/'),fp=fps.length===2?(+fps[0]/+fps[1]):(+fps[0]||23.976);
      var pg=r.passage;h+='<h4>Le passage décalé</h4><p class="sub" style="margin:0 0 8px">Images prises dans le passage décalé, à partir de '+esc(hms(fe.debut,fp))+'. '+(pg?(pg.generique?'<b style="color:var(--gain)">✓ Reconnu comme générique</b> ('+pg.nb_generique+' images sur 4 : texte clair sur fond noir) : pas gênant, un générique a trop peu de changements de plan pour juger la synchro.':'<b>Pas reconnu comme générique</b> ('+pg.nb_generique+' image(s) sur 4) : regarde si ces images montrent de vraies scènes.'):'Si ces images montrent le générique (texte sur fond noir), ce n\'est pas gênant.')+'</p><a href="/api/dv/planche/'+d.id+'?fin=1" target="_blank" rel="noopener" title="Ouvrir en grand"><img src="/api/dv/planche/'+d.id+'?fin=1" alt="Quatre images de la fin du film" style="width:100%;max-width:980px;border-radius:10px;border:1px solid var(--line)" loading="lazy"></a><p class="sub" style="margin:4px 0 0">Toucher l\'image pour l\'ouvrir en grand.</p>'}
    if(r.verification){var v=r.verification;h+='<h4>Contrôle du fichier fabriqué</h4>'+(v.ok?'<p style="margin:0;color:var(--gain)">✓ Même vidéo, même durée, mêmes pistes ; la nouvelle couche tombe pile sur les coupes, sans décalage, sur tout le film.</p>':'<p style="margin:0;color:var(--bad)">✕ '+esc(v.problemes.join(' ; '))+'</p>')}
    if(r.harmonisation){var hn=/NON/.test(r.harmonisation);h+='<h4>Pistes audio et sous-titres</h4><p style="margin:0;color:var('+(hn?'--warn':'--gain')+')">'+(hn?'⚠ ':'✓ ')+esc(r.harmonisation.charAt(0).toUpperCase()+r.harmonisation.slice(1))+'</p>'}
    if(r.livraison&&r.livraison.livre){h+='<h4>Résultat</h4><p style="margin:0;word-break:break-all">'+esc(r.livraison.livre)+(r.livraison.corbeille?'<br><span class="sub">Original en Corbeille (restaurable depuis la page Corbeille).</span>':'')+'</p>'}
    h+=actions(d)+'</div>';return h}
  /* ---------- réglages HDR, lumière réelle et graphiques (21/12) ---------- */
  function hdrHtml(d,r){var h='',v=r.verification||{};
    if(r.hdr&&r.hdr.length)h+='<h4>Réglages HDR et lumière</h4><div class="ctl">'+r.hdr.map(function(c){return '<div><i class="'+c.etat+'">'+(ICON[c.etat]||'·')+'</i><div><b>'+esc(c.nom)+'</b>'+esc(c.texte)+'</div></div>'}).join('')+'</div>';
    if(v.reglages)h+='<h4>Réglages de la couche fabriquée</h4><div class="ctl"><div><i class="'+(v.reglages.ok?'ok':'bad')+'">'+(v.reglages.ok?ICON.ok:ICON.bad)+'</i><div>'+esc(v.reglages.texte)+'</div></div></div>';
    if(d.lum)h+='<h4>Lumière réelle de l\'image</h4><div class="dvlum" data-lum="'+d.id+'" data-cll="'+esc((r.base||{}).maxcll||'')+'"><p class="sub">Chargement de la courbe…</p></div>';
    if(d.graphs&&d.graphs.length){h+='<h4>Graphiques'+(d.graphs[0].livre?' de la couche du fichier fabriqué':' de la couche')+'</h4><div class="dvgs">'+d.graphs.map(function(g){
      return '<details class="dvg" data-g="/api/dv/graphe/'+d.id+'/'+esc(g.nom)+'"><summary>'+esc(g.titre)+'</summary></details>'}).join('')+'</div>'}
    else if(d.graphs_perdus)h+='<p class="sub" style="margin:12px 0 0">Graphiques de la couche : mesures effacées du cache (après 10 jours). Recontrôle le fichier pour les revoir.</p>';
    return h}
  function graphes(){document.querySelectorAll('details.dvg:not([data-fait])').forEach(function(el){el.setAttribute('data-fait','1');
      el.addEventListener('toggle',function(){if(!el.open||el.querySelector('.dvgi'))return;var u=el.dataset.g,b=document.createElement('div');b.className='dvgi';
        b.innerHTML='<p class="sub">Tracé du graphique…</p>';el.appendChild(b);var im=new Image();im.alt=el.querySelector('summary').textContent;
        im.onload=function(){b.innerHTML='';var a=document.createElement('a');a.href=u;a.target='_blank';a.rel='noopener';a.appendChild(im);b.appendChild(a);
          var t=document.createElement('p');t.className='sub';t.textContent='Toucher l\'image pour l\'ouvrir en grand.';b.appendChild(t)};
        im.onerror=function(){b.innerHTML='<p class="sub">Graphique indisponible (mesures effacées du cache : recontrôle le fichier).</p>'};im.src=u})});
    document.querySelectorAll('.dvlum:not([data-fait])').forEach(function(el){el.setAttribute('data-fait','1');
      api('/api/dv/graphe/'+el.dataset.lum+'/lum').then(function(x){if(!x||!x.courbe){el.innerHTML='<p class="sub">Courbe indisponible.</p>';return}
        el._c=x.courbe;lumSvg(el)}).catch(function(){el.innerHTML='<p class="sub">Courbe indisponible.</p>'})})}
  var PQ=function(n){var y=Math.pow(Math.max(n,0)/10000,0.1593017578125);return Math.pow((0.8359375+18.8515625*y)/(1+18.6875*y),78.84375)};
  function lumSvg(el){var C=el._c,W=Math.max(280,el.clientWidth||600),H=W<500?200:240,L=W<500?40:48,R=10,T=12,B=26,pw=W-L-R,ph=H-T-B;
    var tmax=C[C.length-1][0]||1,top=1000,mx=0;C.forEach(function(p){if(p[1]>mx)mx=p[1]});[1000,2000,4000,10000].some(function(v){top=v;return mx<=v});
    var X=function(t){return L+pw*t/tmax},Y=function(n){return T+ph*(1-PQ(n)/PQ(top))};
    var ln=function(k){return C.map(function(p,i){return (i?'L':'M')+X(p[0]).toFixed(1)+' '+Y(p[k]).toFixed(1)}).join('')};
    var s='<svg width="'+W+'" height="'+H+'" role="img" aria-label="Lumière mesurée sur l\'image, en nits, au fil du film">';
    var der=1e9;[0.1,1,10,100,400,1000,2000,4000,10000].filter(function(v){if(v>top||der-Y(v)<14)return false;der=Y(v);return true}).forEach(function(v){var y=Y(v).toFixed(1);
      s+='<line x1="'+L+'" x2="'+(W-R)+'" y1="'+y+'" y2="'+y+'" stroke="var(--line-soft)"/><text x="'+(L-6)+'" y="'+(+y+4)+'" text-anchor="end" font-size="11" fill="var(--fg3)">'+v+'</text>'});
    var pas=[60,300,600,900,1800,3600,7200].filter(function(v){return tmax/v<=pw/62})[0]||7200;for(var t=0;t<=tmax;t+=pas)s+='<text x="'+X(t).toFixed(1)+'" y="'+(H-8)+'" text-anchor="middle" font-size="11" fill="var(--fg3)">'+fmtT(t)+'</text>';
    s+='<path d="'+ln(2)+'L'+X(tmax).toFixed(1)+' '+Y(0)+'L'+L+' '+Y(0)+'Z" fill="var(--info)" fill-opacity=".28" stroke="none"/>';
    s+='<path d="'+ln(2)+'" fill="none" stroke="var(--info)" stroke-width="1.2"/><path d="'+ln(1)+'" fill="none" stroke="var(--accent)" stroke-width="1.2"/>';
    var cll=+el.dataset.cll;if(cll>0&&cll<=top){var yc=Y(cll).toFixed(1);s+='<line x1="'+L+'" x2="'+(W-R)+'" y1="'+yc+'" y2="'+yc+'" stroke="var(--fg2)" stroke-dasharray="4 3"/>'+
      '<text x="'+(L+6)+'" y="'+(yc-5)+'" font-size="11" fill="var(--fg)" stroke="var(--panel)" stroke-width="3" paint-order="stroke">MaxCLL annoncé : '+cll+' nits</text>'}
    s+='<line class="lx" x1="0" x2="0" y1="'+T+'" y2="'+(T+ph)+'" stroke="var(--fg2)" visibility="hidden"/><rect x="'+L+'" y="'+T+'" width="'+pw+'" height="'+ph+'" fill="transparent"/></svg>';
    el.innerHTML='<div class="lumlg"><span><i style="background:var(--accent)"></i>Pic de l\'image</span><span><i style="background:var(--info)"></i>Moyenne de l\'image</span></div>'+
      '<div class="lumbox">'+s+'<div class="lumtip" hidden></div></div><p class="sub" style="margin:6px 0 0">Nits, échelle de l\'œil (PQ). Une image mesurée par seconde ; chaque point garde la plus lumineuse de son instant.</p>';
    var sv=el.querySelector('svg'),tip=el.querySelector('.lumtip'),lx=sv.querySelector('.lx');
    var bouge=function(ev){var bx=sv.getBoundingClientRect(),x=(ev.touches?ev.touches[0].clientX:ev.clientX)-bx.left;if(x<L||x>W-R){tip.hidden=true;lx.setAttribute('visibility','hidden');return}
      var t=(x-L)/pw*tmax,i=Math.min(C.length-1,Math.max(0,Math.round(t/tmax*(C.length-1)))),p=C[i];
      lx.setAttribute('x1',X(p[0]));lx.setAttribute('x2',X(p[0]));lx.setAttribute('visibility','visible');
      tip.innerHTML='<b>'+fmtT(p[0])+'</b><br>Pic : '+Math.round(p[1])+' nits<br>Moyenne : '+Math.round(p[2])+' nits';tip.hidden=false;
      tip.style.left=Math.min(W-130,Math.max(0,X(p[0])+8))+'px'};
    sv.addEventListener('mousemove',bouge);sv.addEventListener('touchmove',bouge,{passive:true});sv.addEventListener('touchstart',bouge,{passive:true});
    sv.addEventListener('mouseleave',function(){tip.hidden=true;lx.setAttribute('visibility','hidden')})}
  function fmtT(t){t=Math.round(t);var h=Math.floor(t/3600),m=Math.floor(t%3600/60);return h?h+' h '+String(m).padStart(2,'0'):m+' min'}
  /* ---------- preuve à l'œil (03/12) : frise du temps + images avec verdict ---------- */
  function hms(n,fps){var s=Math.floor(n/fps),h=Math.floor(s/3600),m=Math.floor(s%3600/60);return (h?h+' h ':'')+String(m).padStart(h?2:1,'0')+' min '+String(s%60).padStart(2,'0')+' s'}
  function friser(){hybPistes();graphes();document.querySelectorAll('[data-frise]:not([data-fait])').forEach(function(el){el.setAttribute('data-fait','1');
    api('/api/dv/frise/'+el.dataset.frise).then(function(f){el.innerHTML=friseHtml(f,el.dataset.v,el.dataset.frise,el.dataset.pl==='1');if(f.ok&&f.planche&&f.planche.length&&el.dataset.pl==='1'&&el.querySelector('.fz-rows'))imagesFrise(el,f,el.dataset.frise)}).catch(function(){el.innerHTML='<h4>Preuve à l\'œil</h4><p class="sub" style="margin:0">Frise indisponible pour le moment.</p>'})})}
  function friseHtml(f,v,id,pl){var h='<h4>Preuve à l\'œil</h4>';
    if(!f.ok)return h+'<p class="sub" style="margin:0 0 8px">'+esc(f.raison||'Frise indisponible.')+'</p>'+(pl?'<img src="/api/dv/planche/'+id+'" alt="Images autour des repères" style="width:100%;border-radius:10px;border:1px solid var(--line)" loading="lazy">':'');
    var pct=Math.round(f.pile*100),quoi=f.quoi==='reperes'?'repères de plan':'changements de luminosité',bon=pct>=60,ton,txt;
    if(v==='DECALE'||v==='VARIABLE'){ton='warn';txt='La couche suit l\'image, mais tous ses traits sont décalés du même écart : elle est en avance ou en retard (voir plus haut). C\'est réparable.'}
    else if(v==='GENEREE'){ton='ok';txt='La couche ne change presque jamais de réglage : peu de traits en bas. Elle ne gêne pas, mais elle n\'apporte presque rien.'}
    else if(bon){ton='ok';txt='Les traits tombent ensemble : la couche change la luminosité au moment où l\'image change de plan ('+pct+' % pile).'}
    else{ton='bad';txt='Les traits tombent à côté : la couche change la luminosité en pleine scène. Seulement '+pct+' % de ses '+quoi+' tombent sur un vrai changement de plan.'}
    h+='<div class="fz-verdict '+ton+'">'+(ton==='ok'?'✔ ':ton==='bad'?'✘ ':'≈ ')+esc(txt)+'</div>';
    h+='<p class="sub fz-legende"><b>Comment lire :</b> chaque bande montre 12 secondes du film. <b>En haut</b>, un trait blanc = l\'image change de plan. <b>En bas</b>, un trait = la couche change '+(f.quoi==='reperes'?'de repère de plan':'la luminosité')+' : <span class="fz-g">vert</span> s\'il tombe pile sur un changement de plan, <span class="fz-r">rouge</span> sinon. Une bonne couche : des traits verts juste sous les traits blancs.</p>';
    f.fenetres.forEach(function(w){var W=w.fin-w.debut,x=function(p){return (p/W*1000).toFixed(1)};
      var haut=w.coupes.map(function(p){return '<line x1="'+x(p)+'" x2="'+x(p)+'" y1="3" y2="25" class="fz-c"/>'}).join('');
      var bas=w.couche.map(function(c){return '<line x1="'+x(c[0])+'" x2="'+x(c[0])+'" y1="35" y2="57" class="'+(c[1]?'fz-ok':'fz-ko')+'"/>'}).join('');
      h+='<div class="fz-bande"><div class="fz-t"><span>'+hms(w.debut,f.fps)+'</span><span>'+(w.n?w.pile+' sur '+w.n+' tombent pile':'aucun changement de la couche ici')+'</span></div>'+
        '<div class="fz-grille"><div class="fz-lib"><span>Image</span><span>Couche</span></div><svg viewBox="0 0 1000 60" preserveAspectRatio="none" role="img" aria-label="Frise de 12 secondes"><rect x="0" y="0" width="1000" height="28" class="fz-fond"/><rect x="0" y="32" width="1000" height="28" class="fz-fond"/>'+haut+bas+'</svg></div></div>'});
    if(pl&&!bon)h+='<div class="fz-imgs"><p class="sub" style="margin:12px 0 6px"><b>En images :</b> à gauche l\'image juste avant, à droite l\'image où la couche change de réglage. Si c\'est la même scène des deux côtés, la couche se trompe.</p><div class="fz-rows"><span class="fzspin"></span></div></div>';
    return h}
  function imagesFrise(el,f,id){var url='/api/dv/planche/'+id,im=new Image();im.onload=function(){   /* planche : mosaïque 2 colonnes, 6 px de séparation rouge */
      var N=f.nb_lignes||f.planche.length,P=6,W=im.naturalWidth,H=im.naturalHeight,w=(W-P)/2,hh=(H-(N-1)*P)/N,box=el.querySelector('.fz-rows');if(!box||w<=0||hh<=0)return;
      var cell=function(c,k,lib){var px=c*(w+P)/(W-w)*100,py=N>1?k*(hh+P)/(H-hh)*100:0;
        return '<div><div class="fz-cl">'+lib+'</div><div class="fz-img" style="aspect-ratio:'+(w/hh).toFixed(3)+';background-image:url('+url+');background-size:'+(W/w*100).toFixed(3)+'% '+(H/hh*100).toFixed(3)+'%;background-position:'+px.toFixed(3)+'% '+py.toFixed(3)+'%"></div></div>'};
      box.innerHTML=f.planche.map(function(p,k){
        return '<div class="fz-row"><div class="fz-rt">À '+hms(p.n,f.fps)+'</div><div class="fz-pair">'+cell(0,k,'Juste avant')+cell(1,k,'La couche change ici')+'</div><div class="fz-badge '+(p.ok?'ok':'bad')+'">'+(p.ok?'✔ L\'image change bien de plan ici':'✘ Même plan des deux côtés : la luminosité change en pleine scène')+'</div></div>'}).join('')};
    im.onerror=function(){var b=el.querySelector('.fz-imgs');if(b)b.remove()};im.src=url}
  function actions(d){if(d.status!=='done')return '';var b=[];
    if(d.kind==='hybrid'&&d.mode==='analyse'){
      if(d.verdict==='HYBRIDE_OK'||d.verdict==='HYBRIDE_ATTENTION'){
        if(d.verdict==='HYBRIDE_ATTENTION')b.push('<label class="force"><input type="checkbox" data-force="'+d.id+'"> J\'ai lu les réserves ci-dessus et je veux fabriquer quand même.</label>');
        b.push('<button class="btn" data-make="test" data-id="'+d.id+'">Fabriquer une copie de test</button>');
        b.push('<button class="btn primary" data-make="replace" data-id="'+d.id+'">Fabriquer et remplacer la base…</button>')}}
    var lv=(d.result||{}).livraison;if(d.verdict==='FAIT'&&lv&&lv.livre&&d.kind!=='deplacer')b.push('<button class="btn" data-move="'+esc(lv.livre)+'">📦 Déplacer ce fichier…</button>');
    if(d.kind==='atelier'&&d.mode==='analyse'&&d.verdict==='ATELIER_OK'){
      b.push('<button class="btn" data-amake="test" data-id="'+d.id+'">Fabriquer une copie de test</button>');
      b.push('<button class="btn primary" data-amake="replace" data-id="'+d.id+'">Fabriquer et remplacer…</button>')}
    var hp=(d.result||{}).hdr10plus;
    if((d.kind==='check'&&hp&&hp.sur_coupes>=0.6&&d.verdict!=='OK'&&d.verdict!=='DECALE'&&d.verdict!=='VARIABLE')||(d.kind==='gen'&&d.verdict==='GEN_OK')){
      b.push('<button class="btn" data-gen="test" data-path="'+esc(d.base)+'">Générer la couche depuis le HDR10+ (copie de test)</button>');
      b.push('<button class="btn primary" data-gen="replace" data-path="'+esc(d.base)+'">Générer et remplacer…</button>')}
    if(d.kind==='check'&&d.verdict==='INCOMPATIBLE'&&(d.result||{}).base&&d.result.base.dv===8&&d.result.base.dv_compat===1){
      b.push('<button class="btn" data-strip="test" data-path="'+esc(d.base)+'">Enlever la couche (copie de test)</button>');
      b.push('<button class="btn" data-strip="replace" data-path="'+esc(d.base)+'">Enlever la couche et remplacer…</button>')}
    if(d.kind==='check'&&(d.verdict==='DECALE'||d.verdict==='VARIABLE')){
      b.push('<button class="btn" data-fix="test" data-path="'+esc(d.base)+'">Réparer en copie de test</button>');
      b.push('<button class="btn primary" data-fix="replace" data-path="'+esc(d.base)+'">Réparer et remplacer…</button>')}
    return b.length?'<div class="dvacts">'+b.join('')+'</div>':''}
  function openReport(id){api('/api/dv/job/'+id).then(function(d){if(d.error){toast('Détails effacés de l\'historique');return}
    $('#dv-mbody').innerHTML='<h3 style="margin:0 0 4px;word-break:break-word">'+esc(KIND[d.kind]+' · '+d.base.split('/').pop())+'</h3>'+(d.src?'<p class="sub" style="margin:0 0 12px;word-break:break-word">'+srcLib(d.kind)+' : '+esc(d.src.split('/').pop())+'</p>':'<div style="height:8px"></div>')+rapport(d);
    $('#dv-modal').hidden=false;friser()})}

  /* ---------- contrôle de la médiathèque ---------- */
  function buildCtl(){
    $('#dv-p-ctl').innerHTML='\
<div class="note" style="margin-bottom:14px">Le contrôle lit chaque fichier <b>sans rien modifier</b> (≈ 3 min par épisode, ≈ 6 à 10 min par film 4K) et vérifie que la couche Dolby Vision tombe pile sur les changements de plan de l\'image. Une couche décalée se répare en un clic, fichier par fichier ou toute une série d\'un coup (bouton « Réparer les … décalés ») : le fichier n\'est remplacé qu\'après un contrôle complet, l\'original part en Corbeille et les pistes sont harmonisées au passage.</div>\
<div class="kpis" id="dv-kpi"></div>\
<div class="tools" style="margin-top:14px"><input class="search" id="dv-lq" type="text" placeholder="Rechercher une série ou un film" aria-label="Rechercher"><div class="seg" id="dv-lf"></div></div>\
<div id="dv-lv"></div>\
<div class="tools qsel" id="dv-lbar"><button class="btn sm" id="dv-lall">Tout cocher (filtre actuel)</button><div class="qbtns"><div class="qbar-top"><b id="dv-ln2"></b><span class="sub" id="dv-lsel2"></span></div><div class="qgrid"><button class="btn sm" id="dv-lnone">Tout décocher</button><button class="btn sm" id="dv-lgo1" disabled title="Les fichiers cochés passent devant tout ce qui attend">Contrôler en priorité</button><button class="btn sm primary" id="dv-lgo" disabled>Contrôler la sélection</button></div></div><button class="btn sm primary" id="dv-lfixall" hidden></button><span class="sub" id="dv-lsel"></span></div>\
<div class="tblwrap"><table><thead><tr><th style="width:32px"></th><th>Fichier et résultat</th><th class="r">Taille</th><th>État et actions</th></tr></thead><tbody id="dv-lb"><tr><td colspan="4" class="sub">Chargement…</td></tr></tbody></table></div>';
    var tq;$('#dv-lq').addEventListener('input',function(){clearTimeout(tq);tq=setTimeout(function(){libQ=$('#dv-lq').value.trim().toLowerCase();renderLib();versions($('#dv-lq').value)},250)});
  }
  var FILT=[['all','Tous'],['todo','Non contrôlés'],['rep','Réparés'],['bad','Problèmes'],['ok','Bons'],['cote','De côté']];
  function pb(x){return ['MONTAGE','INCOMPATIBLE','INCERTAIN'].indexOf(x.v)>=0}
  function fOk(x){if(libF==='todo')return !x.v;if(libF==='rep')return !!x.rep;if(libF==='bad')return pb(x)&&!x.cote;if(libF==='cote')return !!x.cote;if(libF==='ok')return x.v==='OK'||x.v==='GENEREE';return true}
  function loadLib(){api('/api/dv/library').then(function(l){LIBD=l;renderLib()})}
  function visibles(){return (LIBD||[]).filter(function(x){return fOk(x)&&(!libQ||(x.n+' '+x.file).toLowerCase().indexOf(libQ)>=0)})}
  function renderLib(){if(!LIBD)return;
    var n=LIBD.length,c=0,ok=0,fx=0,bd=0,rp=0;LIBD.forEach(function(x){if(x.rep)rp++;if(x.v){c++;if(x.v==='OK'||x.v==='GENEREE')ok++;else if(x.v==='DECALE'||x.v==='VARIABLE')fx++;else if(!x.cote)bd++}});
    $('#dv-kpi').innerHTML=[[n,'fichiers Dolby Vision'],[c,'contrôlés'],[ok,'bons, rien à faire'],fx?[fx,'décalés, réparation en attente']:[rp,'réparés automatiquement'],[bd,'problèmes ou douteux']].map(function(k,i){return '<div class="card"><b'+(i===3&&fx?' style="color:var(--warn)"':i===4&&k[0]?' style="color:var(--bad)"':i===2&&k[0]?' style="color:var(--gain)"':'')+'>'+k[0]+'</b><span>'+k[1]+'</span></div>'}).join('');
    $('#dv-lf').innerHTML=FILT.map(function(f){return '<button data-lf="'+f[0]+'" aria-pressed="'+(libF===f[0])+'">'+f[1]+'</button>'}).join('');
    var vis=visibles(), grp={}, ord=[];vis.forEach(function(x){var k=x.c==='films'?'Films · '+x.n:x.n;if(!grp[k]){grp[k]=[];ord.push(k)}grp[k].push(x)});
    var h='';
    ord.slice(0,libMax).forEach(function(k){var l=grp[k], single=l.length===1&&l[0].c==='films';
      if(single){h+=row(l[0],true);return}
      var cnt={};l.forEach(function(x){var t=x.v?x.label:'non contrôlé';cnt[t]=(cnt[t]||0)+1});
      var libres=l.filter(function(x){return !x.v&&!x.q}), allSel=libres.length>0&&libres.every(function(x){return libSel[x.p]}), afx=l.filter(aReparer);
      h+='<tr class="grp" data-grp="'+esc(k)+'"><td><input type="checkbox" data-gsel="'+esc(k)+'"'+(allSel?' checked':'')+(libres.length?'':' disabled title="Tout est déjà contrôlé ou en cours"')+' aria-label="Cocher les fichiers non contrôlés du groupe"></td><td colspan="3">'+(libOpen[k]?'▾ ':'▸ ')+esc(k)+' <span class="sub">· '+l.length+' fichier'+(l.length>1?'s':'')+' · '+Object.keys(cnt).map(function(t){return cnt[t]+' '+t.toLowerCase()}).join(', ')+'</span>'+(afx.length?'<span class="lacts"><button class="btn sm primary" data-fixgrp="'+esc(k)+'">Réparer les '+afx.length+' décalé'+(afx.length>1?'s':'')+'…</button></span>':'')+'</td></tr>';
      if(libOpen[k])l.forEach(function(x){h+=row(x,false)})});
    if(ord.length>libMax)h+='<tr><td colspan="4" style="grid-column:1/-1;text-align:center"><button class="btn sm" id="dv-lmore">Afficher '+Math.min(400,ord.length-libMax)+' de plus</button> <span class="sub">('+(ord.length-libMax)+' groupe'+(ord.length-libMax>1?'s':'')+' restant'+(ord.length-libMax>1?'s':'')+')</span></td></tr>';
    $('#dv-lb').innerHTML=h||'<tr><td colspan="4" class="sub" style="grid-column:1/-1">'+(libQ?'Aucun fichier ne correspond à cette recherche.':libF==='rep'?'Aucun fichier réparé pour l\'instant.':'Aucun fichier pour ce filtre.')+'</td></tr>';
    var tous=vis.filter(aReparer), bf=$('#dv-lfixall');bf.hidden=!tous.length;bf.textContent='Réparer tous les décalés affichés ('+tous.length+')…';
    updSel()}
  function aReparer(x){return (x.v==='DECALE'||x.v==='VARIABLE')&&!x.q}
  function reparerLot(l,titre){if(!l.length){toast('Rien à réparer : tout est déjà réparé ou en cours');return}
    var min=l.reduce(function(a,x){return a+(x.c==='films'?12:5)},0), dur=min>=60?Math.floor(min/60)+' h '+String(min%60).padStart(2,'0'):min+' min';
    modal('Réparer '+l.length+' fichier'+(l.length>1?'s':'')+' ?',titre+' : '+l.length+' fichier'+(l.length>1?'s':'')+' à réparer l\'un après l\'autre (environ '+dur+' en tout, en alternance avec l\'encodage). Chaque fichier n\'est remplacé qu\'après un contrôle complet ; l\'original part dans la Corbeille de MouFlencoder (restaurable) et les pistes sont harmonisées au passage.',
      function(){post('/api/dv/fix_many',{paths:l.map(function(x){return x.p}),confirm:true}).then(function(r){if(r.error)return toast(r.error);toast(r.added+' réparation'+(r.added>1?'s':'')+' ajoutée'+(r.added>1?'s':'')+' aux travaux'+(r.skipped?' · '+r.skipped+' ignorée'+(r.skipped>1?'s':''):''));refresh();loadLib()})},'Réparer et remplacer')}
  function row(x,film){var nm=film?x.file:(x.c==='films'?x.file:'S'+String(x.s||0).padStart(2,'0')+'E'+String(x.e||0).padStart(2,'0')+' · '+x.file);
    var st=x.q?'<span class="tag run">En file</span>':(x.v?'<span class="tag '+x.tone+'">'+esc(x.label)+'</span>':'<span class="tag mute">Non contrôlé</span>');
    var act=[];if(x.job)act.push('<button class="btn sm" data-rep="'+x.job+'">Détails</button>');
    if(pb(x)&&!x.q)act.push(x.cote?'<button class="btn sm" data-dvcote="'+esc(x.cle)+'" data-on="0">Remettre</button>':'<button class="btn sm" data-dvcote="'+esc(x.cle)+'" data-on="1" title="Réglé, ou pas un vrai problème (scènes trop sombres…) : sort des « Problèmes »">Mettre de côté</button>');
    if(x.v&&!x.q)act.push('<button class="btn sm" data-recheck="'+esc(x.p)+'" title="Relire ce fichier même s\'il a déjà été contrôlé">Recontrôler</button>');
    if(x.v==='INCOMPATIBLE'&&!x.g10&&!x.q)act.unshift('<button class="btn sm" data-strip="replace" data-path="'+esc(x.p)+'">Enlever la couche…</button>');
    if(x.g10&&!x.q)act.unshift('<button class="btn sm primary" data-gen="replace" data-path="'+esc(x.p)+'">Générer DV depuis HDR10+ et remplacer…</button>','<button class="btn sm" data-gen="test" data-path="'+esc(x.p)+'">Copie de test</button>');
    if(aReparer(x))act.unshift('<button class="btn sm primary" data-fix="replace" data-path="'+esc(x.p)+'">Réparer et remplacer…</button>','<button class="btn sm" data-fix="test" data-path="'+esc(x.p)+'">Copie de test</button>');
    var lock=!!(x.v||x.q);
    return '<tr><td><input type="checkbox" data-lsel="'+esc(x.p)+'"'+(libSel[x.p]&&!lock?' checked':'')+(lock?' disabled title="'+(x.q?'Déjà dans les travaux':'Déjà contrôlé : bouton « Recontrôler » pour le relire')+'"':'')+' aria-label="Cocher"></td><td style="word-break:break-word">'+esc(nm)+(x.rep?'<div class="lsum">Réparé le '+fmtDate(x.rep.t)+(x.rep.d!=null?' · décalage corrigé : '+x.rep.d+' image'+(x.rep.d>1?'s':''):'')+'</div>':'')+(x.sum?'<div class="lsum">'+esc(x.sum)+(x.ts?' <span class="sub">('+fmtDate(x.ts)+')</span>':'')+'</div>':'')+'</td><td class="r mono">'+fmtMo(x.sz)+'</td><td class="st">'+st+(act.length?'<div class="lacts">'+act.join('')+'</div>':'')+'</td></tr>'}
  function updSel(){var bloque={};(LIBD||[]).forEach(function(x){if(x.v||x.q)bloque[x.p]=1});Object.keys(libSel).forEach(function(k){if(bloque[k])delete libSel[k]});var n=Object.keys(libSel).filter(function(k){return libSel[k]}).length;$('#dv-lgo').disabled=!n;$('#dv-lgo1').disabled=!n;$('#dv-lgo').textContent=n?'Contrôler la sélection ('+n+')':'Contrôler la sélection';
    var min=0;(LIBD||[]).forEach(function(x){if(libSel[x.p])min+=x.c==='films'?8:3});var txt=n?'≈ '+(min>=60?Math.floor(min/60)+' h '+String(min%60).padStart(2,'0'):min+' min')+' de lecture, sans rien modifier':'';$('#dv-lsel').textContent=txt;$('#dv-lsel2').textContent=txt.replace(', sans rien modifier','');$('#dv-ln2').textContent=n+' coché'+(n>1?'s':'');
    var bar=$('#dv-lbar'),tb=getComputedStyle($('.top')).position==='sticky'?$('.top'):$('.rail');bar.style.top=(tb?tb.offsetHeight:0)+'px';bar.classList.toggle('has',n>0);$('#v-dv').classList.toggle('dvhas',n>0)}

  /* ---------- toutes les versions en stock (24/12 : la recherche de « Contrôler » ne voyait que les fichiers Dolby Vision de la médiathèque) ---------- */
  var LVT={};
  function typeTag(t){if(t===undefined)return '<span class="tag mute">lecture…</span>';if(!t)return '';if(t.err)return '<span class="tag mute">illisible</span>';
    var h=[];if(t.dv)h.push('<span class="tag ok">Dolby Vision '+t.dv+'</span>');if(t.hp)h.push('<span class="tag info">HDR10+</span>');if(!t.dv&&!t.hp)h.push(t.hdr?'<span class="tag info">HDR10</span>':'<span class="tag mute">SDR</span>');return h.join(' ')}
  function lvRow(r){return '<div class="lvr"><div class="lvn">'+esc(r.file)+'</div><div class="lvm"><span class="tag mute">'+esc(r.o)+'</span> <span class="tag mute">'+fmtMo(r.sz)+'</span> <span data-lvt="'+esc(r.p)+'">'+typeTag(LVT[r.p])+'</span></div><div class="lvp">'+esc(r.p)+'</div><div class="lvb"><button class="btn sm" data-hybpick="base" data-path="'+esc(r.p)+'">Base de l\'hybride</button><button class="btn sm" data-hybpick="src" data-path="'+esc(r.p)+'">Couche de l\'hybride</button></div></div>'}
  function versions(q){var box=$('#dv-lv'),n=++lvN;q=(q||'').trim();if(q.length<2){box.innerHTML='';return}
    box.innerHTML='<div class="lv"><p class="sub" style="margin:0"><span class="fzspin"></span> Recherche de toutes les versions en stock…</p></div>';
    api('/api/dv/search?q='+encodeURIComponent(q)).then(function(l){if(n!==lvN)return;
      if(!l.length){box.innerHTML='<div class="lv"><p class="sub" style="margin:0">Aucune version de « '+esc(q)+' » en stock (médiathèque, téléchargements, poubelles Sonarr/Radarr, Corbeille de MouFlencoder).</p></div>';return}
      box.innerHTML='<details class="lv"'+(visibles().length?'':' open')+'><summary><b>Toutes les versions en stock</b> <span class="sub">· '+l.length+' fichier'+(l.length>1?'s':'')+' pour « '+esc(q)+' » : médiathèque, téléchargements, poubelles, Corbeille</span></summary><div class="lvl">'+l.map(lvRow).join('')+'</div></details>';
      var inc=l.filter(function(r){return LVT[r.p]===undefined}).map(function(r){return r.p});
      if(inc.length)post('/api/dv/types',{paths:inc}).then(function(t){inc.forEach(function(p){LVT[p]=t[p]||null});if(n!==lvN)return;
        box.querySelectorAll('[data-lvt]').forEach(function(el){el.innerHTML=typeTag(LVT[el.dataset.lvt])})})})}

  /* ---------- HDR10+ → Dolby Vision (24/12) ---------- */
  var h10F='hp';
  function buildH10(){
    $('#dv-p-h10').innerHTML='\
<div class="note" style="margin-bottom:14px">Emby affiche « HDR 10 » pour les HDR10 simples comme pour les HDR10+. MouFlencoder lit <b>une seule image</b> de chaque fichier pour repérer ceux qui ont vraiment du HDR10+ ; à partir de ce HDR10+, une couche Dolby Vision peut être générée. Pour chaque fichier, <b>un seul bouton</b> : <b>Analyser</b> (lecture seule, 10 à 20 min pour un film 4K : le HDR10+ doit suivre les changements de plan), puis <b>Copie de test</b> (dans « Tests DV »), puis <b>Remplacer</b> (l\'original part dans la Corbeille, l\'image n\'est jamais réencodée).</div>\
<div class="kpis" id="h10-kpi"></div><div id="h10-scan"></div>\
<div class="tools" style="margin-top:14px"><input class="search" id="h10-q" type="text" placeholder="Rechercher une série ou un film" aria-label="Rechercher"><div class="seg" id="h10-f"></div></div>\
<div id="h10-l"><p class="sub">Chargement…</p></div>';
    var tq;$('#h10-q').addEventListener('input',function(){clearTimeout(tq);tq=setTimeout(function(){h10Q=sansAcc($('#h10-q').value.trim());renderH10()},250)});
  }
  function loadH10(){h10T=Date.now();return api('/api/dv/h10').then(function(d){H10=d;renderH10()})}
  var H10ACT={analyse:'🔎 Analyser',test:'🧪 Copie de test',replace:'✔ Remplacer…'};
  var H10TAG={afaire:['info','HDR10+'],pret:['ok','Générable'],test:['ok','Copie de test prête'],attente:['wait','En attente'],cours:['run','En cours'],erreur:['bad','Échec'],refus:['bad','Refusé'],fait:['ok','Remplacé'],dv:['mute','Déjà Dolby Vision'],inconnu:['mute','Pas encore lu'],sans:['mute','Sans HDR10+']};
  function h10Vis(x){return (h10F==='tous'||(x.hp&&x.etat!=='dv'))&&(!h10Q||sansAcc(x.n+' '+x.file).indexOf(h10Q)>=0)}
  function h10Row(x,serie){var tg=H10TAG[x.etat]||['mute',''],nm=serie&&x.c!=='films'?'S'+String(x.s||0).padStart(2,'0')+'E'+String(x.e||0).padStart(2,'0')+' · '+x.file:x.file;
    return '<div class="h10r'+(serie?' h10ep':'')+'"><div class="h10t">'+esc(nm)+'</div><div class="lvm"><span class="tag '+tg[0]+'">'+tg[1]+'</span> <span class="sub">'+fmtMo(x.sz)+'</span></div><p class="h10x">'+esc(x.texte)+'</p>'+
      ((x.action||x.job)?'<div class="lvb">'+(x.action?'<button class="btn sm primary" data-h10="'+x.action+'" data-path="'+esc(x.p)+'">'+H10ACT[x.action]+'</button>':'')+(x.job?'<button class="btn sm" data-rep="'+x.job+'">Détails</button>':'')+'</div>':'')+'</div>'}
  function h10Groupes(){var grp={},ord=[];H10.items.filter(h10Vis).forEach(function(x){var k=x.c==='films'?'Films · '+x.n+' · '+x.p:x.n;if(!grp[k]){grp[k]=[];ord.push(k)}grp[k].push(x)});return {grp:grp,ord:ord}}
  function renderH10(){if(!H10||!$('#h10-l'))return;var L=H10.items,sc=H10.scan||{},nhp=0,nsans=0,nin=0,nfait=0;
    L.forEach(function(x){if(x.etat==='fait')nfait++;else if(x.etat==='dv')return;else if(x.hp)nhp++;else if(x.hp===false)nsans++;else nin++});
    $('#h10-kpi').innerHTML=[[L.length,'fichiers HDR10 sans Dolby Vision'],[nhp,'avec HDR10+',nhp?'var(--info)':''],[nsans,'HDR10 simple'],[nin,'pas encore lus'],[nfait,'passés en Dolby Vision',nfait?'var(--gain)':'']].map(function(k){return '<div class="card"><b'+(k[2]?' style="color:'+k[2]+'"':'')+'>'+k[0]+'</b><span>'+k[1]+'</span></div>'}).join('');
    $('#h10-scan').innerHTML=sc.actif?'<div class="note" style="margin-top:12px"><span class="fzspin"></span> <b>Repérage en cours</b> : '+sc.fait+' / '+sc.total+' fichiers lus (une image chacun). La liste se remplit au fur et à mesure.</div>':nin?'<div class="note" style="margin-top:12px">'+nin+' fichier'+(nin>1?'s':'')+' pas encore lu'+(nin>1?'s':'')+'. <button class="btn sm" data-h10scan style="margin-left:6px">Les lire maintenant</button></div>':'';
    $('#h10-f').innerHTML=[['hp','Avec HDR10+'],['tous','Tous les HDR10']].map(function(f){return '<button data-h10f="'+f[0]+'" aria-pressed="'+(h10F===f[0])+'">'+f[1]+'</button>'}).join('');
    var G=h10Groupes(),h='';
    G.ord.forEach(function(k){var l=G.grp[k];if(l[0].c==='films'){h+=h10Row(l[0],false);return}
      var cnt={};l.forEach(function(x){var t=(H10TAG[x.etat]||['',''])[1].toLowerCase();cnt[t]=(cnt[t]||0)+1});
      var a=['analyse','test','replace'].map(function(m){return [m,l.filter(function(x){return x.action===m}).length]}).filter(function(z){return z[1]})[0];
      var lbl=a?{analyse:'🔎 Analyser les ',test:'🧪 Copies de test des ',replace:'✔ Remplacer les '}[a[0]]+a[1]+' épisode'+(a[1]>1?'s':'')+(a[0]==='replace'?'…':''):'';
      h+='<div class="h10g"><button class="h10gh" data-h10g="'+esc(k)+'" aria-expanded="'+!!h10Open[k]+'">'+(h10Open[k]?'▾ ':'▸ ')+'<b>'+esc(k)+'</b> <span class="sub">· '+l.length+' épisode'+(l.length>1?'s':'')+' · '+Object.keys(cnt).map(function(t){return cnt[t]+' '+t}).join(', ')+'</span></button>'+(a?'<div class="lvb" style="padding:0 12px 10px"><button class="btn sm primary" data-h10lot="'+esc(k)+'" data-mode="'+a[0]+'">'+lbl+'</button></div>':'')+(h10Open[k]?'<div class="h10eps">'+l.map(function(x){return h10Row(x,true)}).join('')+'</div>':'')+'</div>'});
    $('#h10-l').innerHTML=h||'<p class="sub">'+(h10Q?'Aucun fichier ne correspond à cette recherche.':nin&&h10F==='hp'?'Aucun HDR10+ repéré pour l\'instant : le repérage continue.':'Aucun fichier pour ce filtre.')+'</p>'}
  function h10Lancer(b,paths,mode,nom){var lbl=b.textContent;
    var go=function(){b.disabled=true;b.innerHTML='<span class="fzspin"></span> Envoi…';
      (paths.length===1?post('/api/dv/gen',{path:paths[0],mode:mode,confirm:mode==='replace'}):post('/api/dv/h10/lot',{paths:paths,mode:mode,confirm:mode==='replace'})).then(function(r){
        if(r.error){b.disabled=false;b.textContent=lbl;return toast(r.error)}
        var n=r.added||0;b.innerHTML='✓ '+(n?'Lancé : suis-le en haut de la page':'Déjà dans les travaux');toast(n?(n>1?n+' travaux ajoutés':'Travail ajouté')+' : suis-le en haut de la page':'Déjà dans les travaux');refresh();setTimeout(loadH10,600)},function(){b.disabled=false;b.textContent=lbl;toast('Pas de réponse du serveur')})};
    if(mode==='replace')modal(paths.length>1?'Remplacer ces '+paths.length+' épisodes ?':'Remplacer ce fichier ?','« '+nom+' » : la couche Dolby Vision générée depuis le HDR10+ est ajoutée (la vidéo n\'est pas réencodée). Chaque fichier n\'est remplacé qu\'après un contrôle complet ; l\'original part dans la Corbeille de MouFlencoder (restaurable).',go,'Générer et remplacer');else go()}

  /* ---------- travaux ---------- */
  function renderPause(){var z=$('#dv-pz');if(!z)return;var on=!!ST.paused;
    z.innerHTML='<button class="btn'+(on?' primary':'')+'" id="dv-pause" title="Pause du module Dolby Vision seulement : l\'encodage a son propre bouton">'+(on?'▶ Reprendre le Dolby Vision':'⏸ Mettre le Dolby Vision en pause')+'</button>'}
  function renderRun(){var c=ST.current, box=$('#dv-run');if(!box)return;renderPause();
    if(!c){var nq=nbAtt();
      if(ST.paused&&nq){box.innerHTML='<div class="note warn" style="margin-top:14px"><b>Module en pause</b> : '+nq+' '+(nq>1?'travaux':'travail')+' en attente. Ils repartent quand vous cliquez sur « Reprendre le Dolby Vision ». L\'encodage, lui, n\'est pas concerné par cette pause.</div>';return}
      box.innerHTML=(ST.attente&&nq)?'<div class="note warn" style="margin-top:14px"><b>'+nq+' '+(nq>1?'travaux':'travail')+' en attente</b> : '+esc(ST.attente)+'. Le module suit les mêmes règles que l\'encodage ; il reprendra tout seul dès que c\'est permis.</div>':'';return}
    var j=ST.jobs.filter(function(x){return x.id===c.id})[0]||{}, pct=Math.max(0,Math.min(100,c.pct||0)), el=j.started?Math.max(0,Date.now()/1000-j.started):0;
    var court=String(c.step||'').split(' : ')[0]||'En cours', reste=(pct>=8&&el>30&&!c.blocked)?el*(100-pct)/pct:null;
    var tag=c.blocked?'<span class="tag warn">En pause</span>':'<span class="tag run">'+esc(court)+'</span>';
    box.innerHTML='<div class="card" style="margin-top:14px"><h2 style="justify-content:space-between">En cours '+tag+'</h2>'+
      '<div class="title mono" style="word-break:break-all">'+esc(j.name||'')+'</div>'+
      '<div class="sub" style="margin:4px 0 14px;word-break:break-word">'+esc((KIND[j.kind]||'')+' · '+(MODE[j.mode]||''))+(j.src_name?' · '+srcLib(j.kind).toLowerCase()+' '+esc(j.src_name):'')+' — '+esc(c.step||'')+'</div>'+
      etapesHtml(c.etapes||[],pct)+'<div class="film"><i style="width:'+pct+'%"></i></div>'+
      '<div class="stats" style="grid-template-columns:repeat(3,minmax(0,1fr))"><div>Avancement<b>'+Math.round(pct)+' %</b></div><div>Temps écoulé<b>'+fmtDur(el)+'</b></div><div>Temps restant<b>'+(reste!=null?'≈ '+fmtDur(reste):'—')+'</b></div></div>'+
      preHtml(c.pre)+
      (c.blocked?'<div class="note warn" style="margin-top:12px">En pause : '+esc(c.blocked)+'. Tout est gelé sur place, '+(ST.paused?'reprise quand vous cliquez sur « Reprendre le Dolby Vision ».':'reprise automatique dès que c\'est levé.')+'</div>':'')+
      '<div style="display:flex;justify-content:flex-end;margin-top:14px"><button class="btn sm danger" data-dvcancel="1">Annuler ce travail</button></div></div>'}
  /* ce que l'analyse sait déjà (contrôles rapides, adaptations prévues, intérêt de l'hybride), affiché pendant qu'elle tourne */
  function preHtml(p){if(!p||!p.controles||!p.controles.length)return '';
    return '<div class="dvrep"><h4>Ce qu\'on sait déjà</h4>'+(p.phrase?'<p style="margin:0;font-weight:600">'+esc(p.phrase)+'</p>':'')+
      '<div class="ctl">'+p.controles.map(function(x){return '<div><i class="'+x.etat+'">'+(ICON[x.etat]||'·')+'</i><div><b>'+esc(x.nom)+'</b>'+esc(x.texte)+'</div></div>'}).join('')+'</div></div>'}
  function etapesHtml(et,pct){if(!et.length)return '';var cur=-1;et.forEach(function(e,i){if(pct>=e.a)cur=i});
    return '<div class="steps n'+et.length+'" style="margin-bottom:16px">'+et.map(function(e,i){var st=i<cur||pct>=99.9&&i===cur?'done':i===cur?'now':'';
      var t=st==='done'?'terminé':st==='now'?Math.max(0,Math.min(99,Math.round((pct-e.a)/Math.max(0.1,e.b-e.a)*100)))+' %':'en attente';
      return '<div class="step '+st+'"><b>'+(i+1)+' · '+esc(e.n)+'</b>'+t+'</div>'}).join('')+'</div>'}
  function fmtDur(s){s=Math.round(s||0);if(!s)return '—';var h=Math.floor(s/3600),m=Math.floor(s%3600/60),x=s%60;return h?h+' h '+String(m).padStart(2,'0'):m?m+' min '+String(x).padStart(2,'0'):x+' s'}
  var jsel={};
  function selIds(){return Object.keys(jsel).filter(function(k){return jsel[k]}).map(Number)}
  function selTxt(){var n=selIds().length;return n?n+' coché'+(n>1?'s':''):'Cochez des travaux pour les déplacer ensemble'}
  /* Travaux (30/11) : une ligne par fichier, son état = son dernier travail. Un fichier réparé puis OK quitte « À regarder » ; les anciens travaux restent dans son historique. */
  var jobVue=(function(){try{var v=localStorage.getItem('mf-dv-jv');return ({voir:1,att:1,ok:1,tout:1})[v]?v:'voir'}catch(e){return 'voir'}})();
  var HIST=null, histSig='', histBusy=false, jobQ='', histOpen={};
  var nrm=function(x){return String(x||'').toLowerCase().normalize('NFD').replace(/[̀-ͯ]/g,'').replace(/[._\-]+/g,' ')};
  function trouve(q,txt){if(!q)return true;var t=nrm(txt);return nrm(q).split(/\s+/).every(function(m){return !m||t.indexOf(m)>=0})}
  function loadHist(){if(histBusy)return;histBusy=true;api('/api/dv/history').then(function(h){HIST=h;histBusy=false;renderJobs()},function(){histBusy=false})}
  function tagJob(j){return j.status==='queued'?'<span class="tag wait">En attente</span>':j.status==='running'?'<span class="tag run">En cours</span>':j.status==='error'?'<span class="tag bad">Erreur</span>':j.status==='cancelled'?'<span class="tag mute">Annulé</span>':j.status==='skipped'?'<span class="tag mute">Déjà fait</span>':'<span class="tag '+j.tone+'">'+esc(j.label||'Terminé')+'</span>'}
  /* refonte du 03/12 : une carte par fichier à faire = ce qui se passe, ce qu'il faut faire, LE bouton (conseil calculé par le serveur) */
  var GRP=[['ranger','Copies de test à ranger'],['decider','Analyses finies : à toi de choisir'],['reparer','Réparables en un clic'],['verifier','À vérifier à l\'œil'],['refaire','Couche Dolby Vision à refaire ou à retirer'],['erreur','Travaux qui ont échoué'],['voir','Autres']];
  // épisodes d'une même série avec le même conseil : une seule carte, un bouton pour tous
  var LOTABLE={valider:1,relancer:1,fix:1,gen:1,strip:1,fixtest:1};
  function serieDe(x){var i=x.titre.lastIndexOf(' · S');return i>0?x.titre.slice(0,i):''}
  function paquets(L){var out=[],idx={};L.forEach(function(x){var c=x.conseil||{},a=c.action||{},s=serieDe(x);
    if(!s||!LOTABLE[a.type]){out.push([x]);return}var k=s+'|'+c.groupe+'|'+a.type+'|'+(a.mode||'')+'|'+(c.faire||'');   /* 08/12 : même bouton mais conseil différent (Mandalorian S02E08) : carte à part */if(idx[k]==null){idx[k]=out.length;out.push([])}out[idx[k]].push(x)});return out}
  function imgPassage(id){return id?'<a class="fimg" href="/api/dv/planche/'+id+'?fin=1" target="_blank" rel="noopener" title="Ouvrir en grand"><img src="/api/dv/planche/'+id+'?fin=1" alt="Images du passage décalé" loading="lazy"><span class="sub">Images du passage décalé : touche pour agrandir</span></a>':''}
  function carteSerie(P){P=P.slice().sort(function(a,b){return a.titre<b.titre?-1:1});var x0=P[0],c=x0.conseil,a=c.action,n=P.length;
    var lot=esc(JSON.stringify(P.map(function(x){return {cle:x.cle,a:x.conseil.action}})));
    var eps=P.map(function(x){return '<button class="chip" data-rep="'+x.dern.id+'" title="Voir le rapport de cet épisode">'+esc(x.titre.slice(serieDe(x).length+3))+'</button>'}).join('');
    return '<div class="fcard"><div class="ft">'+esc(serieDe(x0))+' <span class="sub">· '+n+' épisodes</span></div><div class="feps">'+eps+'</div>'+(P.every(function(x){return x.conseil.quoi===c.quoi})?'<p class="fq">'+esc(c.quoi)+'</p>':P.every(function(x){return x.conseil.court&&x.conseil.serie===c.serie})?'<p class="fq">'+esc(c.serie)+'</p><div class="feps">'+P.map(function(x){return '<span class="sub"><b>'+esc(x.titre.slice(serieDe(x).length+3))+'</b> '+esc(x.conseil.court)+'</span>'}).join(' · ')+'</div>':'<ul class="fql">'+P.map(function(x){return '<li><b>'+esc(x.titre.slice(serieDe(x).length+3))+'</b> : '+esc(x.conseil.quoi)+'</li>'}).join('')+'</ul>')+(c.faire?'<p class="ff"><b>À faire :</b> '+esc(c.faire)+' <span class="sub">(touche un épisode pour voir son rapport)</span></p>':'')+
      '<div class="fb">'+(a.type==='fixtest'?'<button class="btn primary" data-act="'+esc(JSON.stringify(a))+'" data-cle="'+esc(x0.cle)+'" data-nom="'+esc(x0.titre)+'">🔧 Essayer le recalage sur '+esc(x0.titre.slice(serieDe(x0).length+3))+'</button><button class="btn sm" data-actlot="'+esc(JSON.stringify(P.map(function(x){return {cle:x.cle,a:{type:'fix',path:x.conseil.action.path}}})))+'" data-nom="'+esc(serieDe(x0))+'" title="Après avoir validé la copie de test : remplace les épisodes (originaux dans la Corbeille)">Recaler les '+n+' (remplacement)</button>':'<button class="btn primary" data-actlot="'+lot+'" data-nom="'+esc(serieDe(x0))+'">'+esc(a.label)+' ('+(a.type==='valider'?'les ':'')+n+')</button>')+'<button class="btn sm" data-cotelot="'+esc(P.map(function(x){return x.cle}).join('\n'))+'">Ignorer les '+n+'</button></div></div>'}
  function carte(x){var d=x.dern,c=x.conseil||{quoi:d.summary||'',faire:''},a=c.action,ouvert=histOpen[x.cle];
    var ids=[d.id].concat(x.avant.map(function(j){return j.id})).join(',');
    var bt=a?(a.type==='rep'?'<button class="btn primary" data-rep="'+d.id+'">'+esc(a.label)+'</button>':'<button class="btn primary" data-act="'+esc(JSON.stringify(a))+'" data-cle="'+esc(x.cle)+'" data-nom="'+esc(x.titre)+'">'+esc(a.label)+'</button>'):'';
    var h=x.avant.length?'<div class="s">'+'<b>Travaux d\'avant :</b>'+x.avant.map(function(j){return '<div>'+fmtDate(j.finished||j.added)+' · '+esc(KIND[j.kind]+' · '+MODE[j.mode])+' · '+tagJob(j)+' '+esc(j.summary==='annulé'?'':j.summary||'')+(j.status==='done'||j.status==='error'?' <button class="lnk" data-rep="'+j.id+'">rapport</button>':'')+'</div>'}).join('')+'</div>':'';
    return '<div class="fcard"><div class="ft">'+esc(x.titre)+'</div><p class="fq">'+esc(c.quoi)+'</p>'+imgPassage(x.img)+(c.faire?'<p class="ff"><b>À faire :</b> '+esc(c.faire)+'</p>':'')+
      '<div class="fb">'+bt+(a&&a.type==='rep'?'':(d.status==='done'||d.status==='error'?'<button class="btn'+(c.groupe==='verifier'?'':' sm')+'" data-rep="'+d.id+'">'+(c.groupe==='verifier'?'🖼 Voir les images':'Voir le rapport')+'</button>':''))+'<button class="btn sm" data-dvcote="'+esc(x.cle)+'" data-on="1" title="Le fichier part dans « Terminé › Ignorés » ; il revient si un nouveau travail le concerne">Ignorer</button></div>'+
      '<details'+(ouvert?' open':'')+' data-dvhd="'+esc(x.cle)+'"><summary>Détails</summary><div class="s">'+tagJob(d)+' '+esc(d.summary==='annulé'?'':d.summary||'')+' <span class="sub">'+esc(KIND[d.kind]+' · '+MODE[d.mode])+' · '+fmtDate(d.finished||d.added)+'</span></div><div class="s">Fichier : '+esc(x.fichier)+'</div>'+h+'<div class="s"><button class="lnk" data-dvforget="'+ids+'">Retirer ce fichier de la liste</button></div></details></div>'}
  // la page ne reçoit que les jobLim premiers travaux en attente ; le vrai total vient du serveur (nb_attente)
  function nbAtt(){return ST.nb_attente!=null?ST.nb_attente:(ST.jobs||[]).filter(function(j){return j.status==='queued'}).length}
  function renderJobs(){var box=$('#dv-p-job');if(!box)return;var l=ST.jobs;
    var att=l.filter(function(j){return j.status==='queued'}), run=l.filter(function(j){return j.status==='running'});
    var n=nbAtt()+run.length;$('#dv-jn').textContent=n?'('+n+')':'';
    if(HIST&&$('#dv-nf'))$('#dv-nf').textContent=HIST.filter(function(x){return x.etat==='a_voir'}).length||'';
    var fin=l.filter(function(j){return j.status!=='queued'&&j.status!=='running'}), sig=fin.length+'|'+(fin.length?Math.max.apply(null,fin.map(function(j){return j.id})):0)+'|'+n;
    if(sig!==histSig||!HIST){histSig=sig;loadHist()}
    if(tab!=='faire'&&tab!=='cours'&&tab!=='fini')return;
    if(!$('#dv-jlist')){
      box.innerHTML='<div class="card"><div class="tools" style="margin:0 0 6px;display:flex;gap:10px;flex-wrap:wrap;align-items:center"><input class="search" id="dv-jq" type="text" placeholder="Rechercher un film, une série, un fichier" aria-label="Rechercher" style="flex:1 1 220px;min-width:0"></div><div id="dv-jsel"></div><div id="dv-jlist"></div></div>';
      $('#dv-jq').value=jobQ;
      $('#dv-jq').addEventListener('input',function(){jobQ=this.value;renderJobs()});
    }
    var H=HIST||[], voir=H.filter(function(x){return x.etat==='a_voir'}), ok=H.filter(function(x){return x.etat==='ok'}), cote=H.filter(function(x){return x.etat==='cote'});
    $('#dv-nf').textContent=HIST?(voir.length||''):'';
    var out='';
    if(jobVue==='att'){
      var pos={};att.forEach(function(j,i){pos[j.id]=i});
      var vis=run.concat(att).filter(function(j){return trouve(jobQ,j.name+' '+j.base+' '+(j.src_name||''))});
      $('#dv-jsel').innerHTML=att.length>1?'<div class="jsel"><span class="sub" id="dv-jsn">'+selTxt()+'</span><button class="btn sm" data-dvmsel="top">Cochés tout en haut</button><button class="btn sm" data-dvmsel="bottom">Cochés tout en bas</button><button class="btn sm" data-dvmsel="none">Tout décocher</button></div>':'';
      out=vis.map(function(j){var q=j.status==='queued',b=[];
        if(q)b.push('<span class="jic" role="group" aria-label="Ordre dans la file"><button data-dvmv="'+j.id+'|top" aria-label="Tout en haut" title="Tout en haut">⤒</button><button data-dvmv="'+j.id+'|up" aria-label="Monter" title="Monter">↑</button><button data-dvmv="'+j.id+'|down" aria-label="Descendre" title="Descendre">↓</button><button data-dvmv="'+j.id+'|bottom" aria-label="Tout en bas" title="Tout en bas">⤓</button></span><button class="btn sm" data-dvrm="'+j.id+'">Retirer</button>');
        var titre=esc(KIND[j.kind]+' · '+MODE[j.mode])+' — '+esc(j.name);
        return '<div class="jrow'+(q?' q':'')+'">'+(q?'<span class="qn">'+(pos[j.id]+1)+'</span>':'')+'<div style="min-width:0"><div class="t">'+(q?'<label><input type="checkbox" data-dvqs="'+j.id+'"'+(jsel[j.id]?' checked':'')+' aria-label="Cocher"><span>'+titre+'</span></label>':titre)+'</div>'+(j.src_name?'<div class="s">'+srcLib(j.kind)+' : '+esc(j.src_name)+'</div>':'')+'<div class="s">'+tagJob(j)+' <span class="sub">ajouté le '+fmtDate(j.added)+'</span></div></div><div class="b">'+b.join('')+'</div></div>'}).join('')+(nbAtt()>att.length&&!jobQ?'<div style="text-align:center;margin-top:12px"><span class="sub" style="display:block;margin-bottom:8px">'+att.length+' affichés sur '+nbAtt()+' en attente (dans l\'ordre de passage)</span><button class="btn sm" id="dv-jmore">Afficher 400 de plus</button></div>':'')||'<p class="sub">'+(jobQ?'Aucun travail en attente ne correspond à « '+esc(jobQ)+' ».':'Rien en attente.')+'</p>';
    }else if(jobVue==='voir'){
      $('#dv-jsel').innerHTML='';
      var vis3=voir.filter(function(x){return trouve(jobQ,x.titre+' '+x.fichier+' '+(x.dern.summary||'')+' '+((x.conseil||{}).quoi||''))});
      if(!HIST)out='<p class="sub">Chargement…</p>';
      else if(!vis3.length)out='<div class="fvide">'+(jobQ?'<span class="sub">Aucun fichier à faire ne correspond à « '+esc(jobQ)+' ».</span>':'<b>✅ Rien à faire</b><span class="sub">Tous les fichiers traités sont réglés. Ce qui tourne est dans « En cours ».</span>')+'</div>';
      else{var gr={};vis3.forEach(function(x){var g=(x.conseil||{}).groupe||'voir';(gr[g]=gr[g]||[]).push(x)});
        out=GRP.filter(function(g){return gr[g[0]]}).map(function(g){var L=gr[g[0]];
          return '<section class="fgrp"><div class="fgrp-h"><h3>'+esc(g[1])+' <span class="sub">('+L.length+')</span></h3></div>'+paquets(L).slice(0,200).map(function(P){return P.length>1?carteSerie(P):carte(P[0])}).join('')+'</section>'}).join('')}
    }else{
      $('#dv-jsel').innerHTML='';
      var base=jobVue==='cote'?cote:ok;
      var vis2=base.filter(function(x){return trouve(jobQ,x.titre+' '+x.fichier+' '+x.cle+' '+(x.dern.summary||''))});
      out='<div class="seg" role="group" aria-label="Fichiers terminés" style="margin-bottom:8px;flex-wrap:wrap"><button data-jv="ok" aria-pressed="'+(jobVue==='ok')+'">Réglés <span class="sub">('+ok.length+')</span></button><button data-jv="cote" aria-pressed="'+(jobVue==='cote')+'">Ignorés <span class="sub">('+cote.length+')</span></button></div>';
      if(!HIST)out+='<p class="sub">Chargement…</p>';
      else out+=vis2.slice(0,300).map(function(x){var d=x.dern;
        return '<div class="jrow"><div style="min-width:0"><div class="t">'+esc(x.titre)+'</div><div class="s">'+tagJob(d)+' '+esc(d.summary==='annulé'?'':d.summary||'')+' <span class="sub">'+esc(KIND[d.kind]+' · '+MODE[d.mode])+' · '+fmtDate(d.finished||d.added)+'</span></div><div class="s sub" style="font-size:11.5px">'+esc(x.fichier)+'</div></div><div class="b">'+(d.status==='done'||d.status==='error'?'<button class="btn sm" data-rep="'+d.id+'">Rapport</button>':'')+(x.etat==='cote'?'<button class="btn sm" data-dvcote="'+esc(x.cle)+'" data-on="0">Remettre à faire</button>':'')+'</div></div>'}).join('')+
        (vis2.length>300?'<p class="sub">… '+(vis2.length-300)+' autres : affinez la recherche.</p>':'')+
        (vis2.length?'':'<p class="sub">'+(jobQ?'Aucun fichier ne correspond à « '+esc(jobQ)+' ».':jobVue==='cote'?'Aucun fichier ignoré.':'Aucun fichier réglé pour l\'instant.')+'</p>');
    }
    $('#dv-jlist').innerHTML=out}

  /* ---------- actions ---------- */
  var ACT={fix:['/api/dv/fix','Réparer ce fichier ?','La couche Dolby Vision va être recalée sur l\'image. L\'image n\'est pas réencodée ; le fichier fabriqué est contrôlé avant de remplacer l\'original, qui part dans la Corbeille (restaurable).','Réparer'],
    gen:['/api/dv/gen','Refaire la couche ?','Une nouvelle couche Dolby Vision est fabriquée à partir du HDR10+ du fichier, puis contrôlée. L\'original part dans la Corbeille (restaurable).','Refaire la couche'],
    strip:['/api/dv/strip','Retirer la couche Dolby Vision ?','Le fichier devient un HDR10 normal : couleurs justes sur toutes les télés. L\'original part dans la Corbeille (restaurable).','Retirer la couche']};
  function agirLot(b){var L=JSON.parse(b.dataset.actlot),a0=L[0].a,lbl=b.textContent,n=L.length,carteEl=b.closest('.fcard');
    var url={valider:'/api/dv/valider',relancer:'/api/dv/relancer'}[a0.type]||(ACT[a0.type]||[])[0];if(!url)return;
    var corps=function(x){return a0.type==='valider'?{cle:x.cle}:a0.type==='relancer'?{id:x.a.id,mode:x.a.mode||null}:{path:x.a.path,mode:'replace',confirm:true}};
    var go=function(){var k=0,err='';b.disabled=true;
      L.reduce(function(pr,x){return pr.then(function(){b.innerHTML='<span class="fzspin"></span> '+(++k)+' / '+n+'…';return post(url,corps(x)).then(function(r){if(r&&r.error)err=r.error})})},Promise.resolve()).then(function(){
        b.innerHTML='✓ '+n+' fait'+(n>1?'s':'');if(carteEl)carteEl.classList.add('parti');toast(err?'Terminé, avec une erreur : '+err:(a0.type==='valider'?n+' épisodes classés comme bons':n+' travaux lancés : suis-les dans « En cours »'));HIST=null;histSig='';refresh()})};
    if(a0.type==='valider')return modal('Classer les '+n+' épisodes comme bons ?','« '+b.dataset.nom+' » : ils passent dans « Terminé › Réglés ».',go,'Classer');
    if(a0.type==='relancer')return go();
    var x=ACT[a0.type];modal(x[1].replace(' ce fichier',' ces '+n+' épisodes'),'« '+b.dataset.nom+' » ('+n+' épisodes) : '+x[2],go,x[3])}
  function agir(b){var a=JSON.parse(b.dataset.act),lbl=b.textContent,carteEl=b.closest('.fcard');
    var fin=function(r,msg){if(r&&r.error){b.disabled=false;b.textContent=lbl;return toast(r.error)}b.innerHTML='✓ '+msg;if(carteEl)carteEl.classList.add('parti');toast(msg);HIST=null;histSig='';refresh()};
    var go=function(url,body,msg){b.disabled=true;b.innerHTML='<span class="fzspin"></span> Envoi…';post(url,body).then(function(r){fin(r,msg)},function(){b.disabled=false;b.textContent=lbl;toast('Pas de réponse du serveur')})};
    if(a.type==='move')return deplacer(a.path);
    if(a.type==='valider')return go('/api/dv/valider',{cle:b.dataset.cle},'Classé comme bon : il passe dans « Terminé »');
    if(a.type==='relancer')return go('/api/dv/relancer',{id:a.id,mode:a.mode||null},'Relancé : suis-le dans « En cours »');
    if(a.type==='fixtest')return go('/api/dv/fix',{path:a.path,mode:'test',force:true},'Recalage lancé en copie de test : suis-le dans « En cours »');
    var x=ACT[a.type];if(!x)return;
    modal(x[1],'« '+b.dataset.nom+' » : '+x[2],function(){go(x[0],{path:a.path,mode:'replace',confirm:true},'Lancé : suis-le dans « En cours »')},x[3])}
  function onClick(e){var t=e.target,b;
    if((b=t.closest('[data-hybpick]'))){var kh=b.dataset.hybpick;setTab('hyb');amode('hyb','un');choose(kh,b.dataset.path);toast(kh==='base'?'Choisi comme fichier de base de l\'hybride':'Choisi comme fichier qui apporte la couche');setTimeout(function(){var c=$('#dv-pk-'+kh);if(c)c.scrollIntoView({block:'start',behavior:'smooth'})},80);return}
    if((b=t.closest('[data-h10]'))){h10Lancer(b,[b.dataset.path],b.dataset.h10,b.dataset.path.split('/').pop());return}
    if((b=t.closest('[data-h10lot]'))){var kg=b.dataset.h10lot,mg2=b.dataset.mode,G=h10Groupes(),lg=(G.grp[kg]||[]).filter(function(x){return x.action===mg2});if(lg.length)h10Lancer(b,lg.map(function(x){return x.p}),mg2,kg);return}
    if((b=t.closest('[data-h10g]'))){var k10=b.dataset.h10g;h10Open[k10]=!h10Open[k10];renderH10();return}
    if((b=t.closest('[data-h10f]'))){h10F=b.dataset.h10f;renderH10();return}
    if((b=t.closest('[data-h10scan]'))){b.disabled=true;b.innerHTML='<span class="fzspin"></span> Lancement…';post('/api/dv/h10/scan').then(function(){setTimeout(loadH10,1500)});return}
    if((b=t.closest('[data-pick]'))){choose(b.dataset.pick,b.dataset.path);return}
    if((b=t.closest('[data-browse]'))){var kb=b.dataset.browse,pb=$('[data-pb="'+kb+'"]');if(!pb.hidden){pb.hidden=true;return}browse(kb,brLast(kb)||(kb==='src'||kb==='aautre'||kb==='lautre'||kb==='hautre'?'/mnt/media/Downloads/Provisoire':kb==='lbase'||kb==='hbase'?'/mnt/media/Emby-Media/Series':'/mnt/media/Emby-Media/Films 4k'));return}
    if((b=t.closest('[data-inverser]'))){var ib=b.dataset.ib,ia=b.dataset.ia;b.disabled=true;b.innerHTML='<span class="fzspin"></span> Lancement…';
      post('/api/atelier/analyse',{base:ib,src:ia}).then(function(r){if(r.error){b.disabled=false;b.textContent='Comparer les pistes dans ce sens';return toast(r.error)}
        $('#dv-modal').hidden=true;if(window.MFPI)MFPI.voir(ib,ia);var nvp=document.querySelector('.nav[data-view="pi"]');if(nvp)nvp.click();toast('Comparaison des pistes lancée : suivez-la dans la page Pistes');refresh()});return}
    if((b=t.closest('[data-move]'))){deplacer(b.dataset.move);return}
    if((b=t.closest('[data-mvici]'))||(b=t.closest('[data-mvrep]'))){var ici=b.dataset.mvici,cible=b.dataset.mvrep,dos=ici||b.dataset.dir,nm=MV.src.split('/').pop();
      var go7=function(){post('/api/dv/deplacer',{src:MV.src,dossier:dos,remplacer:cible||null,confirm:true}).then(function(r){if(r.error)return toast(r.error);toast(r.added?'Déplacement lancé : suivez-le en haut de la page':'Déjà en cours');$('#dv-modal').hidden=true;refresh()})};
      if(cible)modal('Remplacer ce fichier ?','« '+cible.split('/').pop()+' » va être remplacé par « '+nm+' ». L\'ancien part dans la Corbeille de MouFlencoder (restaurable) ; la date d\'ajout est gardée, Radarr/Sonarr renomment et Emby est prévenu. Le fichier déplacé est ensuite retiré de son dossier d\'origine.',go7,'Remplacer');
      else modal('Déplacer ici ?','« '+nm+' » va être déplacé dans « '+dos.split('/').pop()+' ».',go7,'Déplacer');return}
    if((b=t.closest('[data-amode]'))){amode(lotK(b),b.dataset.amode);return}
    if((b=t.closest('[data-brpick]'))){lotChoisi(b.dataset.brpick,b.dataset.dir,+b.dataset.nb);return}
    if((b=t.closest('[data-lotgo]'))){var kl=b.dataset.lotgo,Ll=LOTS[kl],bg=b;bg.disabled=true;bg.innerHTML='<span class="fzspin"></span> Lancement…';
      post('/api/atelier/lot',{base_dir:Ll.b,autre_dir:Ll.a,kind:LK[kl].kind}).then(function(r){if(r.error){bg.disabled=false;bg.textContent=kl==='hyb'?'Analyser la saison':'Comparer la saison';return toast(r.error)}
        Ll.id=r.id;Ll.sel={};Ll.vu='';try{localStorage.setItem(LK[kl].ls,r.id)}catch(e){}toast(r.n+' épisodes ajoutés aux travaux : suivez-les ici');lotRecents(kl);refresh();lotRefresh(kl)});return}
    if((b=t.closest('[data-lotopen]'))){var ko=lotK(b),Lo=LOTS[ko];Lo.id=+b.dataset.lotopen;Lo.sel={};Lo.vu='';try{localStorage.setItem(LK[ko].ls,Lo.id)}catch(e){}lq(ko,'panel').innerHTML='<p class="sub"><span class="fzspin"></span> Ouverture…</p>';lotRecents(ko);lotRefresh(ko);return}
    if((b=t.closest('[data-lotg]'))){LOTS[lotK(b)].sel[b.dataset.lotg]=b.checked;return}
    if((b=t.closest('[data-lotmake]'))){var km=lotK(b),ml=b.dataset.lotmake,gl=lotGroupes(km),s=LOTS[km].etat;if(!s)return;
      var go6=function(){post('/api/atelier/lot/'+s.id+'/fabriquer',{mode:ml,confirm:ml==='replace',groupes:gl}).then(function(r){if(r.error)return toast(r.error);
        toast(r.ajoutes+' épisode'+(r.ajoutes>1?'s':'')+' en fabrication'+(r.sautes.length?' · '+r.sautes.length+' ignoré'+(r.sautes.length>1?'s':'')+' : '+r.sautes.join(' ; '):''));LOTS[km].vu='';refresh();lotRefresh(km)})};
      if(ml==='replace')modal('Remplacer '+s.n_ok+' épisodes ?',km==='hyb'?'Chaque épisode prêt va recevoir la couche Dolby Vision de l\'autre version'+(s.groupes.length?', avec les pistes cochées':'')+'. Son image n\'est pas réencodée, le fichier fabriqué est entièrement contrôlé avant le remplacement, et chaque original part dans la Corbeille (restaurable). Les épisodes à examiner ou refusés ne sont pas touchés.':'Chaque épisode prêt va être refait avec les pistes cochées. Son image n\'est pas réencodée et elle est vérifiée identique avant le remplacement ; chaque original part dans la Corbeille (restaurable). Les épisodes refusés ne sont pas touchés.',go6,'Remplacer');else go6();return}
    if((b=t.closest('[data-brdir]'))){browse(b.dataset.brdir,b.dataset.dir);return}
    if((b=t.closest('[data-brclose]'))){$('[data-pb="'+b.dataset.brclose+'"]').hidden=true;return}
    if((b=t.closest('[data-ppgo]'))){var k=b.dataset.ppgo,v=$('[data-pp="'+k+'"]').value.trim();if(v)choose(k,v);return}
    if((b=t.closest('[data-unpick]'))){var k2=b.dataset.unpick;pick[k2]=null;$('[data-pc="'+k2+'"]').innerHTML='';updAnalyse();updAte();if($('#dv-ares'))$('#dv-ares').innerHTML='';lastShown.ate=null;$('#dv-hres').innerHTML='';lastShown.pair=null;$('[data-pq="'+k2+'"]').focus();return}
    if(t.closest('#dv-aana')){var bt=$('#dv-aana'),ma0=manque('abase','aautre');if(ma0)return signaler(ma0,'aautre');if(bt.disabled)return;bt.disabled=true;$('#dv-ahint2').innerHTML='<span class="fzspin"></span> Lancement…';
      post('/api/atelier/analyse',{base:pick.abase.path,src:pick.aautre.path}).then(function(r){updAte();if(r.error)return toast(r.error);toast(r.added?'Comparaison lancée : suivez-la en haut de la page':'Déjà en cours');lastShown.ate=null;refresh()});return}
    if(t.closest('#dv-analyse')){var bh=$('#dv-analyse'),mh=manque('base','src');if(mh)return signaler(mh,'src');if(bh.disabled)return;bh.disabled=true;$('#dv-ahint').innerHTML='<span class="fzspin"></span> Lancement…';
      post('/api/dv/hybrid',{base:pick.base.path,src:pick.src.path,mode:'analyse'}).then(function(r){updAnalyse();if(r.error)return toast(r.error);toast(r.added?'Analyse lancée':'Déjà en cours');lastShown.pair=null;refresh()});return}
    if((b=t.closest('[data-make]'))){var id=+b.dataset.id, mode=b.dataset.make, fc=$('[data-force="'+id+'"]'), force=!!(fc&&fc.checked);
      if(fc&&!force){toast('Cochez d\'abord la case des réserves');return}
      var pch=pistesChoisies(id);if(pch&&!pch.audio){toast('Coche au moins une piste audio');return}
      api('/api/dv/job/'+id).then(function(d){var go=function(){post('/api/dv/hybrid',{base:d.base,src:d.src,mode:mode,force:force,confirm:mode==='replace',analyse:pch?id:null,pistes:pch?{base:pch.base,autre:pch.autre}:null}).then(function(r){if(r.error)return toast(r.error);toast(mode==='test'?'Fabrication de la copie de test lancée':'Fabrication lancée');$('#dv-modal').hidden=true;lastShown.pair=null;refresh()})};
        if(mode==='replace')modal('Remplacer la base ?','« '+d.base.split('/').pop()+' » sera remplacé par la version avec Dolby Vision, après un contrôle complet du fichier fabriqué. L\'original part dans la Corbeille de MouFlencoder (restaurable).',go,'Fabriquer et remplacer');else go()});return}
    if((b=t.closest('[data-amake]'))){var ia=+b.dataset.id,ma=b.dataset.amake,pa=pistesChoisies(ia);if(!pa)return toast('Pistes introuvables : rouvre le rapport');if(!pa.audio)return toast('Coche au moins une piste audio');
      var go5=function(){post('/api/atelier/fabriquer',{job:ia,mode:ma,confirm:ma==='replace',pistes:{base:pa.base,autre:pa.autre}}).then(function(r){if(r.error)return toast(r.error);toast(ma==='test'?'Copie de test lancée : suivez-la en haut de la page':'Fabrication lancée : suivez-la en haut de la page');$('#dv-modal').hidden=true;lastShown.ate=null;refresh()})};
      if(ma==='replace')modal('Remplacer le fichier ?','Le fichier gardé va être refait avec les '+(pa.base.length+pa.autre.ids.length)+' pistes cochées (dont '+pa.autre.ids.length+' de l\'autre version, recalées). Son image n\'est pas réencodée et elle est vérifiée identique avant le remplacement ; l\'original part dans la Corbeille (restaurable).',go5,'Fabriquer et remplacer');else go5();return}
    if((b=t.closest('[data-fix]'))){var p=b.dataset.path,m=b.dataset.fix,go2=function(){post('/api/dv/fix',{path:p,mode:m,confirm:m==='replace'}).then(function(r){if(r.error)return toast(r.error);toast(r.added?'Réparation lancée':'Déjà en file');$('#dv-modal').hidden=true;refresh();if(LIBD)loadLib()})};
      if(m==='replace')modal('Réparer et remplacer ?','La couche Dolby Vision de « '+p.split('/').pop()+' » va être recalée puis réinjectée (la vidéo n\'est pas réencodée). Le fichier n\'est remplacé qu\'après un contrôle complet ; l\'original part en Corbeille.',go2,'Réparer et remplacer');else go2();return}
    if((b=t.closest('[data-strip]'))){var ps=b.dataset.path,ms=b.dataset.strip,go4=function(){post('/api/dv/strip',{path:ps,mode:ms,confirm:ms==='replace'}).then(function(r){if(r.error)return toast(r.error);toast(r.added?'Retrait de la couche lancé : suivez-le en haut de la page':'Déjà en file');$('#dv-modal').hidden=true;refresh();if(LIBD)loadLib()})};
      if(ms==='replace')modal('Enlever la couche Dolby Vision ?','La couche Dolby Vision de « '+ps.split('/').pop()+' » ne correspond pas à l\'image : elle va être retirée et le fichier restera en HDR10 (la vidéo n\'est pas réencodée, l\'image reste identique). Sur la télé, le film passera en HDR10 au lieu de Dolby Vision, sans luminosité qui change au mauvais moment. Le fichier n\'est remplacé qu\'après un contrôle complet ; l\'original part dans la Corbeille (restaurable).',go4,'Enlever et remplacer');else go4();return}
    if((b=t.closest('[data-gen]'))){var pg=b.dataset.path,mg=b.dataset.gen,go3=function(){post('/api/dv/gen',{path:pg,mode:mg,confirm:mg==='replace'}).then(function(r){if(r.error)return toast(r.error);toast(r.added?'Génération lancée':'Déjà en file');$('#dv-modal').hidden=true;refresh()})};
      if(mg==='replace')modal('Générer et remplacer ?','Une nouvelle couche Dolby Vision va être générée depuis le HDR10+ de « '+pg.split('/').pop()+' » et remplacer l\'actuelle (la vidéo n\'est pas réencodée). Le fichier n\'est remplacé qu\'après un contrôle complet ; l\'original part en Corbeille.',go3,'Générer et remplacer');else go3();return}
    if((b=t.closest('[data-rep]'))){openReport(+b.dataset.rep);return}
    if((b=t.closest('[data-act]'))){agir(b);return}
    if((b=t.closest('[data-actlot]'))){agirLot(b);return}
    if((b=t.closest('[data-cotelot]'))){var ck=b.dataset.cotelot.split('\n'),bc=b;bc.disabled=true;bc.innerHTML='<span class="fzspin"></span> …';
      ck.reduce(function(pr,k){return pr.then(function(){return post('/api/dv/cote',{cle:k,on:true})})},Promise.resolve()).then(function(){toast(ck.length+' épisodes ignorés : ils sont dans « Terminé › Ignorés »');HIST=null;histSig='';refresh()});return}
    if((b=t.closest('[data-lotval]'))){var cl=b.dataset.lotval.split('\n'),bl=b;modal('Classer '+cl.length+' fichiers comme bons ?','Leur seul passage décalé est dans le générique de fin : ça ne se voit pas. Ils passent dans « Terminé › Réglés ».',function(){bl.disabled=true;bl.innerHTML='<span class="fzspin"></span> Classement…';
      cl.reduce(function(pr,k){return pr.then(function(){return post('/api/dv/valider',{cle:k})})},Promise.resolve()).then(function(){toast(cl.length+' fichiers classés comme bons');HIST=null;histSig='';refresh()})},'Classer');return}
    if(t.closest('#dv-pause')){var np=!ST.paused;post('/api/dv/pause',{paused:np}).then(function(r){ST.paused=r.paused;renderRun();toast(r.paused?'Dolby Vision en pause : un travail en cours est gelé sur place':'Dolby Vision relancé')});return}
    if(t.closest('[data-dvcancel]')){post('/api/dv/cancel').then(function(){toast('Annulation demandée');refresh()});return}
    if((b=t.closest('[data-dvmv]'))){var mv=b.dataset.dvmv.split('|'), ids=selIds();
      var corps=(mv[1]==='top'||mv[1]==='bottom')&&jsel[mv[0]]&&ids.length>1?{dir:mv[1],ids:ids}:{id:+mv[0],dir:mv[1]};
      post('/api/dv/move',corps).then(function(r){if(corps.ids)toast(r.moved+' travaux mis '+(mv[1]==='top'?'tout en haut':'tout en bas'));refresh()});return}
    if((b=t.closest('[data-dvmsel]'))){var dm=b.dataset.dvmsel, sl=selIds();if(dm==='none'){jsel={};renderJobs();return}
      if(!sl.length){toast('Cochez d\'abord des travaux');return}
      post('/api/dv/move',{dir:dm,ids:sl}).then(function(r){toast(r.moved+' '+(r.moved>1?'travaux':'travail')+' mis '+(dm==='top'?'tout en haut':'tout en bas'));jsel={};refresh()});return}
    if((b=t.closest('[data-dvqs]'))){jsel[b.dataset.dvqs]=b.checked;var sn=document.getElementById('dv-jsn');if(sn)sn.textContent=selTxt();return}
    if((b=t.closest('[data-dvrm]'))){post('/api/dv/remove',{id:+b.dataset.dvrm}).then(refresh);return}
    if((b=t.closest('[data-dvhd] summary'))){var hd=b.parentNode;histOpen[hd.dataset.dvhd]=!hd.open;return}
    if((b=t.closest('[data-dvho]'))){var k=b.dataset.dvho;histOpen[k]=!histOpen[k];renderJobs();return}
    if((b=t.closest('[data-dvcote]'))){var on=b.dataset.on==='1';b.disabled=true;b.textContent=on?'Mise de côté…':'Retour…';
      post('/api/dv/cote',{cle:b.dataset.dvcote,on:on}).then(function(r){if(r.error)return toast(r.error);toast(on?'Ignoré : il est dans « Terminé › Ignorés », et revient si un nouveau travail le concerne':'Remis dans « À faire »');HIST=null;histSig='';refresh();if(LIBD)loadLib()});return}
    if((b=t.closest('[data-dvforget]'))){post('/api/dv/forget',{ids:b.dataset.dvforget.split(',').map(Number)}).then(function(){HIST=null;refresh()});return}
    if((b=t.closest('[data-jv]'))){jobVue=b.dataset.jv;try{localStorage.setItem('mf-dv-jv',jobVue)}catch(e){}renderJobs();return}
    if(t.closest('[data-dvclear]')){modal('Effacer tout l\'historique ?','Les rapports de tous les travaux terminés seront effacés. Les verdicts de la liste « Contrôler » restent affichés.',function(){post('/api/dv/clear').then(function(){HIST=null;refresh()})},'Effacer');return}
    if((b=t.closest('[data-lf]'))){libF=b.dataset.lf;libMax=400;renderLib();return}
    if(t.closest('#dv-lmore')){libMax+=400;renderLib();return}
    if(t.closest('#dv-jmore')){jobLim+=400;refresh();return}
    if((b=t.closest('[data-lsel]'))){libSel[b.dataset.lsel]=b.checked;renderLib();return}
    if((b=t.closest('[data-gsel]'))){var g=b.dataset.gsel,on=b.checked;visibles().forEach(function(x){var k3=x.c==='films'?'Films · '+x.n:x.n;if(k3===g&&!x.v&&!x.q)libSel[x.p]=on});renderLib();return}
    if((b=t.closest('[data-fixgrp]'))){var gk=b.dataset.fixgrp;reparerLot(visibles().filter(function(x){return (x.c==='films'?'Films · '+x.n:x.n)===gk&&aReparer(x)}),gk);return}
    if(t.closest('#dv-lfixall')){reparerLot(visibles().filter(aReparer),'Filtre actuel');return}
    if((b=t.closest('tr.grp'))){var g2=b.dataset.grp;libOpen[g2]=!libOpen[g2];renderLib();return}
    if(t.closest('#dv-lall')){var nb=0;visibles().forEach(function(x){if(!x.v&&!x.q){libSel[x.p]=true;nb++}});if(!nb)toast('Rien à cocher : tout est déjà contrôlé ou en cours');renderLib();return}
    if((b=t.closest('[data-recheck]'))){var pr=b.dataset.recheck;modal('Recontrôler ce fichier ?','« '+pr.split('/').pop()+' » a déjà été contrôlé. Le relire prend quelques minutes, sans rien modifier.',function(){post('/api/dv/check',{paths:[pr],force:true,front:true}).then(function(r){toast(r.added?'Contrôle ajouté en tête de file':'Déjà en file');refresh();loadLib()})},'Recontrôler');return}
    if(t.closest('#dv-lnone')){libSel={};renderLib();return}
    if((b=t.closest('#dv-lgo,#dv-lgo1'))){var prio=b.id==='dv-lgo1',ps=Object.keys(libSel).filter(function(k){return libSel[k]});post('/api/dv/check',{paths:ps,front:prio}).then(function(r){toast(r.added+' contrôle'+(r.added>1?'s':'')+' ajouté'+(r.added>1?'s':'')+(prio?' en tête de file':'')+(r.skipped?' · '+r.skipped+' déjà fait'+(r.skipped>1?'s':'')+', ignoré'+(r.skipped>1?'s':''):''));libSel={};refresh();loadLib()});return}
  }

  function refresh(){return api('/api/dv/state?n='+jobLim).then(function(s){var prev=ST.current&&ST.current.id;ST=s;renderRun();renderJobs();showPair();showAte();lotRefresh('ate');lotRefresh('hyb');var cn=document.getElementById('c-dv');if(cn){var q=nbAtt()+s.jobs.filter(function(j){return j.status==='running'}).length;cn.textContent=q||''}
    if(prev&&(!s.current||s.current.id!==prev)&&tab==='ctl')loadLib();
    if(tab==='h10'&&H10&&Date.now()-h10T>4000&&((H10.scan||{}).actif||(prev&&(!s.current||s.current.id!==prev))||H10.items.some(function(x){return x.etat==='attente'||x.etat==='cours'})))loadH10()}).catch(function(){})}
  function restore(){try{tab=localStorage.getItem('mf-dv-tab')||'faire';var pk=JSON.parse(localStorage.getItem('mf-dv-pick')||'{}');if(pk.base)choose('base',pk.base);if(pk.src)choose('src',pk.src)}catch(e){}setTab(tab)}
  window.MFDV={open:function(){build();if(!open_){open_=true;if(!ROOT.dataset.restored){ROOT.dataset.restored='1';restore()}refresh();clearInterval(timer);timer=setInterval(function(){if(!document.hidden)refresh()},3000)}},
    close:function(){open_=false;clearInterval(timer)}};
  var sec=document.getElementById('v-dv');if(sec&&!sec.hidden)window.MFDV.open();      // page ouverte directement sur #dv (ce script est chargé après le routage)
})();
