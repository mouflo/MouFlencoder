/* MouFlencoder — page « Pistes » (08/12) : l'Atelier de pistes sorti du module Dolby Vision.
   Deux versions d'un même film (ou d'une même saison) : on garde l'image de l'une et on choisit les pistes audio et sous-titres
   des deux. Calage au son (quelques secondes, plus de relecture de l'image), refus immédiat si les montages diffèrent.
   En haut, toujours visible : ce qui tourne. Les travaux passent dans la file du module Dolby Vision, en tête et même un jour rouge. */
(function(){
  'use strict';
  var $=function(s,r){return (r||document).querySelector(s)}, $$=function(s,r){return Array.prototype.slice.call((r||document).querySelectorAll(s))};
  function api(p,o){o=o||{};o.credentials='same-origin';o.headers={'Content-Type':'application/json'};
    return fetch(p,o).then(function(r){if(r.redirected||r.status===401){location.href='/login';throw new Error('connexion')}return r.json().catch(function(){return {error:'réponse illisible'}})})}
  function post(p,b){return api(p,{method:'POST',body:JSON.stringify(b||{})})}
  var esc=function(s){return String(s==null?'':s).replace(/&/g,'&amp;').replace(/</g,'&lt;').replace(/>/g,'&gt;').replace(/"/g,'&quot;')};
  var toast=function(t){window.MF_toast?MF_toast(t):alert(t)};
  var modal=function(t,p,yes,lbl){window.MF_modal?MF_modal(t,p,yes,lbl):(confirm(t+'\n\n'+p)&&yes())};
  var nom=function(p){p=String(p||'');return p.slice(p.lastIndexOf('/')+1)};
  var fmtDate=function(ts){if(!ts)return '';var d=new Date(ts*1000);return d.toLocaleDateString('fr-FR',{day:'numeric',month:'short'})+' '+d.toLocaleTimeString('fr-FR',{hour:'2-digit',minute:'2-digit'})};
  var fmtMo=function(m){m=+m||0;return m>=1024?(m/1024).toFixed(1).replace('.',',')+' Go':m+' Mo'};
  var plur=function(n,un,des){return n+' '+(n>1?(des||un+'s'):un)};
  var SPIN='<span class="pi-spin" aria-hidden="true"></span>';
  var MODE={analyse:'Comparaison',test:'Copie de test',replace:'Remplacement'};

  var ROOT=null, open_=false, timer=null, S={jobs:[],current:null}, onglet='un', P={base:null,autre:null}, sq={}, rep={}, chk={}, browse={}, D={b:null,a:null}, lot=null, lotSel={}, lotVu='', lots=[];
  try{onglet=localStorage.getItem('mf-pi-tab')||'un';lot=+localStorage.getItem('mf-pi-lot')||null}catch(e){}

  var CSS='\
#v-pi{gap:0;min-height:100vh}\
#v-pi .pi-bar{position:sticky;top:var(--pi-top,0px);z-index:12;margin:0 -28px;padding:10px 28px;background:color-mix(in srgb,var(--bg) 92%,transparent);backdrop-filter:blur(10px);border-bottom:1px solid var(--line-soft);display:grid;gap:8px}\
#v-pi .pi-live{display:grid;gap:5px;font-size:13.5px;min-width:0}\
#v-pi .pi-live .l{display:flex;gap:8px;align-items:baseline;min-width:0}\
#v-pi .pi-live b{flex:none;font-weight:600}\
#v-pi .pi-live .t{overflow:hidden;text-overflow:ellipsis;white-space:nowrap;min-width:0;color:var(--fg2)}\
#v-pi .pi-live .warn b{color:var(--warn)}\
#v-pi .pi-prog{height:6px;border-radius:99px;background:var(--raised);overflow:hidden}\
#v-pi .pi-prog i{display:block;height:100%;background:var(--accent);border-radius:99px;transition:width .6s}\
#v-pi .pi-tabs{display:flex;gap:6px;overflow-x:auto;scrollbar-width:none}\
#v-pi .pi-tabs::-webkit-scrollbar{display:none}\
#v-pi .pi-tabs .btn{flex:none;white-space:nowrap}\
#v-pi .pi-tabs .btn i{font-style:normal;font-weight:700;margin-left:2px}\
#v-pi .pi-main{display:grid;gap:16px;margin-top:16px;min-width:0}\
#v-pi .pi-note{font-size:13.5px;color:var(--fg2);line-height:1.5}\
#v-pi .pi-picks{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:16px}\
#v-pi .pi-pick{display:grid;gap:10px;min-width:0;padding:16px;align-content:start}\
#v-pi .pi-pick h2,#v-pi .pi-card h2{margin:0;font-size:16px;display:flex;gap:10px;align-items:center;justify-content:flex-start;text-align:left}\
#v-pi .pi-num{display:inline-grid;place-items:center;width:26px;height:26px;border-radius:50%;background:var(--accent-soft);color:var(--accent);font-size:13px;font-weight:700;flex:none}\
#v-pi .pi-pick .sub{margin:0;font-size:13px;color:var(--fg3)}\
#v-pi .pi-pick input[type=text]{width:100%;min-width:0}\
#v-pi .pi-res{display:grid;gap:4px;max-height:300px;overflow-y:auto;overscroll-behavior:contain}\
#v-pi .pi-res button,#v-pi .pi-br button.f{display:grid;gap:2px;text-align:left;padding:8px 10px;border:1px solid var(--line-soft);border-radius:9px;background:var(--panel);color:var(--fg);font:inherit;font-size:13.5px;cursor:pointer;overflow-wrap:anywhere}\
#v-pi .pi-res button small,#v-pi .pi-br button small{color:var(--fg3);font-size:12px}\
#v-pi .pi-res button:hover,#v-pi .pi-br button:hover{border-color:var(--accent)}\
#v-pi .pi-chosen{display:grid;gap:4px;padding:10px 12px;border-radius:10px;background:var(--raised);font-size:13.5px;overflow-wrap:anywhere}\
#v-pi .pi-chosen b{font-weight:600}\
#v-pi .pi-chosen small{color:var(--fg3)}\
#v-pi .pi-chosen .row{display:flex;gap:6px;flex-wrap:wrap;margin-top:4px}\
#v-pi .pi-br{display:grid;gap:6px;padding:10px;border:1px solid var(--line-soft);border-radius:10px}\
#v-pi .pi-br .chem{font-size:12.5px;color:var(--fg2);overflow-wrap:anywhere}\
#v-pi .pi-br .chips{display:flex;gap:6px;flex-wrap:wrap}\
#v-pi .pi-br .lst{display:grid;gap:4px;max-height:300px;overflow-y:auto;overscroll-behavior:contain}\
#v-pi .pi-br button.d{text-align:left;padding:7px 10px;border:0;border-radius:8px;background:var(--raised);color:var(--fg);font:inherit;font-size:13.5px;cursor:pointer;overflow-wrap:anywhere}\
#v-pi .pi-card{display:grid;gap:12px;min-width:0;padding:18px}\
#v-pi .pi-go{display:flex;gap:10px;align-items:center;flex-wrap:wrap}\
#v-pi .pi-avis{padding:10px 12px;border-radius:10px;background:var(--raised);font-size:14px;overflow-wrap:anywhere;line-height:1.45}\
#v-pi .pi-avis.ok{background:var(--gain-soft)}#v-pi .pi-avis.bad{background:var(--bad-soft)}#v-pi .pi-avis.warn{background:var(--warn-soft)}\
#v-pi .pi-ctl{display:grid;gap:6px;font-size:13.5px}\
#v-pi .pi-ctl div{display:grid;grid-template-columns:20px minmax(0,1fr);gap:8px;overflow-wrap:anywhere}\
#v-pi .pi-ctl i{font-style:normal;font-weight:700}#v-pi .pi-ctl i.ok{color:var(--gain)}#v-pi .pi-ctl i.bad{color:var(--bad)}#v-pi .pi-ctl i.warn{color:var(--warn)}\
#v-pi .pi-pk{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:14px}\
#v-pi .pi-g{display:grid;gap:6px;align-content:start;min-width:0}\
#v-pi .pi-g h3{margin:0;font-size:14px;overflow-wrap:anywhere}\
#v-pi .pi-g h4{margin:6px 0 0;font-size:12px;text-transform:uppercase;letter-spacing:.04em;color:var(--fg3)}\
#v-pi .pi-r{display:grid;grid-template-columns:auto minmax(0,1fr);gap:10px;padding:9px 10px;border:1px solid var(--line-soft);border-radius:10px;cursor:pointer;font-size:13.5px}\
#v-pi .pi-r input{margin-top:3px}\
#v-pi .pi-r.off{opacity:.55;cursor:default}\
#v-pi .pi-r .c{display:grid;gap:3px;min-width:0}\
#v-pi .pi-r .c small{color:var(--fg2);font-size:12.5px;overflow-wrap:anywhere}\
#v-pi .pi-r .c small.bad{color:var(--bad)}\
#v-pi .pi-tags{display:flex;gap:4px;flex-wrap:wrap}\
#v-pi .pi-act{position:sticky;bottom:0;z-index:5;display:flex;gap:8px;flex-wrap:wrap;margin:0 -18px -18px;padding:12px 18px calc(12px + env(safe-area-inset-bottom,0px));background:color-mix(in srgb,var(--panel) 94%,transparent);backdrop-filter:blur(8px);border-top:1px solid var(--line-soft);border-radius:0 0 14px 14px}\
#v-pi .pi-act .btn{justify-content:center}#v-pi .pi-act .btn.primary{flex:1 1 220px}\
#v-pi .pi-rows{display:grid;gap:6px}\
#v-pi .pi-row{display:flex;gap:10px;align-items:center;justify-content:space-between;flex-wrap:wrap;padding:10px 14px;font-size:13.5px}\
#v-pi .pi-row .l{display:grid;gap:2px;min-width:0;flex:1 1 260px}\
#v-pi .pi-row .l b{font-weight:600;overflow-wrap:anywhere}\
#v-pi .pi-row .l span{color:var(--fg2);font-size:12.5px;overflow-wrap:anywhere}\
#v-pi .pi-eps{display:grid;gap:4px;max-height:420px;overflow-y:auto;overscroll-behavior:contain}\
#v-pi .pi-ep{display:grid;grid-template-columns:56px minmax(0,1fr) auto;gap:8px;align-items:center;padding:6px 8px;border-radius:8px;font-size:13px}\
#v-pi .pi-ep:nth-child(odd){background:var(--raised)}\
#v-pi .pi-ep span{overflow-wrap:anywhere;color:var(--fg2)}#v-pi .pi-ep small{display:block;color:var(--fg3)}\
#v-pi .pi-ep.bad span{color:var(--bad)}\
#v-pi .pi-vide{padding:26px 18px;text-align:center;display:grid;gap:6px;justify-items:center;color:var(--fg2)}\
#v-pi .pi-spin{display:inline-block;width:11px;height:11px;border:2px solid currentColor;border-right-color:transparent;border-radius:50%;animation:pispin .8s linear infinite;vertical-align:-1px;margin-right:4px}\
@keyframes pispin{to{transform:rotate(360deg)}}\
@media (prefers-reduced-motion:reduce){#v-pi .pi-spin{animation:none;opacity:.6}}\
@media (max-width:1000px){#v-pi .pi-bar{margin:0 -16px;padding:8px 16px}}\
@media (max-width:760px){#v-pi .pi-picks,#v-pi .pi-pk{grid-template-columns:minmax(0,1fr)}#v-pi .pi-card{padding:14px}#v-pi .pi-act{margin:0 -14px -14px;padding:10px 14px calc(10px + env(safe-area-inset-bottom,0px))}#v-pi .pi-act .btn{flex:1 1 auto}#v-pi .pi-ep{grid-template-columns:48px minmax(0,1fr)}#v-pi .pi-ep .btn{grid-column:2;justify-self:start}}';

  /* ---------- données ---------- */
  function pj(){return (S.jobs||[]).filter(function(j){return j.kind==='atelier'})}
  function enCours(){var c=S.current;if(!c||!c.id)return null;var j=(S.jobs||[]).filter(function(x){return x.id===c.id})[0];return j?{job:j,c:c}:{job:null,c:c}}
  function derniere(base,src){return pj().filter(function(j){return j.mode==='analyse'&&j.base===base&&j.src===src}).sort(function(a,b){return b.id-a.id})[0]||null}
  function fabs(base,src,apres){return pj().filter(function(j){return j.mode!=='analyse'&&j.base===base&&j.src===src&&j.id>apres}).sort(function(a,b){return b.id-a.id})}

  /* ---------- bandeau ---------- */
  function barHtml(){var e=enCours(),att=pj().filter(function(j){return j.status==='queued'}),h='';
    if(e&&e.job&&e.job.kind==='atelier'){var pct=Math.max(0,Math.min(100,e.c.pct||0));
      h='<div class="l"><b>'+SPIN+(MODE[e.job.mode]||'Travail')+' '+Math.round(pct)+' %</b><span class="t">'+esc(nom(e.job.base))+(e.c.step?' — '+esc(e.c.step):'')+'</span></div><div class="pi-prog"><i style="width:'+pct+'%"></i></div>'+(e.c.blocked?'<div class="l warn"><b>En pause</b><span class="t">'+esc(e.c.blocked)+'</span></div>':'')}
    else if(att.length){var why=S.paused?'module Dolby Vision en pause (manuel) : relance-le depuis sa page':e&&e.job?'un contrôle Dolby Vision se termine, puis c\'est son tour (en tête de file)':S.attente||'démarrage dans quelques secondes';
      h='<div class="l warn"><b>⏳ '+plur(att.length,'travail','travaux')+' de pistes en attente</b><span class="t">'+esc(why)+'</span></div>'}
    else h='<div class="l"><b>Rien en cours</b><span class="t">Choisissez deux versions d\'un même film pour comparer leurs pistes.</span></div>';
    var n=pj().filter(function(j){return j.status==='done'||j.status==='error'}).length;
    var tab=function(k,l,c){return '<button class="btn sm" data-pitab="'+k+'" aria-pressed="'+(onglet===k)+'">'+l+(c?' <i>'+c+'</i>':'')+'</button>'};
    return '<div class="pi-live" aria-live="polite">'+h+'</div><div class="pi-tabs">'+tab('un','Un film')+tab('lot','Une saison')+tab('hist','Historique',n||'')+'</div>'}

  /* ---------- choix d'un fichier ---------- */
  function pickHtml(k,n,titre,sub){var c=P[k];
    if(c)return '<div class="card pi-pick"><h2><span class="pi-num">'+n+'</span>'+titre+'</h2><div class="pi-chosen"><b>'+esc(nom(c.p))+'</b><small>'+esc(c.p.slice(0,c.p.lastIndexOf('/')))+'</small>'+(c.hint?'<small>'+esc(c.hint)+'</small>':'')+'<div class="row"><button class="btn sm" data-piun="'+k+'">Changer</button></div></div></div>';
    return '<div class="card pi-pick"><h2><span class="pi-num">'+n+'</span>'+titre+'</h2><p class="sub">'+sub+'</p>\
<input type="text" class="search" data-piq="'+k+'" placeholder="Rechercher un titre (ex. : transformers 2014)" autocomplete="off" aria-label="Rechercher : '+esc(titre)+'">\
<div class="pi-res" data-pir="'+k+'"></div>\
<div><button class="btn sm" data-pibr="'+k+'">📁 Parcourir mes dossiers</button></div><div data-pibx="'+k+'"></div>\
<details><summary class="sub" style="cursor:pointer">Coller un chemin complet</summary><div style="display:flex;gap:6px;margin-top:6px"><input type="text" data-pip="'+k+'" placeholder="/mnt/media/…" style="flex:1;min-width:0"><button class="btn sm" data-pipgo="'+k+'">OK</button></div></details></div>'}
  function chercher(k,q){var box=$('[data-pir="'+k+'"]',ROOT);if(!box)return;var n=sq[k]=(sq[k]||0)+1;if(q.trim().length<2){box.innerHTML='';return}
    box.innerHTML='<span class="sub">'+SPIN+'Recherche…</span>';
    api('/api/dv/search?k='+(k==='autre'?'src':'base')+'&q='+encodeURIComponent(q)).then(function(l){if(n!==sq[k])return;
      box.innerHTML=l.length?l.map(function(r){var hint=(r.vr?r.vr+' · ':'')+(r.h?r.h+'p · ':'')+fmtMo(r.sz)+' · '+r.o;return '<button data-pipick="'+k+'" data-path="'+esc(r.p)+'" data-hint="'+esc(hint)+'">'+esc(r.file)+'<small>'+esc(hint)+'</small></button>'}).join('')
        :'<span class="sub">Aucun fichier trouvé (médiathèque, téléchargements et poubelles Sonarr/Radarr).</span>'})}
  function choisir(k,p,hint){P[k]={p:p,hint:hint||''};try{localStorage.setItem('mf-pi-'+k,JSON.stringify(P[k]))}catch(e){}browse[k]=null;renderMain()}

  /* navigateur de dossiers : fichiers (k = base / autre) ou dossiers de saison (k = db / da) */
  function parcourir(k,dir){var box=$('[data-pibx="'+k+'"]',ROOT);if(!box)return;browse[k]=dir||'';box.innerHTML='<div class="pi-br"><span class="sub">'+SPIN+'Lecture du dossier…</span></div>';
    api('/api/dv/parcourir?dir='+encodeURIComponent(dir||'')).then(function(r){if(r.error){box.innerHTML='<div class="pi-br"><span class="sub">'+esc(r.error)+'</span></div>';return}
      var dossierSeul=k==='db'||k==='da',h='<div class="pi-br"><div class="chips">'+(r.raccourcis||[]).map(function(x){return '<button class="btn sm" data-pinav="'+k+'" data-dir="'+esc(x.p)+'">'+esc(x.n)+'</button>'}).join('')+'</div>';
      h+='<div class="chem">📂 '+esc(r.chemin||r.nom||r.dir)+'</div>';
      if(dossierSeul&&r.chemin)h+='<div><button class="btn sm primary" data-pidir="'+k+'" data-dir="'+esc(r.dir)+'" data-nb="'+(r.fichiers||[]).length+'">Choisir ce dossier ('+plur((r.fichiers||[]).length,'vidéo')+')</button></div>';
      h+='<div class="lst">'+(r.parent?'<button class="d" data-pinav="'+k+'" data-dir="'+esc(r.parent)+'">⬆ Dossier parent</button>':'')+(r.dossiers||[]).map(function(x){return '<button class="d" data-pinav="'+k+'" data-dir="'+esc(x.p)+'">📁 '+esc(x.n)+'</button>'}).join('');
      if(!dossierSeul)h+=(r.fichiers||[]).map(function(x){return '<button class="f" data-pipick="'+k+'" data-path="'+esc(x.p)+'" data-hint="'+esc(fmtMo(x.sz))+'">🎬 '+esc(x.n)+'<small>'+fmtMo(x.sz)+'</small></button>'}).join('');
      h+=(r.trop?'<span class="sub">Dossier très grand : seule une partie est affichée.</span>':'')+'</div><div><button class="btn sm" data-pibrx="'+k+'">Fermer</button></div></div>';box.innerHTML=h})}

  /* ---------- un film ---------- */
  function unHtml(){return '<p class="pi-note">Choisissez la version dont vous gardez l\'image, puis une autre version du même film ou du même épisode. Les deux fichiers sont calés au son en quelques secondes, chaque piste est décrite en clair (format, débit, qualité) et vérifiée au son. Vous cochez ce que vous gardez ; <b>l\'image n\'est jamais réencodée</b> et l\'original part dans la Corbeille. Les montages trop différents (version longue contre version cinéma) sont refusés tout de suite.</p>\
<div class="pi-picks">'+pickHtml('base',1,'Fichier gardé','Son image est conservée telle quelle (Dolby Vision compris), avec ses pistes si vous le voulez.')+pickHtml('autre',2,'Autre version','Ses pistes audio et sous-titres peuvent être reprises.')+'</div>\
<div id="pi-res"></div><div id="pi-recents"></div>'}
  function resHtml(){if(!P.base||!P.autre)return '<div class="card pi-card"><h2><span class="pi-num">3</span>Comparer les pistes</h2><p class="pi-note" style="margin:0">'+(!P.base?'Choisissez d\'abord le fichier gardé (case 1).':'Choisissez l\'autre version (case 2).')+'</p></div>';
    if(P.base.p===P.autre.p)return '<div class="card pi-card"><p class="pi-note" style="margin:0">Les deux cases contiennent le même fichier : changez l\'une des deux.</p></div>';
    var j=derniere(P.base.p,P.autre.p),go='<button class="btn primary" data-pigo>'+(j?'Comparer à nouveau':'Comparer les pistes')+'</button>';
    if(!j)return '<div class="card pi-card"><h2><span class="pi-num">3</span>Comparer les pistes</h2><p class="pi-note" style="margin:0">Lecture seule, quelques secondes à une minute : rien n\'est modifié à cette étape.</p><div class="pi-go">'+go+'</div></div>';
    if(j.status==='queued'||j.status==='running'){var e=enCours(),pct=e&&e.job&&e.job.id===j.id?Math.round(e.c.pct||0):0;
      return '<div class="card pi-card"><h2><span class="pi-num">3</span>'+(j.status==='running'?SPIN+'Comparaison en cours':'⏳ Comparaison en attente')+'</h2>'+(j.status==='running'?'<div class="pi-prog"><i style="width:'+pct+'%"></i></div><p class="pi-note" style="margin:0">'+esc((e&&e.c.step)||'')+'</p>':'<p class="pi-note" style="margin:0">Elle passe en tête de la file : le bandeau en haut dit ce qu\'elle attend.</p>')+'</div>'}
    var d=rep[j.id];if(!d||Number(d.finished)!==Number(j.finished)){if(!d||!d.charge)charger(j);return '<div class="card pi-card"><p class="pi-note" style="margin:0">'+SPIN+'Lecture du résultat…</p></div>'}
    return rapportHtml(d,go)}
  function charger(j){rep[j.id]={charge:true,finished:-1};api('/api/dv/job/'+j.id).then(function(d){if(d&&!d.error){d.charge=false;rep[j.id]=d}else rep[j.id]={finished:j.finished,erreur:(d&&d.error)||'introuvable'};renderRes()})}
  function tagNiv(n){return {'Sans perte':'ok','Très bonne':'ok','Bonne':'info','Moyenne':'warn','Faible':'bad'}[n]||'mute'}
  function rapportHtml(d,go){var r=d.result||{},c=r.pistes,ok=d.verdict==='ATELIER_OK',ton=d.status==='error'?'bad':ok?'ok':'bad';
    var h='<div class="card pi-card"><h2><span class="pi-num">3</span>'+(ok?'Pistes comparées : cochez ce que vous gardez':d.status==='error'?'La comparaison a échoué':'Pistes non reprenables')+'</h2>';
    h+='<div class="pi-avis '+ton+'">'+esc(d.summary||d.erreur||'')+'</div>';
    if((r.controles||[]).length)h+='<div class="pi-ctl">'+r.controles.map(function(x){return '<div><i class="'+(x.etat==='ok'?'ok':x.etat==='bad'?'bad':'warn')+'">'+(x.etat==='ok'?'✓':x.etat==='bad'?'✕':'!')+'</i><span><b>'+esc(x.nom)+' :</b> '+esc(x.texte)+'</span></div>'}).join('')+'</div>';
    if(c&&c.base){var row=function(x,pf){var a=x.type==='audio',key=d.id+':'+pf+':'+x.id,on=chk[key]!==undefined?chk[key]:x.coche;
        return '<label class="pi-r'+(x.bloque?' off':'')+'"><input type="checkbox" data-pick-k="'+esc(key)+'"'+(on&&!x.bloque?' checked':'')+(x.bloque?' disabled':'')+'><span class="c"><span><b>'+(a?'🔊 ':'💬 ')+esc(x.variante)+(x.force?' · forcés':'')+'</b> · '+esc(x.format||'')+(a?' '+esc(x.canaux||'')+(x.kbps?' · '+x.kbps+' kb/s':''):'')+'</span>'+
          '<span class="pi-tags">'+(a&&x.niveau?'<span class="tag '+tagNiv(x.niveau)+'">'+esc(x.niveau)+'</span>':'')+(x.mieux?'<span class="tag ok">Meilleure</span>':'')+(x.defaut?'<span class="tag mute">par défaut</span>':'')+'</span>'+
          (x.titre?'<small>« '+esc(x.titre)+' »</small>':'')+(x.avis?'<small>'+esc(x.avis)+'</small>':'')+(x.son&&x.son.phrase&&!x.bloque?'<small>🎧 '+esc(x.son.phrase)+'</small>':'')+(x.bloque?'<small class="bad">'+esc(x.bloque)+'</small>':'')+'</span></label>'};
      var grp=function(t,l,pf){var au=l.filter(function(x){return x.type==='audio'}),st=l.filter(function(x){return x.type!=='audio'});
        return '<div class="pi-g"><h3>'+t+'</h3>'+(au.length?'<h4>Audio</h4>'+au.map(function(x){return row(x,pf)}).join(''):'')+(st.length?'<h4>Sous-titres</h4>'+st.map(function(x){return row(x,pf)}).join(''):'')+'</div>'};
      h+='<div class="pi-pk">'+grp('Fichier gardé',c.base,'b')+grp('Autre version',c.autre,'a')+'</div><p class="pi-note" style="margin:0">Après la fabrication, l\'harmonisation remet l\'audio français en premier et applique vos règles de sous-titres.</p>'}
    var f=fabs(d.base,d.src,d.id);
    if(f.length)h+='<div class="pi-rows">'+f.slice(0,4).map(function(x){var st=x.status==='queued'?'⏳ en attente':x.status==='running'?SPIN+'en cours':x.verdict==='FAIT'?'✔ '+esc(x.summary||'fait'):'⚠ '+esc(x.summary||x.status);return '<div class="pi-row"><div class="l"><b>'+MODE[x.mode]+' · '+fmtDate(x.finished||x.added)+'</b><span>'+st+'</span></div></div>'}).join('')+'</div>';
    h+='<div class="pi-act">'+(ok?'<button class="btn" data-pimake="test" data-id="'+d.id+'">Copie de test</button><button class="btn primary" data-pimake="replace" data-id="'+d.id+'">Remplacer le fichier gardé…</button>':'')+(ok?go.replace('btn primary','btn'):go)+'</div></div>';return h}
  function recentsHtml(){var vus={},l=pj().filter(function(j){return j.mode==='analyse'&&j.src}).sort(function(a,b){return b.id-a.id}).filter(function(j){var k=j.base+'|'+j.src;if(vus[k])return false;vus[k]=1;return true}).slice(0,8);
    if(!l.length)return '';return '<div class="card pi-card"><h2 style="font-size:15px">Comparaisons récentes</h2><div class="pi-rows">'+l.map(lignJob).join('')+'</div></div>'}
  function lignJob(j){var st=j.status==='queued'?'⏳ en attente':j.status==='running'?SPIN+'en cours':j.status==='cancelled'?'annulée':(j.label||j.summary||j.status);
    return '<div class="pi-row card"><div class="l"><b>'+esc(nom(j.base))+'</b><span>← '+esc(nom(j.src))+'</span><span>'+(MODE[j.mode]||'')+' · '+fmtDate(j.finished||j.added)+' · '+(j.status==='running'||j.status==='queued'?st:esc(st))+'</span></div><button class="btn sm" data-piopen="'+j.id+'">Ouvrir</button></div>'}

  /* ---------- saison entière ---------- */
  function dirHtml(k,n,titre,sub){var v=D[k==='db'?'b':'a'];
    return '<div class="card pi-pick"><h2><span class="pi-num">'+n+'</span>'+titre+'</h2><p class="sub">'+sub+'</p>'+(v?'<div class="pi-chosen"><b>📁 '+esc(nom(v.p))+'</b><small>'+esc(v.p)+'</small><small>'+plur(v.nb,'vidéo')+'</small><div class="row"><button class="btn sm" data-pibr="'+k+'">Changer</button></div></div>':'<div><button class="btn sm" data-pibr="'+k+'">📁 Choisir un dossier</button></div>')+'<div data-pibx="'+k+'"></div></div>'}
  function lotHtml(){return '<p class="pi-note">Choisissez le dossier de la saison dont vous gardez les images, puis celui de l\'autre version. Les épisodes sont associés par leur numéro et chacun est calé au son séparément (le décalage peut changer d\'un épisode à l\'autre). Vous cochez les pistes <b>une seule fois</b> pour toute la saison.</p>\
<div class="pi-picks">'+dirHtml('db',1,'Saison gardée','Les images de ces épisodes sont conservées telles quelles.')+dirHtml('da',2,'Autre version de la saison','Ses pistes audio et sous-titres peuvent être reprises.')+'</div>\
<div class="card pi-card" id="pi-lprev"><h2><span class="pi-num">3</span>Comparer la saison</h2><p class="pi-note" style="margin:0">Choisissez les deux dossiers.</p></div><div id="pi-lpan"></div><div id="pi-lrec"></div>'}
  function apercu(){var box=$('#pi-lprev',ROOT);if(!box)return;var t='<h2><span class="pi-num">3</span>Comparer la saison</h2>';
    if(!D.b||!D.a){box.innerHTML=t+'<p class="pi-note" style="margin:0">Choisissez les deux dossiers.</p>';return}
    if(D.b.p===D.a.p){box.innerHTML=t+'<p class="pi-note" style="margin:0">Choisissez deux dossiers différents.</p>';return}
    box.innerHTML=t+'<p class="pi-note" style="margin:0">'+SPIN+'J\'associe les épisodes des deux dossiers…</p>';
    api('/api/atelier/apparier?kind=atelier&b='+encodeURIComponent(D.b.p)+'&a='+encodeURIComponent(D.a.p)).then(function(r){if(r.error){box.innerHTML=t+'<div class="pi-avis bad">'+esc(r.error)+'</div>';return}
      var n=r.paires.length,h=t+'<p style="margin:0"><b>'+plur(n,'épisode associé','épisodes associés')+'</b>'+(n?' : '+r.paires.slice(0,40).map(epNom).join(', ')+(n>40?'…':''):'')+'</p>';
      if(r.seul_base.length)h+='<p class="pi-note" style="margin:0">Sans partenaire dans l\'autre version : '+esc(r.seul_base.slice(0,8).join(' · '))+(r.seul_base.length>8?'…':'')+'</p>';
      if(r.seul_autre.length)h+='<p class="pi-note" style="margin:0">Seulement dans l\'autre version : '+esc(r.seul_autre.slice(0,8).join(' · '))+(r.seul_autre.length>8?'…':'')+'</p>';
      if(n)h+='<p class="pi-note" style="margin:0">Lecture seule, quelques secondes par épisode : rien n\'est modifié à cette étape.</p><div class="pi-go"><button class="btn primary" data-pilotgo>Comparer la saison ('+plur(n,'épisode')+')</button></div>';
      box.innerHTML=h})}
  function epNom(x){return (x.s?'S'+String(x.s).padStart(2,'0'):'')+'E'+String(x.e).padStart(2,'0')}
  function lotPanHtml(s){var fini=s.episodes.filter(function(e){return e.ana&&(e.ana.status==='done'||e.ana.status==='error')}).length,n=s.episodes.length,ref=s.episodes.filter(function(e){return e.refus}).length;
    var h='<div class="card pi-card"><h2 style="overflow-wrap:anywhere">📺 '+esc(s.base_dir.split('/').slice(-2).join(' / '))+'</h2><p class="pi-note" style="margin:-6px 0 0;overflow-wrap:anywhere">Pistes reprises de : '+esc(s.autre_dir.split('/').slice(-2).join(' / '))+'</p>';
    h+='<p style="margin:0">'+(fini<n?SPIN:'')+'<b>'+fini+' / '+n+'</b> épisodes comparés · <span style="color:var(--gain)">'+s.n_ok+' prêts</span>'+(ref?' · <span style="color:var(--bad)">'+plur(ref,'refusé')+'</span>':'')+'</p><div class="pi-eps">';
    h+=s.episodes.map(function(e){var a=e.ana,f=e.fab,ic,txt;
      if(!a){ic='·';txt='Pas encore ajouté'}else if(a.status==='queued'){ic='⏳';txt='En attente'}else if(a.status==='running'){ic=SPIN;txt='Comparaison en cours'}
      else if(e.refus||a.status==='error'){ic='⚠';txt=e.refus||a.summary||'Erreur'}else{ic='✔';txt=e.sync||'Prêt'}
      var ft=f?(f.status==='queued'?'⏳ fabrication en attente':f.status==='running'?'fabrication en cours':f.status==='done'&&f.verdict==='FAIT'?(f.mode==='test'?'✔ copie de test prête':'✔ remplacé'):'⚠ '+(f.summary||f.status)):'';
      return '<div class="pi-ep'+(e.refus?' bad':'')+'"><b>'+epNom(e)+'</b><span>'+ic+' '+esc(txt)+(ft?'<small>'+esc(ft)+'</small>':'')+'</span>'+(a&&a.status==='done'?'<button class="btn sm" data-piopen="'+a.id+'">Détails</button>':'<span></span>')+'</div>'}).join('')+'</div>';
    if(s.n_ok&&s.groupes.length){var row=function(g){var on=lotSel[g.id]!==undefined?lotSel[g.id]:g.coche,bl=g.bloques>=g.n;
        return '<label class="pi-r'+(bl?' off':'')+'"><input type="checkbox" data-pilotg="'+esc(g.id)+'"'+(on&&!bl?' checked':'')+(bl?' disabled':'')+'><span class="c"><span><b>'+(g.type==='audio'?'🔊 ':'💬 ')+esc(g.variante)+(g.force?' · forcés':'')+'</b> · '+esc(g.format)+'</span><span class="pi-tags"><span class="tag mute">'+g.n+' / '+s.n_ok+' épisodes</span>'+(g.mieux?'<span class="tag ok">Meilleure ('+g.mieux+')</span>':'')+(g.bloques?'<span class="tag bad">non recalable sur '+g.bloques+'</span>':'')+'</span>'+(g.avis?'<small>'+esc(g.avis)+'</small>':'')+'</span></label>'};
      h+='<div class="pi-pk"><div class="pi-g"><h3>Saison gardée</h3>'+s.groupes.filter(function(g){return g.cote==='base'}).map(row).join('')+'</div><div class="pi-g"><h3>Autre version</h3>'+s.groupes.filter(function(g){return g.cote!=='base'}).map(row).join('')+'</div></div>';
      h+='<p class="pi-note" style="margin:0">Les cases valent pour chaque épisode prêt. Un épisode qui n\'a pas une piste cochée est fabriqué sans elle ; un épisode refusé n\'est pas touché.</p><div class="pi-act"><button class="btn" data-pilotmake="test">Copies de test ('+plur(s.n_ok,'épisode')+')</button><button class="btn primary" data-pilotmake="replace">Remplacer les '+plur(s.n_ok,'épisode')+'…</button></div>'}
    return h+'</div>'}
  function lotCharger(){if(!lot||onglet!=='lot')return;api('/api/atelier/lot/'+lot).then(function(s){var box=$('#pi-lpan',ROOT);if(!box)return;if(s.error){lot=null;box.innerHTML='';return}var k=JSON.stringify(s);if(k===lotVu)return;lotVu=k;box.innerHTML=lotPanHtml(s)})}
  function lotRecents(){api('/api/atelier/lots?kind=atelier').then(function(l){lots=l||[];var box=$('#pi-lrec',ROOT);if(!box)return;if(!lots.length){box.innerHTML='';return}
    box.innerHTML='<div class="card pi-card"><h2 style="font-size:15px">Saisons récentes</h2><div class="pi-rows">'+lots.map(function(x){return '<div class="pi-row card"><div class="l"><b>📺 '+esc(x.serie)+' · '+plur(x.n,'épisode')+'</b><span>'+esc(x.base)+' ← '+esc(x.autre)+' · '+fmtDate(x.created)+'</span></div><button class="btn sm" data-pilotopen="'+x.id+'"'+(x.id===lot?' aria-pressed="true"':'')+'>Ouvrir</button></div>'}).join('')+'</div></div>'})}

  /* ---------- historique ---------- */
  function histHtml(){var l=pj().filter(function(j){return j.status!=='queued'&&j.status!=='running'}).sort(function(a,b){return b.id-a.id});
    var q=pj().filter(function(j){return j.status==='queued'||j.status==='running'});
    return (q.length?'<div class="card pi-card"><h2 style="font-size:15px">En cours et en attente</h2><div class="pi-rows">'+q.map(lignJob).join('')+'</div></div>':'')+
      (l.length?'<div class="card pi-card"><h2 style="font-size:15px">Travaux terminés</h2><div class="pi-rows">'+l.slice(0,60).map(lignJob).join('')+'</div></div>':'<div class="card pi-vide"><b>Aucun travail de pistes pour l\'instant.</b></div>')}

  /* ---------- rendu ---------- */
  function renderBar(){var b=$('.pi-bar',ROOT);if(b)b.innerHTML=barHtml();mesure()}
  function renderRes(){var r=$('#pi-res',ROOT);if(r)r.innerHTML=resHtml();var c=$('#pi-recents',ROOT);if(c)c.innerHTML=recentsHtml()}
  function renderMain(){var m=$('.pi-main',ROOT);if(!m)return;
    if(onglet==='lot'){m.innerHTML=lotHtml();apercu();lotVu='';lotCharger();lotRecents()}
    else if(onglet==='hist')m.innerHTML=histHtml();
    else{m.innerHTML=unHtml();renderRes()}}
  function render(){ROOT.innerHTML='<div class="pi-bar"></div><div class="pi-main"></div>';renderBar();renderMain()}
  function mesure(){var t=0;['.top','.rail'].forEach(function(s){var e=document.querySelector(s);if(e){var r=e.getBoundingClientRect(),cs=getComputedStyle(e);if(cs.position==='sticky'||cs.position==='fixed'){if(r.top<=1&&r.width>window.innerWidth*0.6)t=Math.max(t,r.bottom)}}});ROOT&&ROOT.style.setProperty('--pi-top',Math.round(t)+'px')}
  var sig='';
  function refresh(){return api('/api/dv/state?n=400').then(function(s){if(!s||s.error)return;S=s;
    var k=JSON.stringify([s.current,s.attente,s.paused,pj().map(function(j){return [j.id,j.status,j.finished]})]);if(k===sig){return}sig=k;
    renderBar();if(onglet==='un')renderRes();else if(onglet==='hist')renderMain()}).then(function(){if(onglet==='lot')lotCharger()}).catch(function(){})}

  /* ---------- actions ---------- */
  function onInput(e){var t=e.target;if(t.dataset.piq){var k=t.dataset.piq;clearTimeout(onInput['t'+k]);onInput['t'+k]=setTimeout(function(){chercher(k,t.value)},300)}}
  function onChange(e){var t=e.target;if(t.dataset.pickK)chk[t.dataset.pickK]=t.checked;if(t.dataset.pilotg)lotSel[t.dataset.pilotg]=t.checked}
  function choisis(id){var d=rep[id],b=[],a=[],au=0;if(!d||!d.result||!d.result.pistes)return null;var c=d.result.pistes;
    c.base.forEach(function(x){var k=id+':b:'+x.id,on=chk[k]!==undefined?chk[k]:x.coche;if(on&&!x.bloque){b.push(x.id);if(x.type==='audio')au++}});
    c.autre.forEach(function(x){var k=id+':a:'+x.id,on=chk[k]!==undefined?chk[k]:x.coche;if(on&&!x.bloque){a.push(x.id);if(x.type==='audio')au++}});
    return {base:b,autre:{ids:a},audio:au,de_autre:a.length}}
  function onClick(e){var t=e.target,b;
    if((b=t.closest('[data-pitab]'))){onglet=b.dataset.pitab;try{localStorage.setItem('mf-pi-tab',onglet)}catch(x){}renderBar();renderMain();return}
    if((b=t.closest('[data-pipick]'))){var k=b.dataset.pipick;choisir(k,b.dataset.path,b.dataset.hint);return}
    if((b=t.closest('[data-piun]'))){P[b.dataset.piun]=null;try{localStorage.removeItem('mf-pi-'+b.dataset.piun)}catch(x){}renderMain();var i=$('[data-piq="'+b.dataset.piun+'"]',ROOT);if(i)i.focus();return}
    if((b=t.closest('[data-pibr]'))){parcourir(b.dataset.pibr,'');return}
    if((b=t.closest('[data-pinav]'))){parcourir(b.dataset.pinav,b.dataset.dir);return}
    if((b=t.closest('[data-pibrx]'))){var bz=$('[data-pibx="'+b.dataset.pibrx+'"]',ROOT);if(bz)bz.innerHTML='';return}
    if((b=t.closest('[data-pipgo]'))){var kp=b.dataset.pipgo,v=$('[data-pip="'+kp+'"]',ROOT).value.trim();if(v)choisir(kp,v,'');return}
    if((b=t.closest('[data-pidir]'))){D[b.dataset.pidir==='db'?'b':'a']={p:b.dataset.dir,nb:+b.dataset.nb||0};renderMain();return}
    if((b=t.closest('[data-pigo]'))){b.disabled=true;b.innerHTML=SPIN+'Lancement…';post('/api/atelier/analyse',{base:P.base.p,src:P.autre.p}).then(function(r){if(r.error){b.disabled=false;b.textContent='Comparer les pistes';return toast(r.error)}toast('Comparaison lancée : elle passe en tête de file');sig='';refresh()});return}
    if((b=t.closest('[data-pimake]'))){var id=+b.dataset.id,m=b.dataset.pimake,c=choisis(id);if(!c)return toast('Résultat introuvable : relancez la comparaison');if(!c.audio)return toast('Cochez au moins une piste audio');
      var go=function(){post('/api/atelier/fabriquer',{job:id,mode:m,confirm:m==='replace',pistes:{base:c.base,autre:c.autre}}).then(function(r){if(r.error)return toast(r.error);toast(m==='test'?'Copie de test lancée : suivez-la en haut':'Fabrication lancée : suivez-la en haut');sig='';refresh()})};
      if(m==='replace')modal('Remplacer le fichier gardé ?','Il va être refait avec les '+(c.base.length+c.autre.ids.length)+' pistes cochées (dont '+c.de_autre+' de l\'autre version, recalées). Son image n\'est pas réencodée et elle est vérifiée identique avant le remplacement ; l\'original part dans la Corbeille (restaurable).',go,'Fabriquer et remplacer');else go();return}
    if((b=t.closest('[data-piopen]'))){var jid=+b.dataset.piopen,j=(S.jobs||[]).filter(function(x){return x.id===jid})[0];
      var ouvre=function(jj){P.base={p:jj.base,hint:''};P.autre={p:jj.src,hint:''};onglet='un';renderBar();renderMain();window.scrollTo({top:0,behavior:'smooth'})};
      if(j)ouvre(j);else api('/api/dv/job/'+jid).then(function(d){if(d&&!d.error){rep[d.id]=d;ouvre(d)}});return}
    if((b=t.closest('[data-pilotgo]'))){b.disabled=true;b.innerHTML=SPIN+'Lancement…';post('/api/atelier/lot',{base_dir:D.b.p,autre_dir:D.a.p,kind:'atelier'}).then(function(r){if(r.error){b.disabled=false;b.textContent='Comparer la saison';return toast(r.error)}lot=r.id;lotSel={};lotVu='';try{localStorage.setItem('mf-pi-lot',lot)}catch(x){}toast(plur(r.ajoutes||r.n,'épisode')+' en file');lotCharger();lotRecents()});return}
    if((b=t.closest('[data-pilotopen]'))){lot=+b.dataset.pilotopen;lotSel={};lotVu='';try{localStorage.setItem('mf-pi-lot',lot)}catch(x){}lotCharger();lotRecents();var pn=$('#pi-lpan',ROOT);if(pn)pn.scrollIntoView({behavior:'smooth',block:'start'});return}
    if((b=t.closest('[data-pilotmake]'))){var ml=b.dataset.pilotmake,g=$$('[data-pilotg]',ROOT).filter(function(i){return i.checked}).map(function(i){return i.dataset.pilotg});
      if(!g.length)return toast('Cochez au moins une piste');
      var go2=function(){post('/api/atelier/lot/'+lot+'/fabriquer',{mode:ml,confirm:ml==='replace',groupes:g}).then(function(r){if(r.error)return toast(r.error);toast(ml==='test'?'Copies de test lancées':'Fabrication lancée');lotVu='';lotCharger();sig='';refresh()})};
      if(ml==='replace')modal('Remplacer les épisodes ?','Chaque épisode prêt est refait avec les pistes cochées. L\'image n\'est pas réencodée et elle est vérifiée identique avant chaque remplacement ; les originaux partent dans la Corbeille (restaurable).',go2,'Fabriquer et remplacer');else go2();return}}

  /* ---------- entrée publique ---------- */
  function monter(){if(ROOT)return;ROOT=document.getElementById('v-pi');if(!ROOT)return;
    var st=document.createElement('style');st.textContent=CSS;document.head.appendChild(st);
    try{['base','autre'].forEach(function(k){var v=localStorage.getItem('mf-pi-'+k);if(v)P[k]=JSON.parse(v)})}catch(e){}
    ROOT.addEventListener('click',onClick);ROOT.addEventListener('input',onInput);ROOT.addEventListener('change',onChange);
    window.addEventListener('resize',mesure);render()}
  window.MFPI={
    open:function(){monter();if(!ROOT)return;open_=true;sig='';refresh();clearInterval(timer);timer=setInterval(function(){if(open_&&!document.hidden)refresh()},3000)},
    close:function(){open_=false;clearInterval(timer)},
    voir:function(base,autre){monter();P.base={p:base,hint:''};P.autre={p:autre,hint:''};onglet='un';if(ROOT){renderBar();renderMain()}}
  };
  var sec=document.getElementById('v-pi');if(sec&&!sec.hidden)window.MFPI.open();   /* page ouverte directement (#pi) : chargée après le choix de la vue */
})();
