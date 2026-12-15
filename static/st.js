/* MouFlencoder — page « Sous-titres » (07/12) : coréen, français et anglais au même endroit.
   En haut, toujours visible : ce qui tourne en ce moment et les compteurs. Au centre : UN film à valider à la fois,
   le suivant arrive tout seul après chaque décision. Les boutons restent à portée de pouce (barre collée en bas). */
(function(){
  'use strict';
  var $=function(s,r){return (r||document).querySelector(s)}, $$=function(s,r){return Array.prototype.slice.call((r||document).querySelectorAll(s))};
  function api(p,o){o=o||{};o.credentials='same-origin';if(!o.raw)o.headers={'Content-Type':'application/json'};
    return fetch(p,o).then(function(r){if(r.redirected||r.status===401){location.href='/login';throw new Error('connexion')}return r.json().catch(function(){return {error:'réponse illisible'}})})}
  function post(p,b){return api(p,{method:'POST',body:JSON.stringify(b||{})})}
  var esc=function(s){return String(s==null?'':s).replace(/&/g,'&amp;').replace(/</g,'&lt;').replace(/>/g,'&gt;').replace(/"/g,'&quot;')};
  var toast=function(t){window.MF_toast?MF_toast(t):alert(t)};
  var modal=function(t,p,yes,lbl){window.MF_modal?MF_modal(t,p,yes,lbl):(confirm(t+'\n\n'+p)&&yes())};
  var maj=function(s){s=String(s||'');return s.charAt(0).toUpperCase()+s.slice(1)};
  var dossier=function(p){p=String(p||'');var i=p.lastIndexOf('/');return i>0?p.slice(0,i):p};
  var base=function(p){p=String(p||'');return p.slice(p.lastIndexOf('/')+1)};
  var titre=function(p){return base(dossier(p))||base(p)};
  var fmtDate=function(ts){if(!ts)return '';var d=new Date(ts*1000);return d.toLocaleDateString('fr-FR',{day:'numeric',month:'short'})+' '+d.toLocaleTimeString('fr-FR',{hour:'2-digit',minute:'2-digit'})};
  var tc=function(s){s=Math.max(0,s||0);var h=Math.floor(s/3600),m=Math.floor(s%3600/60),r=Math.floor(s%60);return (h?h+':'+String(m).padStart(2,'0'):m)+':'+String(r).padStart(2,'0')};
  var plur=function(n,un,des){return n+' '+(n>1?(des||un+'s'):un)};
  var SPIN='<span class="st-spin" aria-hidden="true"></span>';

  var ROOT=null, open_=false, timer=null, KO={items:[]}, PG={films:[]}, S={}, vu='', vuBar='', onglet='valider', focus=null, dls={}, pms={}, cand={}, ouvDet={}, ajout=false, choix={}, rech={};
  var AF=null, afq='', afn=40, afOrdre={}, afT=0, afLot=null;   /* 08/12 : onglet « À faire », films sans coréen */

  var CSS='\
#v-ko{gap:0;min-height:100vh}\
#v-ko .st-bar{position:sticky;top:var(--st-top,0px);z-index:12;margin:0 -28px;padding:10px 28px 10px;background:color-mix(in srgb,var(--bg) 92%,transparent);backdrop-filter:blur(10px);border-bottom:1px solid var(--line-soft);display:grid;gap:8px}\
#v-ko .st-live{display:grid;gap:4px;font-size:13px;min-width:0}\
#v-ko .st-live div{display:flex;gap:8px;align-items:baseline;min-width:0}\
#v-ko .st-live b{font-weight:600;flex:none}\
#v-ko .st-live span.t{overflow:hidden;text-overflow:ellipsis;white-space:nowrap;min-width:0;color:var(--fg2)}\
#v-ko .st-live .warn b{color:var(--warn)}\
#v-ko .st-tabs{display:flex;gap:6px;overflow-x:auto;scrollbar-width:none;padding-bottom:2px}\
#v-ko .st-tabs::-webkit-scrollbar{display:none}\
#v-ko .st-tabs .btn{flex:none;white-space:nowrap}\
#v-ko .st-tabs .btn i{font-style:normal;font-weight:700;margin-left:2px}\
#v-ko .st-tabs .btn.hot{border-color:var(--accent)}\
#v-ko .st-main{display:grid;gap:14px;margin-top:16px;min-width:0}\
#v-ko .st-nav{display:flex;gap:8px;align-items:center;justify-content:space-between;flex-wrap:wrap}\
#v-ko .st-nav .pos{font-size:13px;color:var(--fg2)}\
#v-ko .st-card{display:grid;gap:12px;min-width:0;padding:18px}\
#v-ko .st-card h2{margin:0;font-size:18px;overflow-wrap:anywhere}\
#v-ko .st-card .fic{font-size:12.5px;color:var(--fg3);overflow-wrap:anywhere;margin-top:2px}\
#v-ko .st-sec{display:grid;gap:10px;min-width:0;border-top:1px solid var(--line-soft);padding-top:12px}\
#v-ko .st-sec h3{margin:0;font-size:15px;display:flex;gap:8px;align-items:center;flex-wrap:wrap}\
#v-ko .st-steps{display:flex;gap:6px;flex-wrap:wrap;font-size:12.5px}\
#v-ko .st-steps span{padding:3px 9px;border-radius:999px;background:var(--raised);color:var(--fg3)}\
#v-ko .st-steps span.on{background:var(--accent-soft);color:var(--accent);font-weight:600}\
#v-ko .st-steps span.ok{color:var(--gain)}\
#v-ko .st-avis{padding:10px 12px;border-radius:10px;background:var(--raised);font-size:14px;overflow-wrap:anywhere}\
#v-ko .st-avis.ok{background:var(--gain-soft)}#v-ko .st-avis.bad{background:var(--bad-soft)}#v-ko .st-avis.warn{background:var(--warn-soft)}\
#v-ko .st-ex{display:grid;grid-template-columns:repeat(auto-fill,minmax(250px,1fr));gap:10px}\
#v-ko .st-ex figure{margin:0;display:grid;gap:6px;min-width:0;padding:8px;border:1px solid var(--line-soft);border-radius:10px}\
#v-ko .st-ex img{width:100%;border-radius:7px;background:var(--raised);aspect-ratio:16/9;object-fit:cover;display:block}\
#v-ko .st-ex dl{margin:0;display:grid;grid-template-columns:auto minmax(0,1fr);gap:2px 8px;font-size:13px}\
#v-ko .st-ex dt{color:var(--fg3)}#v-ko .st-ex dd{margin:0;overflow-wrap:anywhere}\
#v-ko .st-ex .kor{font-family:"Noto Sans KR","Noto Sans CJK KR","Apple SD Gothic Neo","Malgun Gothic",NanumGothic,sans-serif}\
#v-ko .st-ex .tc{font:600 12px var(--f-mono);color:var(--fg2)}\
#v-ko .st-act{position:sticky;bottom:var(--st-bot,0px);z-index:5;display:grid;gap:8px;margin:0 -18px -18px;padding:12px 18px calc(12px + env(safe-area-inset-bottom,0px));background:color-mix(in srgb,var(--panel) 94%,transparent);backdrop-filter:blur(8px);border-top:1px solid var(--line-soft);border-radius:0 0 14px 14px}\
#v-ko .st-sec .st-act{margin:0 -18px;border-radius:0}\
#v-ko .st-sec:last-child .st-act{margin-bottom:-18px;border-radius:0 0 14px 14px}\
#v-ko .st-act .row{display:flex;gap:8px;flex-wrap:wrap;align-items:center}\
#v-ko .st-act .btn{justify-content:center}\
#v-ko .st-act .btn.primary{flex:1 1 220px}\
#v-ko .st-dl{display:flex;gap:8px;align-items:center;flex-wrap:wrap;font-size:13px}\
#v-ko .st-dl input{width:96px;flex:0 0 96px}#v-ko .st-dl .btn{flex:0 0 auto}#v-ko .st-dl .ctl{display:flex;gap:6px;align-items:center;flex-wrap:nowrap}#v-ko .st-hint{font-size:12.5px;color:var(--fg3)}#v-ko .st-glisse{display:none;font-size:12.5px;color:var(--fg3)}\
#v-ko .st-dl .btn{padding:4px 9px}\
#v-ko .st-next{display:flex;gap:6px;flex-wrap:wrap}\
#v-ko .st-next .btn{max-width:100%;white-space:nowrap;overflow:hidden;text-overflow:ellipsis}\
#v-ko .st-rows{display:grid;gap:6px}\
#v-ko .st-af-tete{display:grid;gap:10px;padding:14px 16px}\
#v-ko .st-af-tete .big{font-size:16px;font-weight:600}\
#v-ko .st-af-jauge{height:8px;border-radius:99px;background:var(--raised);overflow:hidden}\
#v-ko .st-af-jauge i{display:block;height:100%;background:var(--accent);border-radius:99px}\
#v-ko .st-af-lot{display:flex;flex-wrap:wrap;gap:8px;align-items:center;font-size:13.5px;color:var(--fg2)}\
#v-ko .st-af-lot select{font:inherit;padding:4px 8px;border-radius:8px;border:1px solid var(--line-soft);background:var(--panel);color:var(--fg)}\
#v-ko .st-af{display:grid;grid-template-columns:minmax(0,1fr) auto;gap:6px 10px;align-items:center;padding:10px 14px;font-size:13.5px}\
#v-ko .st-af .t{font-weight:600;overflow-wrap:anywhere}\
#v-ko .st-af .e{grid-column:1/-1;color:var(--fg2);display:flex;gap:6px;align-items:baseline;min-width:0;overflow-wrap:anywhere}\
#v-ko .st-af .b{display:flex;gap:6px;flex-wrap:wrap;justify-content:flex-end}\
#v-ko .st-af .q{font-size:11.5px;font-weight:600;color:var(--fg3);margin-left:6px}\
@media (max-width:520px){#v-ko .st-af{grid-template-columns:1fr}#v-ko .st-af .b{justify-content:flex-start}}\
#v-ko .st-row{display:grid;gap:6px;padding:10px 14px;font-size:13.5px}\
#v-ko .st-row .t{font-weight:600;overflow-wrap:anywhere}\
#v-ko .st-ln{display:flex;gap:10px;align-items:center;justify-content:space-between;flex-wrap:wrap}\
#v-ko .st-ln+.st-ln{border-top:1px solid var(--line-soft);padding-top:6px}\
#v-ko .st-ln .l{min-width:0;flex:1 1 240px;display:grid;gap:1px}\
#v-ko .st-ln .l span{color:var(--fg2);font-size:12.5px;overflow-wrap:anywhere;display:flex;gap:6px;align-items:baseline}\
#v-ko .st-ln .l span.sub{color:var(--fg3)}\
#v-ko .st-ln .r{display:flex;gap:6px;flex-wrap:wrap}\
#v-ko .st-vide{padding:28px 18px;text-align:center;display:grid;gap:8px;justify-items:center}\
#v-ko .st-vide b{font-size:16px}\
#v-ko details.st-det>summary{cursor:pointer;font-size:13px;color:var(--fg2)}\
#v-ko .st-lines{display:grid;gap:3px;font-size:13px;color:var(--fg2);margin-top:6px}\
#v-ko .st-lines div{overflow-wrap:anywhere}\
#v-ko .st-cands{display:grid;gap:6px;font-size:13px}\
#v-ko .st-cand{display:grid;gap:4px;text-align:left;padding:9px 12px;border:1px solid var(--line-soft);border-radius:10px;background:var(--panel);color:var(--fg);font:inherit;font-size:13.5px;cursor:pointer;min-width:0}\
#v-ko .st-cand b{font-weight:600;overflow-wrap:anywhere}#v-ko .st-cand small{color:var(--fg2);font-size:12.5px;overflow-wrap:anywhere}\
#v-ko .st-cand.on{border-color:var(--accent);background:var(--accent-soft)}\
#v-ko .st-candet{display:grid;gap:12px;padding:4px 0 12px;min-width:0}\
#v-ko .st-spin{display:inline-block;width:11px;height:11px;border:2px solid currentColor;border-right-color:transparent;border-radius:50%;animation:stspin .8s linear infinite;flex:none;align-self:center}\
@keyframes stspin{to{transform:rotate(360deg)}}\
@media (prefers-reduced-motion:reduce){#v-ko .st-spin{animation:none;opacity:.6}}\
#v-ko .st-drop{border:2px dashed var(--line);border-radius:12px;padding:18px;text-align:center;display:grid;gap:8px;justify-items:center}\
#v-ko .st-drop.on{border-color:var(--accent);background:var(--accent-soft)}\
#v-ko .st-pan{display:grid;gap:14px}\
#v-ko .st-pan .kolien{display:grid;gap:3px;padding:8px 12px;border:1px solid var(--line-soft);border-radius:10px;font-size:13px}\
#v-ko .st-pan .kolien a{font-weight:600;overflow-wrap:anywhere}\
.kocles{display:grid;gap:10px;grid-template-columns:repeat(2,minmax(0,1fr))}.kocles label{display:grid;gap:4px;font-size:13px;min-width:0}.kocles input{width:100%;min-width:0}\
@media (max-width:1000px){#v-ko .st-bar{margin:0 -16px;padding:8px 16px}}\
@media (max-width:700px){#v-ko .st-card{padding:14px}#v-ko .st-act{margin:0 -14px -14px;padding:10px 14px calc(10px + env(safe-area-inset-bottom,0px))}#v-ko .st-sec .st-act{margin:0 -14px}#v-ko .st-sec:last-child .st-act{margin-bottom:-14px}#v-ko .st-ex{display:flex;overflow-x:auto;scroll-snap-type:x mandatory;gap:10px;margin:0 -14px;padding:0 14px 4px;scrollbar-width:thin}#v-ko .st-ex figure{flex:0 0 84%;scroll-snap-align:center}#v-ko .st-glisse{display:block}#v-ko .st-act .row .btn{flex:1 1 auto}#v-ko .st-live{display:flex;gap:6px;overflow-x:auto;scrollbar-width:none}#v-ko .st-live::-webkit-scrollbar{display:none}#v-ko .st-live div{flex:none;padding:4px 10px;border-radius:999px;background:var(--raised);max-width:78vw}#v-ko .st-live .warn{background:var(--warn-soft)}#v-ko .st-live span.t{max-width:52vw}.kocles{grid-template-columns:minmax(0,1fr)}#v-ko .st-card h2{font-size:16px}}\
';

  // ------------------------------------------------------------------ modèle : un film = une fiche, toutes langues confondues
  function modele(){
    var films={}, sans=[], it=KO.items||[];
    function f(p){var k=dossier(p);return films[k]||(films[k]={cle:k,titre:titre(p),path:p,ko:[],pg:null,auto:null})}
    it.forEach(function(x){if(x.film)f(x.film).ko.push(x);else sans.push(x)});
    (PG.films||[]).forEach(function(p){f(p.path).pg=p});
    (KO.auto||[]).forEach(function(a){f(a.path).auto=a});
    var faits={};it.forEach(function(x){if(x.statut==='fait'&&x.film){var d=dossier(x.film);faits[d]=Math.max(faits[d]||0,x.id)}});
    var taches=[], cours=[], pbs=[], finis=[], rien=[];
    Object.keys(films).forEach(function(k){var F=films[k];
      var vivants=F.ko.filter(function(x){return !(faits[k]>x.id&&x.statut!=='fait')});
      var envoye=vivants.some(function(x){return x.statut==='integration'});   /* 08/12 : un sous-titre déjà envoyé à l'encodeur : les autres candidats attendent son résultat, le film quitte « À valider » */
      F.aValider=envoye?[]:vivants.filter(function(x){return (x.statut==='pret'&&(x.analyse||{}).avis!=='inutile')||(x.statut==='refuse'&&(x.analyse||{}).doute)})
        .sort(function(a,b){return (b.statut==='pret')-(a.statut==='pret')||b.pose-a.pose||a.id-b.id});
      F.pgValider=F.pg&&F.pg.etat==='pret';
      F.decision=F.auto&&F.auto.etat==='attente'&&!faits[k];
      if(F.aValider.length||F.pgValider||F.decision)taches.push(F);
      vivants.forEach(function(x){
        if(x.statut==='a_analyser'||x.statut==='analyse'||x.statut==='integration')cours.push({t:'ko',x:x,F:F});
        else if(x.statut==='erreur')pbs.push({t:'ko',x:x,F:F});
        else if(x.statut==='fait'||(x.statut==='pret'&&(x.analyse||{}).avis==='inutile'))finis.push({t:'ko',x:x,F:F,ts:x.fini||x.ts});
        else if(x.statut==='refuse'&&!(x.analyse||{}).doute)rien.push({t:'ko',x:x,F:F,ts:x.fini||x.ts});
        else if(x.statut==='reserve'&&!faits[k]&&!F.aValider.length)cours.push({t:'ko',x:x,F:F});});
      if(F.auto&&F.auto.etat==='cherche')cours.push({t:'auto',a:F.auto,F:F});
      if(F.pg){if(F.pg.etat==='cherche'||F.pg.etat==='valide')cours.push({t:'pg',p:F.pg,F:F});else if(F.pg.etat==='erreur')pbs.push({t:'pg',p:F.pg,F:F});
        else if(F.pg.etat==='a_chercher')cours.push({t:'pg',p:F.pg,F:F});   /* 08/12 : relance faite dans la page, en attente */
        else if(F.pg.etat==='fait')finis.push({t:'pg',p:F.pg,F:F,ts:F.pg.maj});else if(F.pg.etat==='rien')rien.push({t:'pg',p:F.pg,F:F,ts:F.pg.maj});}});
    sans.forEach(function(x){if(x.statut==='choisir')taches.push({cle:'id'+x.id,titre:x.nom,ko:[x],aValider:[x],choisir:true});else if(x.statut==='erreur')pbs.push({t:'ko',x:x,F:{titre:x.nom}})});
    // ordre de validation : ce que l'utilisateur a déjà commencé (posé), puis les décisions, puis le reste, du plus ancien au plus récent
    var rang=function(F){return F.choisir?3:F.aValider.some(function(x){return x.pose})?0:F.decision?1:2};
    taches.sort(function(a,b){return rang(a)-rang(b)||((a.aValider[0]||{}).id||0)-((b.aValider[0]||{}).id||0)});
    var parTs=function(a,b){return (b.ts||0)-(a.ts||0)};finis.sort(parTs);rien.sort(parTs);
    return {taches:taches,cours:cours,pbs:pbs,finis:finis,rien:rien}}

  // ------------------------------------------------------------------ bandeau du haut : travail en cours + compteurs
  function lignesLive(M){var l=[], s=S||{};
    if(s.job){var nm=base(s.job.path||'');l.push(['run',s.job.kind==='remux'?'Remux':'Encodage',nm.replace(/\.(mkv|mp4|m4v|ts|avi)$/i,'')+(s.step?' · '+s.step:'')+(s.pct?' · '+Math.round(s.pct)+' %':'')])}
    else if(s.blocked)l.push(['warn','Encodeur en pause',s.blocked]);
    else l.push(['','Encodeur','au repos'+(s.queue_len?' · '+plur(s.queue_len,'fichier')+' en file':'')]);
    var an=(KO.items||[]).filter(function(x){return x.statut==='analyse'})[0], att=(KO.items||[]).filter(function(x){return x.statut==='a_analyser'}).length;
    if(an)l.push(['run','Analyse',titre(an.film)+' · '+an.nom+(att?' · '+att+' autre'+(att>1?'s':'')+' ensuite':'')]);
    else if(att)l.push(['wait','Analyse',plur(att,'fichier')+' en attente']);
    (KO.recherches||[]).filter(function(r){return r.etat==='en_cours'}).forEach(function(r){var j=r.journal||{}, site=Object.keys(j).filter(function(k){return j[k]&&(j[k].etat==='cherche'||j[k].etape)})[0];
      l.push(['run','Recherche coréen',r.film+(site?' · '+site+(j[site].etape==='analyse'?' (analyse des fichiers reçus)':''):'')])});
    var c=(KO.auto||[]).filter(function(a){return a.etat==='cherche'})[0];
    if(c&&!(KO.recherches||[]).some(function(r){return r.etat==='en_cours'&&r.path===c.path}))l.push(['run','Vérification coréen',c.film]);
    if(PG.etape)l.push(['run','Recherche FR/EN',(PG.film?PG.film+' · ':'')+PG.etape]);
    return l}
  function barre(M){var l=lignesLive(M), h='<div class="st-live" aria-live="polite">';
    l.forEach(function(x){h+='<div class="'+x[0]+'">'+(x[0]==='run'?SPIN:'')+'<b>'+esc(x[1])+'</b><span class="t" title="'+esc(x[2])+'">'+esc(x[2])+'</span></div>'});
    h+='</div><div class="st-tabs" role="tablist">';
    [['valider','À valider',M.taches.length],['afaire','À faire',AF&&AF.items?AF.items.length:'…'],['cours','En cours',M.cours.length],['pbs','Problèmes',M.pbs.length],['finis','Terminés',M.finis.length],['rien','Sans résultat',M.rien.length]].forEach(function(t){
      if(t[0]==='pbs'&&!t[2]&&onglet!=='pbs')return;
      h+='<button class="btn sm'+(onglet===t[0]?' primary':'')+(t[0]==='valider'&&t[2]&&onglet!==t[0]?' hot':'')+'" role="tab" aria-selected="'+(onglet===t[0])+'" data-sttab="'+t[0]+'">'+t[1]+' <i>'+t[2]+'</i></button>'});
    h+='<button class="btn sm'+(ajout?' primary':'')+'" data-stajout="1">+ Ajouter</button></div>';
    return h}

  // ------------------------------------------------------------------ fiche du film à valider
  function douteKo(a){   /* 08/12 : synchro douteuse dite simplement (« pire tranche 51 % » n'était pas clair) ; les chiffres bruts restent dans les détails */
    var m=a.synchro||{};if(m.verdict!=='DOUTEUX'||m.pile==null||!/^synchro douteuse/.test(a.phrase||''))return '';
    var pc=function(x){return Math.round(x*100)+' %'}, s=function(x){return (x>=0?'+':'−')+Math.abs(x).toFixed(2).replace('.',',')+' s'};
    var bon=[], mal=[];
    if(m.vitesse==='identique')bon.push('même vitesse que le film');else{var fps=String(m.vitesse||'').match(/([\d.,]+)\s*->\s*([\d.,]+)/);bon.push(fps?'vitesse corrigée (sous-titre fait pour '+fps[1]+' images par seconde, le film en a '+fps[2]+')':'vitesse corrigée')}
    if((m.ecart||0)<=0.3)bon.push('le décalage ('+s(m.d||0)+', corrigé automatiquement) reste le même du début à la fin');
    else mal.push('le décalage change en cours de film (jusqu\'à '+String((+m.ecart).toFixed(1)).replace('.',',')+' s) : scène en plus ou en moins, ou autre version du film');
    if((m.pire_tranche||0)>=0.5)bon.push('aucun passage du film ne décroche');
    else mal.push('un passage du film décroche (à peine '+pc(m.pire_tranche||0)+' des répliques y tombent juste)');
    if(m.pile<0.7)mal.push('seulement '+pc(m.pile)+' des répliques coréennes tombent juste avec celles du film (il en faut 70 % pour être sûr)'+(mal.length?'':'. Souvent, c\'est juste que le traducteur a coupé les phrases autrement'));
    return (bon.length?'<span>Bon : '+bon.join(', ')+'.</span><br>':'')+(mal.length?'<span>À vérifier :</span><br>'+mal.map(function(x){return '<span>• '+maj(x)+'.</span><br>'}).join(''):'')+
      '<span>Regardez les exemples : si le coréen dit la même chose que la réplique sous chaque image, vous pouvez l\'intégrer.</span>'}
  function avisKo(x){var a=x.analyse||{};
    if(x.statut==='refuse'&&a.verdict==='SANS_REFERENCE')return '<div class="st-avis warn"><b>À vous de juger.</b> Le film n\'a aucun sous-titre de référence : l\'appli ne peut pas vérifier la synchro. '+
      'Posez-le à côté du film, regardez dans Emby si les phrases tombent au bon moment, réglez le décalage si besoin, puis intégrez.</div>';   /* 08/12 : Bagarre */
    if(x.statut==='refuse'&&douteKo(a))return '<div class="st-avis warn"><b>À vous de juger.</b> '+douteKo(a)+'</div>';
    if(x.statut==='refuse'){var ph=maj(a.phrase||x.detail||'doute').replace(/[.\s]+$/,'');return '<div class="st-avis warn"><b>À vous de juger.</b> '+esc(ph)+'.'+(/exemple/i.test(ph)?'':' Regardez les exemples : si les répliques correspondent, vous pouvez l\'intégrer quand même.')+'</div>'}
    if(x.detail&&/disparu/.test(x.detail))return '<div class="st-avis warn">'+esc(maj(x.detail))+'.</div>';
    if(a.avis==='remplacer')return '<div class="st-avis ok"><b>Meilleur que la piste coréenne en place.</b> '+esc(maj(a.phrase||''))+'.</div>';
    return '<div class="st-avis ok"><b>Il correspond au film'+(a.verdict==='RECALE'?' une fois recalé':'')+'.</b> '+esc(maj(a.phrase||''))+'.</div>'}
  function detailsKo(x){var a=x.analyse||{}, h='<details class="st-det"'+(ouvDet[x.id]?' open':'')+' data-stdet="'+x.id+'"><summary>Détails de l\'analyse</summary><div class="st-lines">';
    h+='<div>Fichier : '+esc(x.nom)+(x.source?' · trouvé sur '+esc(x.source.split(':')[0]):x.origine==='nas'?' · trouvé à côté du film':' · déposé')+'</div>';
    if(a.reference)h+='<div>Référence de synchro : piste « '+esc(a.reference)+' » du film</div>';
    if(a.repliques)h+='<div>'+a.repliques+' répliques'+(a.couverture!=null?' · couvre '+Math.round(a.couverture*100)+' % du film':'')+'</div>';
    if(a.synchro&&a.synchro.phrase)h+='<div>'+esc(maj(a.synchro.phrase))+'</div>';
    if(a.contenu&&a.contenu.phrase)h+='<div>'+esc(maj(a.contenu.phrase))+'</div>';
    (a.anciennes||[]).forEach(function(o){h+='<div>Déjà dans le film : « '+esc(o.nom||'Coréen')+' » ('+o.repliques+' répliques) — '+esc(o.phrase||'')+'</div>'});
    return h+'</div></details>'}
  function exemplesKo(x){var a=x.analyse||{};if(!(a.exemples||[]).length)return a.verdict==='SANS_REFERENCE'?'':'<div class="sub">Pas d\'exemple disponible pour ce fichier.</div>';
    var h='<div class="sub">La traduction du coréen est automatique : il suffit qu\'elle dise à peu près la même chose que la réplique du film.</div><span class="st-glisse">'+plur(a.exemples.length,'exemple')+' : faites glisser vers la gauche →</span><div class="st-ex">';
    a.exemples.forEach(function(e,k){h+='<figure><img loading="lazy" alt="Image du film à '+tc(e.t)+'" src="/api/ko/image/'+x.id+'/'+k+'?v='+(x.fini||0)+'"><div class="tc">'+tc(e.t)+'</div><dl>'+
      (e.fr?'<dt>Film FR</dt><dd>'+esc(e.fr)+'</dd>':'')+(e.en&&!e.fr?'<dt>Film EN</dt><dd>'+esc(e.en)+'</dd>':'')+(!e.fr&&!e.en?'<dt>Film</dt><dd class="sub">pas de réplique</dd>':'')+
      '<dt>Coréen</dt><dd class="kor" lang="ko">'+esc(e.ko)+'</dd><dt>Traduit</dt><dd>'+esc(e.trad||'—')+'</dd></dl></figure>'});
    return h+'</div>'}
  var hache=function(s){s=String(s);var h=0;for(var i=0;i<s.length;i++)h=(h*31+s.charCodeAt(i))|0;return (h>>>0).toString(36)};
  function dlBox(cle,val,lib){var id='stdl-'+hache(cle), c=esc(cle);return '<div class="st-dl"><label for="'+id+'">'+lib+'</label><span class="ctl"><button class="btn sm" data-stdlm="'+c+'" aria-label="moins 100 ms">−100</button><input id="'+id+'" class="search" type="number" step="50" inputmode="numeric" data-stdl="'+c+'" value="'+esc(val)+'"><button class="btn sm" data-stdlp="'+c+'" aria-label="plus 100 ms">+100</button><span class="sub">ms</span></span></div>'}
  function secKo(F){var x=F.aValider[cand[F.cle]||0]||F.aValider[0];if(!x)return '';
    var a=x.analyse||{}, doute=x.statut==='refuse', etape=x.pose?2:1, rep=!!(a.anciennes||[]).length;
    var h='<section class="st-sec"><h3>Coréen <span class="tag '+(doute?'warn':'ok')+'">'+(doute?'Doute':'Sûr')+'</span></h3>'+(F.aValider.length>1?'':'<div class="fic">📄 '+esc(x.nom||'')+(x.source?' · '+esc(x.source.split(':')[0]):'')+'</div>');   /* 08/12 : le nom de la release (EXTENDED…) est un repère */
    var v=dls[x.id]!=null?dls[x.id]:(x.delai||0), cal=corrKo(x), calOk=cal&&(x.analyse||{}).pose_cal;
    var corps='';
    if(etape===2&&cal&&!calOk)corps+='<div class="st-avis warn">Le fichier posé est le sous-titre d\'origine : la correction trouvée par l\'analyse ('+cal+') n\'y est pas encore. <button class="btn sm primary" data-stpose="'+x.id+'">Appliquer la correction de l\'analyse</button></div>';
    corps+=exemplesKo(x)+avisKo(x);   /* 08/12 : les photos d'abord, juste sous la ligne du sous-titre */
    corps+='<div class="st-steps"><span class="'+(etape===1?'on':'ok')+'">1. Poser à côté du film</span><span class="'+(etape===2?'on':'')+'">2. Vérifier dans Emby, régler le délai</span><span>3. Intégrer</span></div>';
    corps+=detailsKo(x);
    corps+='<div class="st-hint">'+(etape===1?'« Poser » met une copie nommée comme le film (.kor.srt) dans son dossier'+(cal?', déjà recalée avec la correction trouvée par l\'analyse ('+cal+')':'')+' : Emby la voit comme sous-titre externe. Rien ne change dans le film.'
      :(calOk?'La correction de l\'analyse ('+cal+') est déjà dans le fichier posé. Dans Emby, réglez seulement l\'écart qui reste (positif = plus tard), réécrivez le fichier pour revérifier, puis intégrez.':'Dans Emby, choisissez le sous-titre coréen externe. En avance ou en retard ? Saisissez le décalage (positif = plus tard), réécrivez le fichier pour revérifier, puis intégrez : la piste « Coréen + forcés FR » est ajoutée sans réencodage.'))+'</div>';
    if(F.aValider.length>1){h+='<div class="st-cands"><span class="sub">'+F.aValider.length+' sous-titres trouvés : touchez-en un pour le voir</span>';   /* 08/12 : nom de chaque sous-titre, comme avant */
      F.aValider.forEach(function(y,i){var ay=y.analyse||{};h+='<button class="st-cand'+(y===x?' on':'')+'" data-stcand="'+esc(F.cle)+'" data-i="'+i+'" aria-expanded="'+(y===x)+'"><b>'+(y===x?'▾ ':'▸ ')+(i+1)+'. '+esc(y.nom||'?')+'</b><small><span class="tag '+(y.statut==='pret'?'ok':'warn')+'">'+(y.statut==='pret'?'Sûr':'Doute')+'</span> '+esc((y.source?y.source.split(':')[0]:y.origine==='nas'?'trouvé sur le NAS':'déposé')+(ay.verdict==='SANS_REFERENCE'?' · rien pour vérifier : contrôle dans Emby':resume(ay.phrase)))+'</small></button>'+(y===x?'<div class="st-candet">'+corps+'</div>':'')});h+='</div>'}
    else h+=corps;   /* 08/12 : le détail du sous-titre choisi s'ouvre juste sous sa ligne */
    h+='<div class="st-act">';
    if(etape===1){h+='<div class="row"><button class="btn primary" data-stpose="'+x.id+'">Poser à côté du film pour le vérifier dans Emby</button></div>'+
      '<div class="row"><button class="btn sm" data-stint="'+x.id+'">Intégrer directement</button><button class="btn sm" data-stnon="'+x.id+'"'+(F.aValider.length>1?'>Pas bon : sous-titre suivant':' data-stcherche="1">Pas bon : en chercher un autre')+'</button></div>'}
    else{h+=dlBox(x.id,v,calOk?'Écart restant vu dans Emby':'Décalage vu dans Emby')+
      '<div class="row"><button class="btn sm" data-stpose="'+x.id+'">Réécrire le fichier posé avec ce décalage</button></div>'+
      '<div class="row"><button class="btn primary" data-stint="'+x.id+'">'+(rep?'C\'est bon : remplacer la piste coréenne':'C\'est bon : intégrer au film')+'</button></div>'+
      '<div class="row"><button class="btn sm" data-stdepose="'+x.id+'">Retirer du dossier du film</button><button class="btn sm" data-stnon="'+x.id+'"'+(F.aValider.length>1?'>Pas bon : sous-titre suivant':' data-stcherche="1">Pas bon : en chercher un autre')+'</button></div>'}
    return h+'</div></section>'}
  function resume(p){p=String(p||'');var d=p.match(/décalage [+\-−]?[\d.,]+ s/),k=p.match(/(\d+) % (?:des répliques )?pile/),v=p.match(/vitesse (?!identique)[^,;)]+/);   /* l'essentiel de l'avis, pour la liste */
    var r=[v&&v[0],d&&d[0],k&&k[1]+' % pile'].filter(Boolean);return r.length?' · '+r.join(' · '):p?' · '+(p.length>70?p.slice(0,70)+'…':p):''}
  function corrKo(x){var m=(x.analyse||{}).synchro||{};if(!m.v||(m.verdict!=='RECALE'&&m.verdict!=='DOUTEUX'))return '';   /* même règle que komod.correction */
    var v=+m.v,d=+(m.d||0),mx=(m.morceaux||[]).length;if(Math.abs(v-1)<1e-6&&Math.abs(d)<0.05&&!mx)return '';
    return (mx?'par morceaux, ':'')+(d>=0?'+':'−')+Math.abs(d).toFixed(2).replace('.',',')+' s'+(Math.abs(v-1)>=1e-6?', vitesse ×'+v.toFixed(4).replace('.',','):'')}
  function secDecision(F){var a=F.auto;if(F.aValider.length)return '';
    return '<section class="st-sec"><h3>Coréen <span class="tag warn">À décider</span></h3><div class="st-avis warn">'+esc(maj(a.detail||'aucun sous-titre sûr trouvé automatiquement'))+'.</div>'+
      '<div class="st-act"><div class="row"><button class="btn primary" data-starel="'+esc(a.path)+'">Chercher à nouveau</button><button class="btn" data-stalib="'+esc(a.path)+'">Continuer sans coréen</button></div>'+
      '<div class="sub">Vous pouvez aussi déposer un fichier coréen pour ce film (bouton « + Ajouter » en haut).</div></div></section>'}
  var LIB={fr_complet:'Français complet',en_complet:'Anglais complet',fr_force:'Français forcé'};
  function secPg(F){var p=F.pg, r=p.resultat||{}, cles=(p.besoins||[]).map(function(b){return b.lang+'_'+b.genre});
    var h='<section class="st-sec"><h3>Français / anglais <span class="tag warn">À valider</span></h3><div class="st-avis">Le film n\'a ces sous-titres qu\'en image. Les SRT trouvés sont déjà calés et posés à côté du film : vérifiez-les dans Emby (sous-titre « SRT » externe).</div>';
    cles.forEach(function(c){var v=r[c];h+='<div><b>'+esc(LIB[c]||c)+'</b> · '+(v&&v.fichier?'<span class="sub">'+esc(v.source||'')+' · '+(v.repliques||0)+' répliques · '+esc(v.phrase||'')+'</span>':'<span class="sub">pas trouvé : la piste en image reste</span>')+'</div>';
      if(v&&v.exemples&&v.exemples.length){h+='<div class="st-ex">';v.exemples.forEach(function(e,i){h+='<figure><img loading="lazy" alt="Image du film avec le sous-titre en image" src="/api/pgs/image?path='+encodeURIComponent(p.path)+'&cle='+c+'&i='+i+'"><dl><dt>SRT</dt><dd>'+esc(e.texte)+'</dd></dl></figure>'});h+='</div>'}});
    var v=pms[p.path]!=null?pms[p.path]:'0';
    return h+'<div class="st-act">'+dlBox('pg:'+p.path,v,'Décalage vu dans Emby')+
      '<div class="row"><button class="btn primary" data-stpgval="'+esc(p.path)+'">C\'est bon : intégrer</button></div><div class="row"><button class="btn sm" data-stpgrel="'+esc(p.path)+'">Chercher à nouveau</button><button class="btn sm" data-stpgign="'+esc(p.path)+'">Ignorer ce film</button></div></div></section>'}
  function secChoisir(F){var x=F.ko[0], h='<section class="st-sec"><h3>Pour quel film ?</h3><div class="st-avis warn">Le film n\'a pas été reconnu d\'après le nom du fichier.</div><div class="st-rows">';
    (x.candidats||[]).forEach(function(c){h+='<button class="btn" style="justify-content:flex-start;white-space:normal;text-align:left" data-stpick="'+x.id+'" data-path="'+esc(c.p)+'">'+esc(c.titre)+'</button>'});
    h+='<input class="search" type="search" data-stq="'+x.id+'" placeholder="Rechercher un film (titre, année…)" value="'+esc((rech[x.id]||{}).q||'')+'">';
    ((rech[x.id]||{}).r||[]).forEach(function(c){h+='<button class="btn" style="justify-content:flex-start;white-space:normal;text-align:left" data-stpick="'+x.id+'" data-path="'+esc(c.p)+'">'+esc(c.titre)+'</button>'});
    return h+'</div><div class="st-act"><div class="row"><button class="btn sm" data-stnon="'+x.id+'">Retirer ce fichier</button></div></div></section>'}
  function fiche(F){var h='<article class="card st-card" data-stfiche="'+esc(F.cle)+'"><div><h2>'+esc(F.titre)+'</h2>'+(F.path?'<div class="fic">'+esc(base(F.path))+'</div>':'')+'</div>';
    if(F.choisir)h+=secChoisir(F);
    else{if(choix[(F.aValider[0]||{}).id])h+=secChoisir({ko:[F.aValider[0]]});
      if(F.aValider.length)h+=secKo(F);else if(F.decision)h+=secDecision(F);
      if(F.pgValider)h+=secPg(F);}
    return h+'</article>'}
  function vueValider(M){var t=M.taches;
    if(!t.length)return '<div class="card st-vide"><b>Rien à valider</b><span class="sub">'+(M.cours.length?plur(M.cours.length,'travail','travaux')+' en cours (onglet « En cours »). Les sous-titres prêts apparaîtront ici tout seuls.':'Tout est à jour.')+'</span></div>';
    var i=Math.max(0,t.map(function(F){return F.cle}).indexOf(focus));focus=t[i].cle;
    var h='<div class="st-nav"><span class="pos"><b>'+(i+1)+'</b> sur '+t.length+' à valider</span><span class="row" style="display:flex;gap:6px"><button class="btn sm" data-stnav="-1"'+(i?'':' disabled')+'>‹ Précédent</button><button class="btn sm" data-stnav="1"'+(i<t.length-1?'':' disabled')+'>Suivant ›</button></span></div>';
    h+=fiche(t[i]);
    if(t.length>1){h+='<div><div class="sub" style="margin-bottom:6px">Ensuite :</div><div class="st-next">';
      t.slice(i+1).concat(t.slice(0,i)).slice(0,8).forEach(function(F){h+='<button class="btn sm" data-stgo="'+esc(F.cle)+'" title="'+esc(F.titre)+'">'+esc(F.titre)+'</button>'});h+='</div></div>'}
    return h}

  // ------------------------------------------------------------------ listes compactes (en cours, problèmes, terminés, sans résultat)
  function libPg(p){   /* 08/12 : dire ce qui est cherché (Cliffhanger : « Français/anglais » laissait croire à un manque de coréen) */
    var nm={fr:{complet:'du français complet',force:'du forcé français'},en:{complet:'de l\'anglais complet',force:'du forcé anglais'}};
    var l=(p.besoins||[]).map(function(b){return (nm[b.lang]||{})[b.genre]||((b.lang||'')+' '+(b.genre||''))});
    return l.length?'Version texte '+l.join(' et ')+' (le film l\'a en image, il s\'affiche déjà)':'Français/anglais'}
  function ligne(e){var x=e.x, s='', sub='', r='';
    if(e.t==='ko'){var xs=e.xs||[x], n=xs.length, ids=xs.map(function(y){return y.id}).join(','), sansRef=(x.analyse||{}).verdict==='SANS_REFERENCE';
      var st={a_analyser:'coréen · en attente d\'analyse',analyse:'coréen · analyse en cours (lecture du film)',integration:x.job===0?'coréen · repasse à l\'encodeur juste après le traitement en cours':x.file==='running'?'coréen · intégration en cours (remux)':'coréen · en file pour l\'intégration',
        fait:'coréen · '+(x.detail||'intégré'),erreur:'coréen · '+(x.detail||'erreur'),reserve:'coréen · en réserve (pas encore analysé)',refuse:'coréen · refusé : '+((x.analyse||{}).phrase||x.detail||''),pret:'coréen · déjà présent et bon dans le film'}[x.statut]||x.statut;
      if(n>1)st=st.replace(/^coréen · /,'coréen · '+n+' sous-titres · ');
      if(sansRef)st=st.replace(/[.\s]+$/,'')+'. Ils seront réanalysés tout seuls dès que le film aura des sous-titres texte (remux, nouvelle version)';
      s=(x.statut==='analyse'||x.statut==='integration'?SPIN:'')+esc(maj(st));sub=xs.map(function(y){return y.nom||''});
      var tous=n>1?' les '+n:'';
      if(x.statut==='erreur'){if(/remux|intégr/i.test(x.detail||'')&&x.analyse)r+='<button class="btn sm primary" data-stkorep="'+ids+'">Réessayer'+tous+'</button>';else if(x.film)r+='<button class="btn sm primary" data-stana="'+ids+'">Réanalyser'+tous+'</button>';r+='<button class="btn sm" data-stnon="'+ids+'">Retirer'+tous+'</button>'}
      if(x.statut==='reserve')r+='<button class="btn sm" data-stres="'+ids+'">Analyser'+tous+'</button>';
      if(x.statut==='refuse'&&!sansRef)r+='<button class="btn sm" data-stana="'+ids+'">Réanalyser'+tous+'</button>';
      if(x.statut==='a_analyser'||x.statut==='reserve'||x.statut==='refuse')r+='<button class="btn sm" data-stnon="'+ids+'">Retirer'+tous+'</button>'}
    else if(e.t==='auto'){s=SPIN+'Coréen · recherche automatique puis analyse';r='<button class="btn sm" data-stalib="'+esc(e.a.path)+'">Continuer sans coréen</button>'}
    else{var p=e.p;s=(p.etat==='cherche'||p.etat==='valide'?SPIN:'')+libPg(p)+' · '+esc(p.etat==='cherche'?'recherche en cours':p.detail||p.etat);
      if(p.etat==='rien')r='<button class="btn sm" data-stpgrel="'+esc(p.path)+'">Chercher à nouveau</button>';
      if(p.etat==='erreur')r='<button class="btn sm primary" data-stpgrep="'+esc(p.path)+'">Réessayer</button><button class="btn sm" data-stpgign="'+esc(p.path)+'">Ignorer</button>'}
    return '<div class="st-ln"><div class="l"><span>'+s+(e.ts?' · '+fmtDate(e.ts):'')+'</span>'+[].concat(sub||[]).filter(Boolean).map(function(z){return '<span class="sub">'+esc(z)+'</span>'}).join('')+'</div>'+(r?'<div class="r">'+r+'</div>':'')+'</div>'}
  // ------------------------------------------------------------------ onglet « À faire » : films sans sous-titre coréen (08/12)
  function chargeAF(){afT=Date.now();return api('/api/ko/afaire').then(function(r){
    if(r&&r.items){r.items.forEach(function(x){if(afOrdre[x.path]==null)afOrdre[x.path]=Object.keys(afOrdre).length});AF=r}
    else AF={error:(r&&r.error)||'liste indisponible'};vu='';render()}).catch(function(){})}
  function etatAF(x){
    if(x.etat==='cherche'){var r=(KO.recherches||[]).filter(function(y){return y.id===x.rid})[0], j=(r&&r.journal)||{}, site=Object.keys(j).filter(function(k){return j[k]&&j[k].etat==='cherche'||j[k]&&j[k].etape==='analyse'})[0];
      return SPIN+'<span>'+(x.lot?'Lot : r':'R')+'echerche en cours'+(site?' · '+esc(site)+(j[site].etape==='analyse'?' : analyse des fichiers reçus (lecture du film)':''):'')+'</span>'}
    if(x.etat==='analyse')return SPIN+'<span>Fichiers trouvés, analyse en cours</span>';
    if(x.etat==='valider')return '<span>Trouvé : à valider dans « À valider »</span>';
    if(x.etat==='integration')return SPIN+'<span>Validé : intégration à l\'encodeur</span>';
    if(x.etat==='relance')return '<span>Sous-titre retiré : nouvelle recherche dans un instant</span>';   /* 09/12 */
    if(x.etat==='rien'||x.etat==='reprise')return '<span>Cherché'+(x.quand?' le '+esc(fmtDate(x.quand).split(' ').slice(0,2).join(' ')):'')+' : '+esc(x.detail||'rien trouvé')+'</span>';
    return '<span>Jamais cherché</span>'}
  function libLot(L,n){   /* 09/12 : lots en continu tant que les sites ont du quota */
    if(!n||L.etat==='arrete')return 'aucune recherche automatique';
    return {cours:'(lot en cours : '+(L.fait||0)+' / '+n+' lancés)',
      suivant:'(lot suivant : il démarre dans un instant)',
      attente:'(lot suivant dès qu\'il reste moins de '+L.seuil+' sous-titres à valider : '+L.stock+' en attente)',
      quota:'(quota du jour des sites atteint : reprise demain)',
      pause:'(en attente : '+esc(L.raison||'pause')+')', sans_cle:'(aucun site configuré)'}[L.etat]||'en commençant par les films jamais cherchés'}
  function vueAFaire(){
    if(!AF)return '<div class="card st-vide"><span class="sub">'+SPIN+'Lecture de la liste des films (Emby)…</span></div>';
    if(AF.error)return '<div class="card st-vide"><b>Liste indisponible</b><span class="sub">'+esc(AF.error)+'</span><button class="btn sm" data-staf-recharge="1">Réessayer</button></div>';
    var tot=AF.total||0, av=AF.avec||0, L=AF.lot||{}, n=afLot!=null?afLot:L.n;
    var h='<div class="card st-af-tete"><div class="big">'+av+' films sur '+tot+' ont le coréen</div>'+
      '<div class="st-af-jauge" role="progressbar" aria-valuemin="0" aria-valuemax="'+tot+'" aria-valuenow="'+av+'"><i style="width:'+(tot?Math.max(1,av*100/tot):0).toFixed(1)+'%"></i></div>'+
      '<span class="sub">'+plur(AF.items.length,'film')+' à faire'+(AF.vo_ko?' · '+plur(AF.vo_ko,'film')+' en coréen d\'origine, sans besoin':'')+'</span>'+
      '<div class="st-af-lot"><span>Cherche automatiquement, jour et nuit, par lots de</span><select data-staf-lot="1" aria-label="Films par lot">'+
      [0,10,20,30,50,100].map(function(v){return '<option value="'+v+'"'+(v===n?' selected':'')+'>'+(v?plur(v,'film'):'aucun film')+'</option>'}).join('')+'</select>'+
      '<span>'+libLot(L,n)+'</span></div>'+
      '<span class="sub">Le bouton « Chercher » marche à tout moment et passe devant le lot. Ce qui est trouvé arrive dans « À valider ».</span></div>';
    h+='<input class="search" type="search" id="st-afq" value="'+esc(afq)+'" placeholder="Filtrer : titre, année…" aria-label="Filtrer les films">';
    var q=afq.trim().toLowerCase().normalize('NFD').replace(/[\u0300-\u036f]/g,''), sans=function(s){return String(s||'').toLowerCase().normalize('NFD').replace(/[\u0300-\u036f]/g,'')};
    var l=AF.items.filter(function(x){return !q||sans(x.titre+' '+(x.annee||'')).indexOf(q)>=0}).sort(function(a,b){return afOrdre[a.path]-afOrdre[b.path]});
    if(!l.length)h+='<div class="card st-vide"><span class="sub">'+(q?'Aucun film ne correspond.':'Tous vos films ont le coréen.')+'</span></div>';
    h+='<div class="st-rows">'+l.slice(0,afn).map(function(x){var b='';
      if(x.etat==='jamais'||x.etat==='rien'||x.etat==='reprise')b='<button class="btn sm primary" data-staf-go="'+esc(x.path)+'">'+(x.etat!=='jamais'?'Chercher à nouveau':'Chercher')+'</button><button class="btn sm" data-staf-non="'+esc(x.path)+'">Pas besoin</button>';
      else if(x.etat==='valider')b='<button class="btn sm primary" data-sttab="valider">Valider</button>';
      return '<div class="card st-af"><b class="t">'+esc(x.titre)+(x.annee?' ('+x.annee+')':'')+'<span class="q">'+esc(x.q)+'</span></b><div class="b">'+b+'</div><div class="e">'+etatAF(x)+'</div></div>'}).join('')+'</div>';
    if(l.length>afn)h+='<button class="btn" data-staf-plus="1" style="justify-self:center">Afficher '+Math.min(40,l.length-afn)+' de plus (sur '+(l.length-afn)+')</button>';
    if((AF.de_cote||[]).length)h+='<details class="st-det"><summary>'+plur(AF.de_cote.length,'film mis','films mis')+' de côté (« Pas besoin »)</summary><div class="st-rows" style="margin-top:8px">'+
      AF.de_cote.map(function(x){return '<div class="card st-af"><b class="t">'+esc(x.titre)+(x.annee?' ('+x.annee+')':'')+'</b><div class="b"><button class="btn sm" data-staf-oui="'+esc(x.path)+'">Remettre dans la liste</button></div></div>'}).join('')+'</div></details>';
    return h}
  function vueListe(l,vide,max){if(!l.length)return '<div class="card st-vide"><span class="sub">'+vide+'</span></div>';
    var g=[], idx={};l.forEach(function(e){var k=e.F.cle||e.F.titre;if(idx[k]==null){idx[k]=g.length;g.push({F:e.F,l:[]})}g[idx[k]].l.push(e)});
    max=max||200;
    g.forEach(function(G){var vus={}, out=[];   /* 08/12 : 5 sous-titres refusés pour la même raison = une ligne, un bouton (Vaiana) */
      G.l.forEach(function(e){if(e.t!=='ko'){out.push(e);return}var a=e.x.analyse||{}, k=e.x.statut+'|'+(a.verdict||'')+'|'+(a.phrase||e.x.detail||'');
        if(vus[k]){vus[k].xs.push(e.x);return}var m={t:'ko',x:e.x,xs:[e.x],F:e.F,ts:e.ts};vus[k]=m;out.push(m)});G.l=out});
    return '<div class="st-rows">'+g.slice(0,max).map(function(G){return '<div class="card st-row"><b class="t">'+esc(G.F.titre)+'</b>'+G.l.map(ligne).join('')+'</div>'}).join('')+'</div>'+(g.length>max?'<div class="sub">… et '+plur(g.length-max,'film')+' de plus</div>':'')}

  // ------------------------------------------------------------------ panneau « Ajouter » : dépôt, recherche en ligne, NAS, sites
  var FR=[], FP=null;
  function panneau(){return '<div class="card st-pan" id="st-pan"><div style="display:flex;justify-content:space-between;gap:8px;align-items:center"><h2 style="margin:0;font-size:16px">Ajouter un sous-titre coréen</h2><button class="btn sm" data-stajout="0">Fermer</button></div>'+
    '<div class="st-drop" id="st-drop"><b>Déposez vos fichiers ici</b><span class="sub">.srt, .smi, .ass, .ssa, .zip ou .mkv de sous-titres</span><label class="btn primary" style="cursor:pointer">Choisir des fichiers<input type="file" id="st-file" multiple accept=".srt,.smi,.ass,.ssa,.zip,.mkv" hidden></label></div>'+
    '<div style="display:grid;gap:8px"><b style="font-size:14px">Chercher en ligne pour un film</b><input class="search" type="search" id="st-fq" placeholder="Nom du film (titre, année…)" aria-label="Nom du film"><div id="st-fres" class="st-rows"></div><div id="st-fpan"></div></div>'+
    '<div class="row" style="display:flex;gap:8px;flex-wrap:wrap;align-items:center"><button class="btn sm" id="st-scan">Chercher sur le NAS</button><span class="sub">les fichiers coréens déjà posés à côté d\'un film ou copiés dans MouFlencoder/Coreen-a-integrer</span></div>'+
    '<details class="st-det"><summary>Sites de sous-titres : comptes et clés</summary><div class="ko-sites-form" style="margin-top:10px"><span class="sub">Chargement…</span></div></details></div>'}
  function rendF(){var el=$('#st-fres');if(!el)return;el.innerHTML=FR.slice(0,8).map(function(c){return '<button class="btn sm" style="justify-content:flex-start;white-space:normal;text-align:left" data-stfp="'+esc(c.p)+'">'+esc(c.titre)+'</button>'}).join('')+(FR.length>8?'<span class="sub">'+FR.length+' résultats : précisez.</span>':'')}
  function rendP(){var el=$('#st-fpan');if(!el)return;if(!FP){el.innerHTML='';return}if(FP.charge){el.innerHTML='<div class="sub">'+SPIN+' Recherche du film…</div>';return}
    var d=FP.d, h='<div style="display:grid;gap:8px"><b>'+esc(FP.titre)+'</b><span class="sub">'+(d.titre_ko?'Titre coréen : '+esc(d.titre_ko)+' · ':'')+(d.ident.imdb?'IMDb '+esc(d.ident.imdb):'pas de numéro IMDb dans le .nfo')+'</span>';
    var live=(KO.recherches||[]).filter(function(r){return r.path===FP.p})[0];
    if(live&&live.etat==='en_cours')h+='<div class="st-avis">'+SPIN+' Recherche en cours : suivez-la dans le bandeau en haut. Les fichiers trouvés arrivent dans « À valider » ou « En cours ».</div>';
    else if(d.actifs.length&&d.ident.imdb)h+='<div><button class="btn primary" data-stgo-rech="'+esc(FP.p)+'">Chercher automatiquement ('+esc(d.actifs.join(', '))+')</button></div>';
    else if(!d.actifs.length)h+='<span class="sub">Aucun site configuré (voir « Sites de sous-titres »).</span>';
    (d.liens||[]).forEach(function(l){h+='<div class="kolien"><a href="'+esc(l.url)+'" target="_blank" rel="noopener noreferrer">'+esc(l.site)+' ↗</a><span class="sub">'+esc(l.guide)+'</span></div>'});
    el.innerHTML=h+'</div>'}
  var AIDE={opensubtitles:'Créez un compte gratuit sur opensubtitles.com, puis dans votre profil « API consumers », créez une application nommée <b>MouFlencoder</b> : la clé s\'affiche. Identifiant et mot de passe : ceux du compte.',
    subdl:'Créez un compte sur subdl.com ; la clé API est dans votre espace (panel, « API »).',subsource:'Créez un compte sur subsource.net ; la clé se génère depuis votre profil (rubrique API).'};
  var NOMS={opensubtitles:'OpenSubtitles',subdl:'SubDL',subsource:'SubSource'};
  function sites(){api('/api/ko/sites').then(function(r){if(!r||!r.cles)return;var c=r.cles, par={};Object.keys(c).forEach(function(n){(par[c[n].site]=par[c[n].site]||[]).push(n)});
    var h='<span class="sub">Les clés restent sur le serveur (fichier protégé) ; laissez un champ vide pour garder la valeur actuelle.'+(r.actifs&&r.actifs.length?' Actifs : '+esc(r.actifs.join(', '))+'.':'')+'</span>';
    Object.keys(par).forEach(function(site){h+='<div style="margin-top:12px"><b>'+(NOMS[site]||site)+'</b><div class="sub" style="margin:2px 0 6px">'+(AIDE[site]||'')+'</div><div class="kocles">';
      par[site].forEach(function(n){var x=c[n];h+='<label>'+esc(x.libelle)+(x.ok?' <span class="sub">('+esc(x.indice)+')</span>':'')+'<input class="search" type="'+(/PASSWORD/.test(n)?'password':'text')+'" autocomplete="off" spellcheck="false" data-kocle="'+n+'" placeholder="'+(x.ok?'déjà enregistré':'à renseigner')+'"></label>'});
      h+='</div></div>'});
    h+='<div style="margin-top:12px;display:flex;gap:8px;flex-wrap:wrap;align-items:center"><button class="btn sm primary" data-kosave="1">Enregistrer et tester</button><span class="sub" data-komsg="1"></span></div>';
    $$('.ko-sites-form').forEach(function(el){el.innerHTML=h})}).catch(function(){})}
  function envoyer(files){var fd=new FormData();Array.prototype.forEach.call(files,function(f){fd.append('f',f)});
    toast('Envoi de '+plur(files.length,'fichier')+'…');
    api('/api/ko/upload',{method:'POST',body:fd,raw:true}).then(function(r){var err=(r.items||[]).filter(function(x){return x.erreur});
      toast(err.length?err.map(function(x){return x.nom+' : '+x.erreur}).join(' · '):'Reçu : analyse en cours (voir le bandeau en haut)');ajout=false;vu='';refresh()}).catch(function(){toast('Envoi impossible')})}

  // ------------------------------------------------------------------ affichage
  function cale(){   // le bandeau se colle sous la barre du haut de l'application ; la barre d'actions au-dessus de la navigation du bas (téléphone)
    var top=0, bot=0;$$('.top,.rail').forEach(function(el){var cs=getComputedStyle(el), r=el.getBoundingClientRect();if(cs.position==='sticky'&&r.height<240&&r.top<=2)top=Math.max(top,r.height)});
    $$('.rail,nav,.bnav,.tabbar,.mnav').forEach(function(el){var cs=getComputedStyle(el);if(cs.position==='fixed'&&cs.display!=='none'&&cs.visibility!=='hidden'){var r=el.getBoundingClientRect();if(r.height>20&&r.height<140&&Math.abs(r.bottom-innerHeight)<2&&r.width>innerWidth*0.8)bot=Math.max(bot,r.height)}});
    ROOT.style.setProperty('--st-top',top+'px');ROOT.style.setProperty('--st-bot',bot+'px')}
  function render(){if(!ROOT)return;var M=modele();
    var cle=JSON.stringify([KO,PG,onglet,focus,cand,ajout,choix,rech,AF,afq,afn,afLot]), cb=JSON.stringify([S.job,S.step,Math.round(S.pct||0),S.blocked,S.queue_len]);
    // 08/12 : l'avancement de l'encodeur change toutes les 3 s ; seul le bandeau est redessiné, sinon le carrousel des exemples revenait à la première image
    var bar=ROOT.querySelector('.st-bar');
    if(cle===vu&&bar){if(cb!==vuBar){vuBar=cb;bar.innerHTML=barre(M);cale()}return}
    vu=cle;vuBar=cb;
    var defil=[].map.call(ROOT.querySelectorAll('.st-ex'),function(x){return x.scrollLeft});   // position du carrousel gardée si la fiche est redessinée
    var foc=document.activeElement, fid=foc&&foc.id, pos=fid&&foc.selectionStart!=null?foc.selectionStart:null, fq=foc&&foc.dataset?foc.dataset.stq:null;
    var h='<div class="st-bar">'+barre(M)+'</div><div class="st-main">';
    if(ajout)h+=panneau();
    h+=onglet==='valider'?vueValider(M):onglet==='afaire'?vueAFaire():onglet==='cours'?vueListe(M.cours,'Rien ne tourne en ce moment.'):onglet==='pbs'?vueListe(M.pbs,'Aucun problème.'):onglet==='finis'?vueListe(M.finis,'Rien de terminé récemment.',80):vueListe(M.rien,'Rien.',80);
    var pan=$('#st-pan'), garde=ajout&&pan;   // le panneau d'ajout n'est pas reconstruit pendant qu'on s'en sert (saisie, résultats)
    if(garde){var tmp=document.createElement('div');tmp.innerHTML=h+'</div>';var neuf=tmp.querySelector('#st-pan');neuf.parentNode.replaceChild(pan,neuf);ROOT.innerHTML='';while(tmp.firstChild)ROOT.appendChild(tmp.firstChild)}
    else{ROOT.innerHTML=h+'</div>';if(ajout)brancherPanneau()}
    if(fid){var i=document.getElementById(fid);if(i&&i!==document.activeElement){i.focus();try{if(pos!=null)i.setSelectionRange(pos,pos)}catch(e){}}}
    if(fq){var q=ROOT.querySelector('[data-stq="'+fq+'"]');if(q){q.focus();try{q.setSelectionRange(q.value.length,q.value.length)}catch(e){}}}
    [].forEach.call(ROOT.querySelectorAll('.st-ex'),function(x,i){if(defil[i])x.scrollLeft=defil[i]});
    cale()}
  function brancherPanneau(){var dz=$('#st-drop');if(!dz)return;
    ['dragenter','dragover'].forEach(function(ev){dz.addEventListener(ev,function(e){e.preventDefault();dz.classList.add('on')})});
    ['dragleave','drop'].forEach(function(ev){dz.addEventListener(ev,function(e){e.preventDefault();dz.classList.remove('on')})});
    dz.addEventListener('drop',function(e){if(e.dataTransfer&&e.dataTransfer.files.length)envoyer(e.dataTransfer.files)});
    $('#st-file').addEventListener('change',function(){if(this.files.length)envoyer(this.files);this.value=''});
    $('#st-fq').addEventListener('input',function(){var q=this.value;clearTimeout(tq.f);tq.f=setTimeout(function(){if(q.trim().length<2){FR=[];rendF();return}
      api('/api/ko/search?q='+encodeURIComponent(q)).then(function(r){if($('#st-fq')&&$('#st-fq').value===q){FR=r||[];rendF()}})},300)});
    sites()}
  function refresh(){return Promise.all([api('/api/ko/list'),api('/api/pgs/etat').catch(function(){return null}),api('/api/state').catch(function(){return null})]).then(function(r){
    if(r[0]&&!r[0].error)KO=r[0];if(r[1]&&!r[1].error)PG=r[1];if(r[2]&&!r[2].error)S=r[2];render();if((onglet==='afaire'||!afT)&&Date.now()-afT>15000)chargeAF();if(FP&&FP.d)rendP()}).catch(function(){})}
  // après une décision : la fiche suivante arrive à la même place, sans défiler
  function suivant(){var t=modele().taches, i=t.map(function(F){return F.cle}).indexOf(focus);focus=(t[i+1]||t[i-1]||{}).cle||null;vu='';
    var bar=$('#v-ko .st-bar');if(bar){var y=bar.getBoundingClientRect().bottom;if(y<0||window.scrollY>ROOT.offsetTop)window.scrollTo({top:ROOT.offsetTop,behavior:'smooth'})}}
  function trouve(id){return (KO.items||[]).filter(function(x){return String(x.id)===String(id)})[0]}
  function delai(id){return parseInt(dls[id]||(trouve(id)||{}).delai||'0',10)||0}
  function apres(r,ok){if(r&&r.error){toast(r.error);vu='';render();return}   /* 08/12 : refus du serveur : message et boutons rendus (plus de « Envoi… » sans fin) */if(r&&r.msg)toast(r.msg);if(ok)ok();vu='';refresh()}
  var tq={};
  function onInput(e){var t=e.target;if(!t.dataset)return;
    if(t.id==='st-afq'){afq=t.value;afn=40;render();return}
    if(t.dataset.stafLot){afLot=+t.value;post('/api/ko/afaire/lot',{n:afLot}).then(function(r){if(r.error)toast(r.error);else toast(r.n?'Chaque nuit : '+plur(r.n,'film')+' cherchés':'Lot de nuit arrêté');chargeAF()});return}
    if(t.dataset.stdl!=null){var k=t.dataset.stdl;if(k.indexOf('pg:')===0)pms[k.slice(3)]=t.value;else dls[k]=t.value;return}
    if(t.dataset.stq){var id=t.dataset.stq, q=t.value;rech[id]={q:q,r:(rech[id]||{}).r||[]};clearTimeout(tq[id]);
      tq[id]=setTimeout(function(){if(q.trim().length<2){rech[id].r=[];vu='';render();return}api('/api/ko/search?q='+encodeURIComponent(q)).then(function(r){if((rech[id]||{}).q===q){rech[id].r=r||[];vu='';render()}})},300)}}
  function onClick(e){var t=e.target, b;
    if((b=t.closest('[data-sttab]'))){onglet=b.dataset.sttab;if(onglet==='afaire'){afOrdre={};afn=40;chargeAF()}vu='';render();if(onglet==='valider'&&b.closest('.st-af'))window.scrollTo({top:ROOT.offsetTop,behavior:'smooth'});return}
    if((b=t.closest('[data-staf-recharge]'))){AF=null;chargeAF();return}
    if((b=t.closest('[data-staf-plus]'))){afn+=40;vu='';render();return}
    if((b=t.closest('[data-staf-go]'))){var pa=b.getAttribute('data-staf-go');b.disabled=true;b.innerHTML=SPIN+'Lancement…';
      post('/api/ko/chercher',{path:pa}).then(function(r){if(r.error){toast(r.error);b.disabled=false;b.textContent='Chercher';return}
        (AF.items||[]).forEach(function(x){if(x.path===pa){x.etat='cherche';x.rid=r.id;x.lot=false}});vu='';refresh().then(chargeAF)});return}
    if((b=t.closest('[data-staf-non]'))||(b=t.closest('[data-staf-oui]'))){var pn=b.getAttribute('data-staf-non')||b.getAttribute('data-staf-oui'), oui=!!b.dataset.stafOui;b.disabled=true;
      post('/api/ko/afaire/besoin',{path:pn,besoin:oui}).then(function(r){if(r.error){toast(r.error);b.disabled=false;return}toast(oui?'Remis dans la liste':'Mis de côté : il ne sera plus proposé');chargeAF()});return}
    if((b=t.closest('[data-stajout]'))){ajout=b.dataset.stajout==='1'&&!ajout;vu='';render();if(ajout)window.scrollTo({top:ROOT.offsetTop,behavior:'smooth'});return}
    if((b=t.closest('[data-stnav]'))){var tt=modele().taches, i=tt.map(function(F){return F.cle}).indexOf(focus)+(+b.dataset.stnav);if(tt[i]){focus=tt[i].cle;vu='';render()}return}
    if((b=t.closest('[data-stgo]'))){focus=b.dataset.stgo;vu='';render();window.scrollTo({top:ROOT.offsetTop,behavior:'smooth'});return}
    if((b=t.closest('[data-stcand]'))){cand[b.dataset.stcand]=+b.dataset.i;vu='';render();var on=ROOT.querySelector('.st-cand.on'),bar=ROOT.querySelector('.st-bar');if(on)window.scrollTo({top:on.getBoundingClientRect().top+window.scrollY-(bar?bar.getBoundingClientRect().bottom:0)-8,behavior:'smooth'});return}
    if((b=t.closest('[data-stdlm]'))||(b=t.closest('[data-stdlp]'))){var k=b.dataset.stdlm||b.dataset.stdlp, inp=document.getElementById('stdl-'+hache(k));if(!inp)return;
      inp.value=(parseInt(inp.value||'0',10)||0)+(b.dataset.stdlm?-100:100);inp.dispatchEvent(new Event('input',{bubbles:true}));return}
    if((b=t.closest('[data-stpose]'))){var x=trouve(b.dataset.stpose);if(!x)return;b.disabled=true;b.innerHTML=SPIN+'Pose à côté du film…';
      post('/api/ko/poser',{id:x.id,confirm:true,forcer:x.statut==='refuse'||!!(x.analyse||{}).doute,delai:delai(x.id)}).then(function(r){apres(r)});return}
    if((b=t.closest('[data-stint]'))){var xi=trouve(b.dataset.stint);if(!xi)return;var a=xi.analyse||{}, rep=!!(a.anciennes||[]).length, dl=delai(xi.id), dout=xi.statut==='refuse'||!!a.doute;
      var go=function(){b.disabled=true;b.innerHTML=SPIN+'Envoi à l\'encodeur…';
        var fin=function(){post('/api/ko/integrer',{id:xi.id,remplacer:rep,forcer:dout,confirm:true,delai:dl}).then(function(r){apres(r,suivant)})};
        if(xi.pose)fin();else post('/api/ko/poser',{id:xi.id,confirm:true,forcer:dout,delai:dl}).then(function(r){if(r.error){toast(r.error);b.disabled=false;return}fin()})};
      modal(rep?'Remplacer la piste coréenne ?':'Intégrer ce sous-titre ?','Film : '+titre(xi.film)+'. '+(corrKo(xi)?'Correction de l\'analyse : '+corrKo(xi)+'. ':'')+(dl?'Décalage en plus : '+(dl>0?'+':'')+dl+' ms. ':'')+(dout?(a.verdict==='SANS_REFERENCE'?'Vous confirmez avoir vérifié dans Emby que le coréen tombe au bon moment (l\'appli n\'a rien pu vérifier). ':'Vous confirmez, après les exemples, que les répliques correspondent. '):'')+
        'Un remux ajoute la piste « Coréen + forcés FR (ASS) », jamais par défaut, sans réencodage'+(rep?' ; l\'ancienne piste coréenne est retirée':'')+'.',go,rep?'Remplacer':'Intégrer');return}
    if((b=t.closest('[data-stdepose]'))){var xd=trouve(b.dataset.stdepose);if(!xd)return;
      modal('Retirer du dossier du film ?','Le fichier posé à côté du film est mis à l\'abri dans MouFlencoder/Coreen-a-verifier : rien n\'est supprimé.',function(){post('/api/ko/deposer',{id:xd.id,confirm:true}).then(function(r){apres(r)})},'Retirer');return}
    if((b=t.closest('[data-stnon]'))){var lst=b.dataset.stnon.split(',').map(trouve).filter(Boolean), xn=lst[0];if(!xn)return;
      if(b.dataset.stcherche){modal('Retirer ce sous-titre et en chercher un autre ?','Il ne sera plus proposé, ni retéléchargé ; rien ne change dans le film.'+(xn.pose?' La copie posée à côté du film est retirée.':'')+
        ' Une nouvelle recherche part dès que rien d\'autre ne cherche : suivez-la dans « À faire ». Si un site a atteint son quota du jour, elle reprend toute seule après 1h du matin.',function(){   /* 09/12 */
        post('/api/ko/oublier',{id:xn.id,chercher:true}).then(function(r){apres(r,function(){afT=0;if(onglet==='valider'&&!(modele().taches.some(function(F){return F.cle===focus})))suivant()})})},'Retirer et chercher');return}
      modal(lst.length>1?'Retirer ces '+lst.length+' sous-titres ?':'Retirer ce sous-titre ?',(xn.origine==='nas'?'Le fichier reste sur le NAS ; il ne sera plus proposé.':(lst.length>1?'Ils ne seront plus proposés':'Il ne sera plus proposé')+' ; rien ne change dans le film.')+(lst.some(function(y){return y.pose})?' La copie posée à côté du film est mise à l\'abri.':''),function(){
        Promise.all(lst.map(function(y){return post('/api/ko/oublier',{id:y.id})})).then(function(rs){apres(rs.filter(function(r){return r&&r.error})[0]||rs[0],function(){if(onglet==='valider'&&!(modele().taches.some(function(F){return F.cle===focus})))suivant()})})},'Retirer');return}
    if((b=t.closest('[data-stchg]'))){choix[b.dataset.stchg]=1;vu='';render();return}
    if((b=t.closest('[data-stpick]'))){var id=b.dataset.stpick;post('/api/ko/film',{id:+id,path:b.dataset.path}).then(function(r){apres(r,function(){delete choix[id];delete rech[id]})});return}
    if((b=t.closest('[data-stana]'))){var la=b.dataset.stana.split(',');b.disabled=true;Promise.all(la.map(function(i){return post('/api/ko/reanalyser',{id:+i})})).then(function(rs){var er=rs.filter(function(r){return r&&r.error})[0];apres(er||rs[0]);if(!er){onglet='cours';vu='';render();toast(la.length>1?la.length+' analyses en file : suivez-les dans « En cours »':'Analyse en file : suivez-la dans « En cours »')}});return}
    if((b=t.closest('[data-stkorep]'))){b.disabled=true;Promise.all(b.dataset.stkorep.split(',').map(function(i){return post('/api/ko/reprendre',{id:+i})})).then(function(rs){apres(rs.filter(function(r){return r&&r.error})[0]||rs[0])});return}
    if((b=t.closest('[data-stpgrep]'))){b.disabled=true;post('/api/pgs/reprendre',{path:b.dataset.stpgrep}).then(function(r){apres(r)});return}
    if((b=t.closest('[data-stres]'))){Promise.all(b.dataset.stres.split(',').map(function(i){return post('/api/ko/reserve',{id:+i})})).then(function(rs){apres(rs.filter(function(r){return r&&r.error})[0]||rs[0])});return}
    if((b=t.closest('[data-stalib]'))){var pl=b.dataset.stalib;modal('Continuer sans coréen ?','Le film est traité sans sous-titre coréen. Vous pourrez toujours en ajouter un plus tard.',function(){post('/api/ko/auto/liberer',{path:pl}).then(function(r){apres(r,suivant)})},'Continuer');return}
    if((b=t.closest('[data-starel]'))){post('/api/ko/auto/relancer',{path:b.dataset.starel}).then(function(r){apres(r,suivant);if(!r.error)toast('Nouvelle recherche dans quelques secondes')});return}
    if((b=t.closest('[data-stpgval]'))){var p=b.dataset.stpgval, ms=parseInt(pms[p]||'0',10)||0;
      modal('Intégrer ces sous-titres ?',(ms?'Décalage appliqué : '+(ms>0?'+':'')+ms+' ms. ':'')+'L\'harmonisation (en tête de file) ajoute les sous-titres au style habituel et retire la piste en image du même genre. L\'image n\'est pas réencodée.',
        function(){b.disabled=true;b.innerHTML=SPIN+'Envoi…';post('/api/pgs/valider',{path:p,ms:ms}).then(function(r){apres(r,suivant)})},'Intégrer');return}
    if((b=t.closest('[data-stpgrel]'))){b.disabled=true;post('/api/pgs/relancer',{path:b.dataset.stpgrel}).then(function(r){apres(r);if(!(r&&r.error)){onglet='cours';vu='';render()}});return}
    if((b=t.closest('[data-stpgign]'))){var q=b.dataset.stpgign;modal('Ignorer ce film ?','Les SRT posés à côté du film sont retirés ; les sous-titres en image restent tels quels.',function(){post('/api/pgs/ignorer',{path:q}).then(function(r){apres(r,suivant)})},'Ignorer');return}
    if((b=t.closest('[data-stfp]'))){var pth=b.dataset.stfp;FP={p:pth,titre:b.textContent,charge:1};FR=[];rendF();rendP();
      api('/api/ko/liens?path='+encodeURIComponent(pth)).then(function(d){if(!FP||FP.p!==pth)return;if(d.error){toast(d.error);FP=null;rendP();return}FP.charge=0;FP.d=d;rendP()});return}
    if((b=t.closest('[data-stgo-rech]'))){b.disabled=true;b.innerHTML=SPIN+'Lancement…';post('/api/ko/chercher',{path:b.getAttribute('data-stgo-rech')}).then(function(r){if(r.error){toast(r.error);b.disabled=false;return}toast('Recherche lancée : suivez-la dans le bandeau en haut');refresh().then(rendP)});return}
    if((b=t.closest('#st-scan'))){b.disabled=true;b.innerHTML=SPIN+'Recherche sur le NAS…';post('/api/ko/scan').then(function(r){b.disabled=false;b.textContent='Chercher sur le NAS';toast(r.n?plur(r.n,'sous-titre')+' trouvé'+(r.n>1?'s':''):'Rien de nouveau sur le NAS');refresh()}).catch(function(){b.disabled=false});return}
  }
  document.addEventListener('toggle',function(e){var d=e.target;if(d&&d.dataset&&d.dataset.stdet)ouvDet[d.dataset.stdet]=d.open},true);
  // enregistrement des clés : même formulaire dans la page Sous-titres et dans Réglages > Accès et clés
  document.addEventListener('click',function(e){var b=e.target.closest&&e.target.closest('[data-kosave]');if(!b)return;var box=b.closest('.ko-sites-form'), o={};
    box.querySelectorAll('[data-kocle]').forEach(function(i){if(i.value.trim())o[i.dataset.kocle]=i.value.trim()});
    var msg=box.querySelector('[data-komsg]');b.disabled=true;msg.textContent='Enregistrement et test…';
    post('/api/ko/sites',o).then(function(r){b.disabled=false;if(r.error){msg.textContent=r.error;return}var t2=Object.keys(r.tests||{}).map(function(k){return k+' '+r.tests[k]});
      var txt=t2.length?t2.join(' · '):'Enregistré (aucun site complet à tester).';sites();setTimeout(function(){$$('.ko-sites-form [data-komsg]').forEach(function(m){m.textContent=txt})},400)}).catch(function(){b.disabled=false;msg.textContent='Erreur réseau'})});
  function build(){ROOT=$('#v-ko');if(!ROOT||ROOT.dataset.built)return;ROOT.dataset.built='1';ROOT.addEventListener('click',onClick);ROOT.addEventListener('input',onInput);window.addEventListener('resize',function(){if(open_)cale()})}
  (function(){var st=document.createElement('style');st.textContent=CSS;document.head.appendChild(st)})();
  window.MFKO={sitesForm:sites,open:function(){build();if(!open_){open_=true;vu='';refresh();clearInterval(timer);timer=setInterval(function(){if(!document.hidden)refresh()},3000)}},
    close:function(){open_=false;clearInterval(timer)}};
  var sec=document.getElementById('v-ko');if(sec&&!sec.hidden)window.MFKO.open();
  if(document.querySelector('#v-settings .ko-sites-form'))sites();
})();
