/* MouFlencoder — module « Coréen » : sous-titres coréens déposés, contrôlés (synchro mesurée) puis intégrés aux films. */
(function(){
  'use strict';
  var $=function(s,r){return (r||document).querySelector(s)}, $$=function(s,r){return Array.prototype.slice.call((r||document).querySelectorAll(s))};
  function api(p,o){o=o||{};o.credentials='same-origin';if(!o.raw)o.headers={'Content-Type':'application/json'};return fetch(p,o).then(function(r){if(r.redirected||r.status===401){location.href='/login';throw new Error('connexion')}return r.json()})}
  function post(p,b){return api(p,{method:'POST',body:JSON.stringify(b||{})})}
  var esc=function(s){return String(s==null?'':s).replace(/&/g,'&amp;').replace(/</g,'&lt;').replace(/>/g,'&gt;').replace(/"/g,'&quot;')};
  var toast=function(t){window.MF_toast?MF_toast(t):alert(t)};
  var modal=function(t,p,yes,lbl){window.MF_modal?MF_modal(t,p,yes,lbl):(confirm(t+'\n\n'+p)&&yes())};
  var fmtDate=function(ts){if(!ts)return '';var d=new Date(ts*1000);return d.toLocaleDateString('fr-FR',{day:'numeric',month:'short'})+' '+d.toLocaleTimeString('fr-FR',{hour:'2-digit',minute:'2-digit'})};
  var fmtMin=function(s){s=Math.round(s||0);var h=Math.floor(s/3600),m=Math.floor(s%3600/60);return h?h+' h '+String(m).padStart(2,'0'):m+' min'};
  var ROOT=null, open_=false, timer=null, D={items:[]}, choix={}, rech={}, exOuv={}, dls={};
  var CSS='\
#v-ko .kodrop{border:2px dashed var(--line);border-radius:14px;padding:22px 16px;text-align:center;display:grid;gap:10px;justify-items:center;transition:border-color .15s,background .15s}\
#v-ko .kodrop.on{border-color:var(--accent);background:var(--accent-soft)}\
#v-ko .kodrop b{font-size:15px}\
#v-ko .kolist{display:grid;gap:12px;margin-top:16px}\
#v-ko .koitem{display:grid;gap:8px;min-width:0}\
#v-ko .kotop{display:flex;gap:10px;align-items:flex-start;justify-content:space-between;flex-wrap:wrap}\
#v-ko .kotop h3{font-size:15px;margin:0;overflow-wrap:anywhere;min-width:0;flex:1 1 240px}\
#v-ko .kofilm{font-size:13px;color:var(--fg2);overflow-wrap:anywhere}\
#v-ko .kolines{display:grid;gap:4px;font-size:13px;color:var(--fg2)}\
#v-ko .kolines div{overflow-wrap:anywhere}\
#v-ko .koavis{padding:10px 12px;border-radius:10px;background:var(--raised);font-size:13.5px;overflow-wrap:anywhere}\
#v-ko .koavis.ok{background:var(--ok-soft,var(--raised))}#v-ko .koavis.bad{background:var(--bad-soft)}#v-ko .koavis.warn{background:var(--warn-soft,var(--raised))}\
#v-ko .koacts{display:flex;gap:8px;flex-wrap:wrap}\
#v-ko .kochoix{display:grid;gap:6px;padding:10px;border:1px solid var(--line-soft);border-radius:10px}\
#v-ko .kochoix button.kc{text-align:left;justify-content:flex-start;white-space:normal;overflow-wrap:anywhere;width:100%}\
#v-ko .kochoix .krow{display:flex;gap:8px;flex-wrap:wrap}\
#v-ko .koex{display:grid;gap:10px}#v-ko .koexi{display:grid;grid-template-columns:minmax(0,260px) minmax(0,1fr);gap:12px;align-items:start;padding:10px;border:1px solid var(--line-soft);border-radius:10px}#v-ko .koexi img{width:100%;border-radius:8px;background:var(--raised);aspect-ratio:16/9;object-fit:cover}#v-ko .koexi dl{margin:0;display:grid;grid-template-columns:auto minmax(0,1fr);gap:3px 10px;font-size:13px}#v-ko .koexi dd.kor{font-family:"Noto Sans KR","Noto Sans CJK KR","Apple SD Gothic Neo","Malgun Gothic",NanumGothic,sans-serif}#v-ko .koexi dt{color:var(--fg3)}#v-ko .koexi dd{margin:0;overflow-wrap:anywhere}#v-ko .koexi .tc{font:600 13px var(--f-mono);grid-column:1/-1}@media (max-width:700px){#v-ko .koexi{grid-template-columns:minmax(0,1fr)}}#v-ko .kolien{display:grid;gap:4px;padding:10px 12px;border:1px solid var(--line-soft);border-radius:10px}#v-ko .kolien a{font-weight:600;overflow-wrap:anywhere}#v-ko .kolien .sub{font-size:12.5px}#v-ko .kogrid{display:grid;gap:8px;min-width:0;grid-template-columns:minmax(0,1fr)}#v-ko .kogrid>*{min-width:0;overflow-wrap:anywhere}#v-ko [data-kogo]{white-space:normal;text-align:center;justify-content:center}#v-ko #ko-fpan,#v-ko #ko-rech{min-width:0;overflow-wrap:anywhere}.kocles{display:grid;gap:10px;grid-template-columns:repeat(2,minmax(0,1fr))}.kocles label{display:grid;gap:4px;font-size:13px;min-width:0}.kocles input{width:100%;min-width:0}#v-ko details.kosites summary{cursor:pointer;font-weight:600;font-size:14px}#v-ko .kocompact{display:flex;gap:10px;align-items:center;justify-content:space-between;flex-wrap:wrap;font-size:13px;padding:8px 12px}#v-ko .kocompact b{overflow-wrap:anywhere;min-width:0;flex:1 1 200px;font-weight:500}#v-ko .kojournal{display:grid;gap:4px;font-size:13px}#v-ko .kosuivi{display:grid;gap:6px;padding:12px 14px;border-radius:12px;background:var(--raised);border:1px solid var(--line-soft);font-size:13.5px;overflow-wrap:anywhere}#v-ko .kores{padding:8px 10px;border-radius:8px;font-weight:600}#v-ko .kores.ok{background:var(--ok-soft,var(--raised));color:var(--ok,inherit)}#v-ko .kores.bad{background:var(--bad-soft)}#v-ko .kospin{display:inline-block;width:12px;height:12px;margin-right:7px;vertical-align:-1px;border:2px solid currentColor;border-right-color:transparent;border-radius:50%;animation:kospin .8s linear infinite}@keyframes kospin{to{transform:rotate(360deg)}}@media (prefers-reduced-motion:reduce){#v-ko .kospin{animation:none;border-right-color:currentColor;opacity:.6}}#v-ko .koitem{scroll-margin-top:96px}#v-ko .koitem.koflash{outline:2px solid var(--accent);outline-offset:2px;transition:outline-color .3s}@media (max-width:700px){.kocles{grid-template-columns:minmax(0,1fr)}}@media (max-width:700px){#v-ko .card{padding:14px}#v-ko .koacts .btn{flex:1 1 auto;justify-content:center}}\
';
  function build(){
    ROOT=$('#v-ko');if(!ROOT||ROOT.dataset.built)return;ROOT.dataset.built='1';
    ROOT.innerHTML='\
<div class="head"><div><h1>Sous-titres coréens</h1><p>Déposez un sous-titre coréen : le film est retrouvé, la synchro est mesurée contre une piste texte du film (et recalée si le décalage est net), puis vous décidez de l\'intégrer. Rien n\'est deviné : un doute, et rien n\'est intégré.</p></div></div>\
<div class="card" style="margin-top:16px"><div class="kodrop" id="ko-drop"><b>Déposez vos fichiers ici</b><span class="sub">.srt, .smi, .ass, .ssa, .zip ou .mkv de sous-titres · plusieurs à la fois si vous voulez</span>\
<label class="btn primary" style="cursor:pointer">Choisir des fichiers<input type="file" id="ko-file" multiple accept=".srt,.smi,.ass,.ssa,.zip,.mkv" hidden></label></div>\
<div style="display:flex;gap:10px;flex-wrap:wrap;align-items:center;margin-top:12px"><button class="btn sm" id="ko-scan">Chercher sur le NAS</button><span class="sub">les sous-titres coréens déjà posés à côté d\'un film, et ceux copiés dans MouFlencoder/Coreen-a-integrer</span></div></div>\
<div class="card" style="margin-top:16px"><h2 style="margin-top:0">Chercher un sous-titre en ligne</h2>\
<input class="search" type="search" id="ko-fq" placeholder="Nom du film (titre, année…)" style="width:100%" aria-label="Nom du film">\
<div class="kogrid" id="ko-fres" style="margin-top:8px"></div><div id="ko-fpan"></div><div id="ko-rech" class="kojournal" style="margin-top:10px"></div></div>\
<details class="card kosites" id="ko-sites" style="margin-top:16px"><summary>Sites de sous-titres : comptes et clés <span class="sub" id="ko-sites-etat"></span></summary><div id="ko-sites-corps" class="ko-sites-form" style="margin-top:12px"></div></details>\
<div id="ko-auto" class="kolist"></div><div id="ko-etat" class="sub" style="margin-top:14px"></div>\
<div class="kolist" id="ko-list"></div>';
    disposition();
    var dz=$('#ko-drop');
    ['dragenter','dragover'].forEach(function(ev){dz.addEventListener(ev,function(e){e.preventDefault();dz.classList.add('on')})});
    ['dragleave','drop'].forEach(function(ev){dz.addEventListener(ev,function(e){e.preventDefault();dz.classList.remove('on')})});
    dz.addEventListener('drop',function(e){if(e.dataTransfer&&e.dataTransfer.files.length)envoyer(e.dataTransfer.files)});
    $('#ko-file').addEventListener('change',function(){if(this.files.length)envoyer(this.files);this.value=''});
    ROOT.addEventListener('click',onClick);
    ROOT.addEventListener('toggle',function(e){var d=e.target;if(d.dataset&&d.dataset.kogrp!==undefined)ouvGroupe[d.dataset.kogrp]=d.open},true);
    ROOT.addEventListener('input',onInput);
    $('#ko-fq').addEventListener('input',function(){var q=this.value;clearTimeout(tq.f);tq.f=setTimeout(function(){if(q.trim().length<2){FR=[];rendF();return}
      api('/api/ko/search?q='+encodeURIComponent(q)).then(function(r){if($('#ko-fq').value===q){FR=r;rendF()}})},300)});
    sites();
  }
  // ---------------------------------------------------------------- recherche en ligne
  var FR=[], FP=null, SITES=null;
  function rendF(){var h='';FR.slice(0,8).forEach(function(c){h+='<button class="btn sm kc" style="text-align:left;justify-content:flex-start;white-space:normal;overflow-wrap:anywhere" data-kofp="'+esc(c.p)+'">'+esc(c.titre)+'</button>'});
    if(FR.length&&FR.length>8)h+='<span class="sub">'+FR.length+' résultats : précisez (ajoutez l\'année par exemple).</span>';$('#ko-fres').innerHTML=h}
  function rendP(){rendR();var el=$('#ko-fpan');if(!FP){el.innerHTML='';return}if(FP.charge){el.innerHTML='<div class="sub" style="margin-top:10px">Recherche du film (numéro IMDb, titre coréen)…</div>';return}
    var d=FP.d, h='<div class="kogrid" style="margin-top:12px"><div><b>'+esc(FP.titre)+'</b></div>';
    h+='<div class="sub">'+(d.titre_ko?'Titre coréen : <span lang="ko" style="font-family:\'Noto Sans KR\',NanumGothic,sans-serif">'+esc(d.titre_ko)+'</span> · ':'Titre coréen introuvable (recherche par le titre français) · ')+(d.ident.imdb?'IMDb '+esc(d.ident.imdb):'pas de numéro IMDb dans le .nfo : la recherche automatique ne peut pas viser ce film')+'</div>';
    var live=(D.recherches||[]).filter(function(r){return r.path===FP.p})[0];
    if(live&&(live.etat==='en_cours'||Date.now()/1000-(live.fini||live.ts)<3600))h+=suivi(live);
    else if(d.actifs.length&&d.ident.imdb)h+='<div class="koacts"><button class="btn sm primary" data-kogo="'+esc(FP.p)+'">Chercher automatiquement ('+esc(d.actifs.join(', '))+')</button></div><span class="sub">Les fichiers trouvés arrivent dans la liste ci-dessous et passent tous les contrôles. Dès qu\'un fichier est bon, les autres attendent en réserve.</span>';
    else if(!d.actifs.length)h+='<span class="sub">Recherche automatique : aucun site configuré (voir « Sites de sous-titres » ci-dessous).</span>';
    h+='<b style="font-size:13.5px;margin-top:6px">Sites sans recherche automatique</b><span class="sub">Le lien ouvre directement la page de résultats. Téléchargez le fichier, puis déposez-le en haut de cette page (.srt, .smi, .ass ou .zip tel quel).</span>';
    d.liens.forEach(function(l){h+='<div class="kolien"><a href="'+esc(l.url)+'" target="_blank" rel="noopener noreferrer">'+esc(l.site)+' ↗</a><span class="sub">'+esc(l.guide)+'</span></div>'});
    el.innerHTML=h+'</div>'}
  var ETATS={cherche:'recherche…','clé manquante':'pas de clé',trouvé:'trouvé',erreur:'erreur'};
  // suivi en direct d'une recherche, affiché là où l'on a cliqué : sites, puis analyse de chaque fichier, puis résultat
  function suivi(r){var j=r.journal||{}, h='<div class="kosuivi">';
    var sites=Object.keys(j).filter(function(k){return typeof j[k]==='object'});
    h+='<b>'+(r.etat==='en_cours'?'<span class="kospin"></span>Recherche en cours sur les sites…':'Recherche terminée')+'</b>';
    sites.forEach(function(k){var x=j[k];h+='<div>'+esc(k)+' : '+(x.etat==='cherche'?'<span class="kospin"></span>recherche…':x.etat==='trouvé'?(x.trouves||0)+' sous-titre'+((x.trouves||0)>1?'s':'')+' coréen'+((x.trouves||0)>1?'s':'')+(x.recus?', '+x.recus+' téléchargé'+(x.recus>1?'s':''):'')+(x.ecartes?', '+x.ecartes+' écarté'+(x.ecartes>1?'s':'')+' (doublon ou pas coréen)':''):esc(ETATS[x.etat]||x.etat))+(x.etape==='analyse'?' · <span class="kospin"></span>analyse':'')+(x.etat_suite?' · pas téléchargé (inutile)':'')+(x.erreur?' — '+esc(x.erreur):'')+'</div>'});
    if(r.etat==='erreur'&&j.erreur)h+='<div class="sub">'+esc(j.erreur)+'</div>';
    var g=(D.items||[]).filter(function(x){return x.groupe===r.id}).sort(function(a,b){return a.id-b.id});
    if(g.length){var bon=g.filter(function(x){return x.statut==='pret'||x.statut==='integration'||x.statut==='fait'})[0], cours=g.filter(function(x){return x.statut==='analyse'})[0];
      var faits=g.filter(function(x){return x.statut!=='a_analyser'&&x.statut!=='analyse'}).length;
      if(bon)h+='<div class="kores ok">✓ '+(bon.statut==='fait'?'Intégré au film':bon.statut==='integration'?'Intégration en cours':'Un sous-titre a passé tous les contrôles')+' : '+esc(bon.nom)+(bon.source?' ('+esc(bon.source.split(':')[0])+')':'')+'</div><div class="koacts"><button class="btn sm primary" data-kovoir="'+bon.id+'">Voir ce sous-titre</button></div>';
      else if(cours)h+='<div><span class="kospin"></span>Analyse '+(g.indexOf(cours)+1)+'/'+g.length+' : '+esc(cours.nom)+' <span class="sub">(lecture du film, quelques minutes)</span></div>';
      else if(g.some(function(x){return x.statut==='a_analyser'}))h+='<div><span class="kospin"></span>'+g.length+' fichier'+(g.length>1?'s':'')+' en attente d\'analyse'+(D.en_cours?' (une autre analyse se termine d\'abord)':'')+'</div>';
      else if(r.etat!=='en_cours')h+='<div class="kores bad">Aucun des '+g.length+' fichiers n\'a passé les contrôles : voir leurs détails dans la liste.</div>';
      if(!bon&&faits)h+='<div class="sub">'+faits+'/'+g.length+' analysé'+(faits>1?'s':'')+'</div>';}
    else if(r.etat==='rien')h+='<div class="kores bad">Aucun sous-titre coréen nouveau sur ces sites. Essayez les sites ci-dessous.</div>';
    if(r.etat!=='en_cours')h+='<div class="koacts"><button class="btn sm" data-kogo="'+esc(r.path)+'">Relancer la recherche</button></div>';
    return h+'</div>'}
  function rendR(){var el=$('#ko-rech');if(!el)return;var l=(D.recherches||[]).filter(function(r){return r.etat==='en_cours'||(Date.now()/1000-(r.fini||0))<1800});
    if(FP)l=l.filter(function(r){return r.path!==FP.p});    // déjà suivi en direct dans le panneau du film
    el.innerHTML=l.map(function(r){var j=r.journal||{}, parts=Object.keys(j).filter(function(k){return typeof j[k]==='object'}).map(function(k){var x=j[k];
      return esc(k)+' : '+(x.etat==='trouvé'?(x.trouves||0)+' trouvé'+((x.trouves||0)>1?'s':'')+(x.recus?', '+x.recus+' reçu'+(x.recus>1?'s':''):''):esc(ETATS[x.etat]||x.etat))+(x.erreur?' ('+esc(x.erreur)+')':'')});
      return '<div><b>'+esc(r.film)+'</b> — '+(r.etat==='en_cours'?'recherche en cours':r.etat==='rien'?'aucun sous-titre coréen nouveau':r.etat==='erreur'?'erreur'+(j.erreur?' : '+esc(j.erreur):''):'terminé')+(parts.length?' · '+parts.join(' · '):'')+'</div>'}).join('')}
  var AIDE={opensubtitles:'Créez un compte gratuit sur opensubtitles.com, puis dans votre profil « API consumers », créez une application nommée <b>MouFlencoder</b> : la clé s\'affiche. Identifiant et mot de passe : ceux du compte (environ 10 à 20 téléchargements par jour).',
    subdl:'Créez un compte sur subdl.com ; la clé API est dans votre espace (panel, « API »).',subsource:'Créez un compte sur subsource.net ; la clé se génère depuis votre profil (rubrique API).'};
  var NOMS={opensubtitles:'OpenSubtitles',subdl:'SubDL',subsource:'SubSource'};
  function sites(){api('/api/ko/sites').then(function(r){SITES=r;var c=r.cles, par={};Object.keys(c).forEach(function(n){(par[c[n].site]=par[c[n].site]||[]).push(n)});
    var se=$('#ko-sites-etat');if(se)se.textContent=r.actifs.length?'· actifs : '+r.actifs.join(', '):'· aucun site configuré';
    var h='<span class="sub">Les clés restent sur le serveur (fichier protégé) ; laissez un champ vide pour garder la valeur actuelle.</span>';
    Object.keys(par).forEach(function(site){h+='<div style="margin-top:12px"><b>'+NOMS[site]+'</b><div class="sub" style="margin:2px 0 6px">'+AIDE[site]+'</div><div class="kocles">';
      par[site].forEach(function(n){var x=c[n];h+='<label>'+esc(x.libelle)+(x.ok?' <span class="sub">('+esc(x.indice)+')</span>':'')+'<input class="search" type="'+(/PASSWORD/.test(n)?'password':'text')+'" autocomplete="off" spellcheck="false" data-kocle="'+n+'" placeholder="'+(x.ok?'déjà enregistré':'à renseigner')+'"></label>'});
      h+='</div></div>'});
    h+='<div class="koacts" style="margin-top:12px;display:flex;gap:8px;flex-wrap:wrap;align-items:center"><button class="btn sm primary" data-kosave="1">Enregistrer et tester</button><span class="sub" data-komsg="1"></span></div>';
    $$('.ko-sites-form').forEach(function(el){el.innerHTML=h});if(FP&&FP.d){FP.d.actifs=r.actifs;rendP()}}).catch(function(){})}
  function envoyer(files){var fd=new FormData();Array.prototype.forEach.call(files,function(f){fd.append('f',f)});
    toast('Envoi de '+files.length+' fichier'+(files.length>1?'s':'')+'…');
    api('/api/ko/upload',{method:'POST',body:fd,raw:true}).then(function(r){var err=(r.items||[]).filter(function(x){return x.erreur});
      if(err.length)toast(err.map(function(x){return x.nom+' : '+x.erreur}).join(' · '));else toast('Reçu : analyse en cours');refresh()}).catch(function(){toast('Envoi impossible')})}
  var ST={choisir:['Film à choisir','warn'],a_analyser:['En attente d\'analyse','wait'],analyse:['Analyse en cours…','run'],refuse:['Refusé','bad'],
    integration:['Intégration','run'],fait:['Intégré','ok'],erreur:['Erreur','bad'],reserve:['En réserve','mute']};
  var AVIS={integrer:['Prêt à intégrer','ok'],remplacer:['Mieux que la piste en place','ok'],inutile:['Déjà présent et bon','mute']};
  function etat(x){if(x.statut==='pret'){var a=AVIS[(x.analyse||{}).avis]||['Prêt','ok'];return a}
    if(x.statut==='integration')return [x.file==='running'?'Intégration en cours':'Intégration : en file','run'];return ST[x.statut]||[x.statut,'mute']}
  function maj(s){s=String(s||'');return s.charAt(0).toUpperCase()+s.slice(1)}
  function analyseHtml(a){if(!a)return '';var h='<div class="kolines">';
    if(a.reference)h+='<div>Référence de synchro : piste « '+esc(a.reference)+' » du film</div>';
    if(a.repliques)h+='<div>'+a.repliques+' répliques'+(a.couverture!=null?' · couvre '+Math.round(a.couverture*100)+' % du film':'')+(a.duree_film?' · film de '+fmtMin(a.duree_film):'')+'</div>';
    if(a.synchro&&a.synchro.verdict!=='DOUTEUX')h+='<div>'+esc(maj(a.synchro.phrase))+'</div>';   // douteuse : dite une seule fois, dans l\'avis
    if(a.contenu&&a.contenu.verdict==='OK')h+='<div>'+esc(maj(a.contenu.phrase))+'</div>';
    (a.anciennes||[]).forEach(function(o){h+='<div>Déjà dans le film : « '+esc(o.nom||'Coréen')+' » ('+esc(o.codec)+', '+o.repliques+' répliques) — '+esc(o.phrase||'')+'</div>'});
    return h+'</div>'}
  function avisHtml(x){var a=x.analyse;
    if(x.statut==='refuse')return '<div class="koavis bad">'+esc(maj(a&&a.phrase?a.phrase:(x.detail||'refusé')))+(/rien n.est intégré/.test((a&&a.phrase)||'')?'':'. Rien n\'est intégré.')+'</div>';
    if(x.statut==='erreur')return '<div class="koavis bad">'+esc(x.detail||'erreur')+'</div>';
    if(x.statut==='fait')return '<div class="koavis ok">'+esc(x.detail||'intégré')+(x.fini?' · '+fmtDate(x.fini):'')+'</div>';
    if(x.statut==='integration')return '<div class="koavis">'+(x.file==='running'?'Remux en cours : la piste coréenne est ajoutée, sans réencodage.':'En tête de la file d\'attente : le remux ajoutera la piste coréenne, sans réencodage.'+(D.file?' ('+esc(D.file)+')':''))+'</div>';
    if(x.statut!=='pret'||!a)return '';
    if(a.avis==='integrer')return '<div class="koavis ok">Ce sous-titre correspond au film'+(a.verdict==='RECALE'?' une fois recalé (correction appliquée à l\'intégration)':'')+'. Il peut être intégré.</div>';
    if(a.avis==='remplacer')return '<div class="koavis ok">Le film a déjà une piste coréenne, mais celle-ci est meilleure : remplacement conseillé.</div>';
    if(a.avis==='inutile')return '<div class="koavis">Le film a déjà une piste coréenne bonne et aussi complète : pas besoin de la remplacer.</div>';
    return ''}
  function actions(x){var a=x.analyse||{}, b=[];
    var envoi=a.avis==='integrer'?'koint':'korep', libEnvoi=envoi==='korep'?'Envoyer à l\'encodeur (remplacer)…':'Envoyer à l\'encodeur…';
    if(x.statut==='pret'){
      if(!x.pose)b.push('<button class="btn sm primary" data-kopose="'+x.id+'">Poser à côté du film…</button>');
      else{b.push('<button class="btn sm primary" data-'+envoi+'="'+x.id+'">'+libEnvoi+'</button>');b.push('<button class="btn sm" data-kodepose="'+x.id+'">Retirer du film</button>');}}
    if(x.statut==='refuse'&&a.doute){
      if(!x.pose)b.push('<button class="btn sm" data-kopose="'+x.id+'">Ça correspond : poser à côté du film…</button>');
      else{b.push('<button class="btn sm" data-koforce="'+x.id+'">Ça correspond : envoyer à l\'encodeur…</button>');b.push('<button class="btn sm" data-kodepose="'+x.id+'">Retirer du film</button>');}}
    if(x.statut!=='integration'&&x.statut!=='analyse'&&x.statut!=='fait'){
      if(x.film&&x.statut!=='choisir')b.push('<button class="btn sm" data-kochg="'+x.id+'">Autre film</button>');
      if(x.film&&(x.statut==='pret'||x.statut==='refuse'||x.statut==='erreur'))b.push('<button class="btn sm" data-koana="'+x.id+'">Réanalyser</button>');}
    if(x.statut!=='integration'&&x.statut!=='analyse')b.push('<button class="btn sm" data-kooub="'+x.id+'">Retirer de la liste</button>');
    var avecDelai=x.statut==='pret'||(x.statut==='refuse'&&!!a.doute);
    return (avecDelai?dlHtml(x):'')+(b.length?'<div class="koacts">'+b.join('')+'</div>':'')}
  function dlHtml(x){return '<div class="krow"><label class="sub" for="kodl-'+x.id+'">Décalage trouvé dans Emby (ms)</label>'+'<input id="kodl-'+x.id+'" class="search" type="number" step="50" inputmode="numeric" data-kodl="'+x.id+'" value="'+(dls[x.id]!=null?dls[x.id]:(x.delai||0))+'"></div>'}
  document.addEventListener('input',function(e){var t=e.target;if(t&&t.dataset&&t.dataset.kodl!=null)dls[t.dataset.kodl]=t.value});
  var tc=function(s){s=Math.max(0,s||0);var h=Math.floor(s/3600),m=Math.floor(s%3600/60),r=(s%60).toFixed(1);return (h?h+':'+String(m).padStart(2,'0'):m)+':'+r.padStart(4,'0')};
  function exemplesHtml(x){var a=x.analyse;if(!a||!(a.exemples||[]).length)return '';
    var ouvert=a.doute||exOuv[x.id];
    if(!ouvert)return '<div class="koacts"><button class="btn sm" data-koex="'+x.id+'">Voir des exemples (image, français, coréen traduit)</button></div>';
    var h='<div class="koex"><b style="font-size:13.5px">'+(a.doute?'À vous de juger : ces répliques correspondent-elles ?':'Exemples répartis sur le film')+'</b><span class="sub">La traduction du coréen est automatique et approximative : il suffit qu\'elle dise à peu près la même chose que la réplique du film.</span>';
    a.exemples.forEach(function(e,k){h+='<div class="koexi"><img loading="lazy" alt="Image du film à '+tc(e.t)+'" src="/api/ko/image/'+x.id+'/'+k+'?v='+(x.fini||0)+'"><dl><span class="tc">'+tc(e.t)+'</span>'+
      (e.fr?'<dt>Français</dt><dd>'+esc(e.fr)+'</dd>':'')+(e.en?'<dt>Anglais</dt><dd>'+esc(e.en)+'</dd>':'')+(!e.fr&&!e.en?'<dt>Film</dt><dd class="sub">aucune réplique à ce moment</dd>':'')+
      '<dt>Coréen</dt><dd class="kor" lang="ko">'+esc(e.ko)+'</dd><dt>Traduction</dt><dd>'+esc(e.trad||'—')+'</dd></dl></div>'});
    if(!a.doute)h+='<div class="koacts"><button class="btn sm" data-koexf="'+x.id+'">Masquer les exemples</button></div>';
    return h+'</div>'}
  function choixHtml(x){if(!(x.statut==='choisir'||choix[x.id]))return '';
    var h='<div class="kochoix"><b style="font-size:13px">Pour quel film ?</b>';
    (x.candidats||[]).forEach(function(c){h+='<button class="btn sm kc" data-kopick="'+x.id+'" data-path="'+esc(c.p)+'">'+esc(c.titre)+'</button>'});
    if(!(x.candidats||[]).length)h+='<span class="sub">Aucun film trouvé d\'après le nom du fichier : cherchez-le.</span>';
    h+='<input class="search" type="search" data-koq="'+x.id+'" placeholder="Rechercher un film (titre, année…)" value="'+esc((rech[x.id]||{}).q||'')+'">';
    ((rech[x.id]||{}).r||[]).forEach(function(c){h+='<button class="btn sm kc" data-kopick="'+x.id+'" data-path="'+esc(c.p)+'">'+esc(c.titre)+'</button>'});
    if(choix[x.id])h+='<div class="krow"><button class="btn sm" data-koannul="'+x.id+'">Annuler</button></div>';
    return h+'</div>'}
  var FILTRE='tous', ouvGroupe={}, NOM_GROUPE=['À traiter','En cours','Terminés','En réserve'];
  function disposition(){
    var depot=$('#ko-drop').parentNode, recherche=$('#ko-fq').parentNode, sites=$('#ko-sites');
    var bar=document.createElement('div');bar.id='ko-bar';bar.className='kobar';
    var aj=document.createElement('details');aj.id='ko-ajout';aj.className='card kopanel';aj.style.marginTop='16px';
    aj.innerHTML='<summary>Ajouter un sous-titre <span class="sub">dépôt de fichiers, recherche en ligne, NAS</span></summary>';
    ROOT.insertBefore(bar,depot);ROOT.insertBefore(aj,depot);
    aj.appendChild(depot);aj.appendChild(recherche);depot.style.marginTop='12px';recherche.style.marginTop='12px';
    ROOT.appendChild(sites);
    var st=document.createElement('style');st.textContent='#v-ko .kobar{display:flex;gap:8px;flex-wrap:wrap;margin-top:12px}#v-ko .kopanel>summary{cursor:pointer;font-weight:600}#v-ko details.kogrp{margin-top:14px}#v-ko details.kogrp>summary{cursor:pointer;font-weight:600;padding:4px 0}#v-ko .kogrpc{display:grid;gap:12px;margin-top:10px}';document.head.appendChild(st);
  }
  function groupe(x){return x.statut==='reserve'?3:x.statut==='fait'?2:(x.statut==='integration'||x.statut==='analyse'||x.statut==='a_analyser')?1:0}
  function ordonne(l){return l.filter(function(x){return FILTRE==='tous'||groupe(x)===+FILTRE}).sort(function(a,b){return groupe(a)-groupe(b)})}
  function groupes(rendus,ordre){var h='',g=-1,n=[0,0,0,0];ordre.forEach(function(x){n[groupe(x)]++});
    rendus.forEach(function(r,i){var k=groupe(ordre[i]);
      if(k!==g){if(g>=0)h+='</div></details>';g=k;var ouv=ouvGroupe[k]!==undefined?ouvGroupe[k]:k<2;
        h+='<details class="kogrp" data-kogrp="'+k+'"'+(ouv||FILTRE!=='tous'?' open':'')+'><summary>'+NOM_GROUPE[k]+' <span class="sub">· '+n[k]+'</span></summary><div class="kogrpc">'}
      h+=r});
    if(g>=0)h+='</div></details>';return h}
  function rendBarre(l){var n=[0,0,0,0];l.forEach(function(x){n[groupe(x)]++});
    var b=[['tous','Tous',l.length]].concat(NOM_GROUPE.map(function(nm,k){return [String(k),nm,n[k]]}));
    $('#ko-bar').innerHTML=b.map(function(c){return '<button class="btn sm'+(FILTRE===c[0]?' primary':'')+'" data-kofiltre="'+c[0]+'">'+c[1]+' · '+c[2]+'</button>'}).join('')}
  function render(){if(!ROOT)return;var l=D.items||[];
    var n=l.filter(function(x){return x.statut==='a_analyser'||x.statut==='analyse'}).length;
    $('#ko-etat').textContent=l.length?(l.length+' fichier'+(l.length>1?'s':'')+(n?' · '+n+' à analyser (une lecture complète du film, quelques minutes chacun)':'')):'';
    rendBarre(l);
    var foc=document.activeElement, fq=foc&&foc.dataset?foc.dataset.koq:null, pos=fq?foc.selectionStart:0;
    var bonG={};l.forEach(function(x){if(x.groupe&&(x.statut==='pret'||x.statut==='integration'||x.statut==='fait'))bonG[x.groupe]=1});
    var ordre=ordonne(l);
    $('#ko-list').innerHTML=ordre.length?groupes(ordre.map(function(x){var e=etat(x);
      if(x.groupe&&bonG[x.groupe]&&(x.statut==='reserve'||x.statut==='refuse')&&!exOuv['c'+x.id])
        return '<div class="card kocompact"><b>'+esc(x.nom)+' <span class="sub">· '+esc((x.source||'').split(':')[0])+' · '+(x.statut==='reserve'?'pas analysé : un autre fichier a déjà passé les contrôles':'refusé')+'</span></b><span class="koacts">'+
          (x.statut==='reserve'?'<button class="btn sm" data-koreserve="'+x.id+'">Analyser quand même</button>':'<button class="btn sm" data-kodet="'+x.id+'">Détails</button>')+'<button class="btn sm" data-kooub="'+x.id+'">Retirer</button></span></div>';
      if(x.statut==='reserve')return '<div class="card kocompact"><b>'+esc(x.nom)+' <span class="sub">· '+esc((x.source||'').split(':')[0])+' · en réserve</span></b><span class="koacts"><button class="btn sm" data-koreserve="'+x.id+'">Analyser</button><button class="btn sm" data-kooub="'+x.id+'">Retirer</button></span></div>';
      return '<div class="card koitem" id="ko-item-'+x.id+'"><div class="kotop"><h3>'+esc(x.nom)+'</h3><span class="tag '+e[1]+'">'+esc(e[0])+'</span></div>'+
        (x.film_nom?'<div class="kofilm">Film : '+esc(x.film_nom)+(x.origine==='nas'?' · trouvé à côté du film sur le NAS':'')+(x.source?' · trouvé sur '+esc(x.source.split(':')[0]):'')+'</div>':'')+
        (x.statut==='pret'||x.statut==='refuse'||x.statut==='fait'?analyseHtml(x.analyse):'')+avisHtml(x)+(x.statut==='pret'||x.statut==='refuse'?exemplesHtml(x):'')+choixHtml(x)+actions(x)+'</div>'}),ordre):
      '<div class="card sub">Aucun sous-titre pour l\'instant. Déposez un fichier ci-dessus, ou cherchez ceux qui attendent déjà sur le NAS.</div>';
    if(fq){var i=$('#ko-list [data-koq="'+fq+'"]');if(i){i.focus();try{i.setSelectionRange(pos,pos)}catch(e){}}}}
  // vérification automatique : films retenus en attente de décision (en haut), et vérification en cours
  function rendA(){var el=$('#ko-auto');if(!el)return;var l=D.auto||[], h='';
    l.filter(function(a){return a.etat==='attente'}).forEach(function(a){
      h+='<div class="card koitem koattente"><div class="kotop"><h3>'+esc(a.film)+'</h3><span class="tag bad">À décider</span></div>'+
        '<div class="koavis bad">Film retenu : ni encodage ni remux tant que vous n\'avez pas décidé. '+esc(a.detail||'')+'</div>'+
        '<div class="koacts">'+(a.kid?'<button class="btn sm" data-kovoir="'+a.kid+'">Voir les sous-titres trouvés</button>':'')+
        '<button class="btn sm primary" data-koalib="'+esc(a.path)+'">Continuer sans coréen</button><button class="btn sm" data-koarel="'+esc(a.path)+'">Chercher à nouveau</button></div>'+
        '<span class="sub">Si un des sous-titres trouvés vous convient (voir ses exemples), « Ça correspond : intégrer quand même » sur sa carte : le film repart avec.</span></div>'});
    var c=l.filter(function(a){return a.etat==='cherche'})[0];
    if(c)h+='<div class="card kosuivi"><b><span class="kospin"></span>Coréen automatique : vérification de '+esc(c.film)+'</b><span class="sub">'+esc(c.detail||'')+' · le film passe dès que c\'est fini, l\'encodeur traite les autres fichiers en attendant</span></div>';
    el.innerHTML=h;el.style.marginTop=h?'16px':'0'}
  function refresh(){if(window.MFPGS&&ROOT){if(!$('#pgs-zone')){var z=document.createElement('div');z.id='pgs-zone';var hd=ROOT.querySelector('.head');hd.parentNode.insertBefore(z,hd.nextSibling)}MFPGS.refresh()}   // 05/12 : films aux sous-titres en image (pgs.js)
    return api('/api/ko/list').then(function(d){D=d;render();rendR();rendA();if(FP&&FP.d)rendP()}).catch(function(){})}
  var tq={};
  function onInput(e){var i=e.target;if(!i.dataset||!i.dataset.koq)return;var id=i.dataset.koq, q=i.value;rech[id]={q:q,r:(rech[id]||{}).r||[]};clearTimeout(tq[id]);
    tq[id]=setTimeout(function(){if(q.trim().length<2){rech[id].r=[];render();return}api('/api/ko/search?q='+encodeURIComponent(q)).then(function(r){if((rech[id]||{}).q===q){rech[id].r=r;render()}})},300)}
  function trouve(id){return (D.items||[]).filter(function(x){return String(x.id)===String(id)})[0]}
  function onClick(e){var t=e.target, b;
    if((b=t.closest('[data-kofiltre]'))){FILTRE=b.dataset.kofiltre;render();return}
    if((b=t.closest('[data-kofp]'))){var pth=b.dataset.kofp;FP={p:pth,titre:b.textContent,charge:1};FR=[];rendF();rendP();
      api('/api/ko/liens?path='+encodeURIComponent(pth)).then(function(d){if(!FP||FP.p!==pth)return;if(d.error){toast(d.error);FP=null;rendP();return}FP.charge=0;FP.d=d;rendP()});return}
    if((b=t.closest('[data-kogo]'))){b.disabled=true;b.innerHTML='<span class="kospin"></span>Lancement…';post('/api/ko/chercher',{path:b.dataset.kogo}).then(function(r){if(r.error){toast(r.error);b.disabled=false;rendP();return}refresh()});return}
    if((b=t.closest('[data-kovoir]'))){var c=document.getElementById('ko-item-'+b.dataset.kovoir);if(c){c.scrollIntoView({behavior:'smooth',block:'start'});c.classList.add('koflash');setTimeout(function(){c.classList.remove('koflash')},1600)}return}
    if((b=t.closest('[data-koalib]'))){var pl=b.dataset.koalib;modal('Continuer sans coréen ?','Le film reprend sa place dans la file et sera traité sans sous-titre coréen. Les fichiers trouvés restent dans la liste.',function(){post('/api/ko/auto/liberer',{path:pl}).then(function(r){toast(r.error||'Le film reprend sa place dans la file');refresh()})},'Continuer');return}
    if((b=t.closest('[data-koarel]'))){post('/api/ko/auto/relancer',{path:b.dataset.koarel}).then(function(r){toast(r.error||'Nouvelle vérification dans quelques secondes');refresh()});return}
    if((b=t.closest('[data-koreserve]'))){post('/api/ko/reserve',{id:+b.dataset.koreserve}).then(refresh);return}
    if((b=t.closest('[data-kodet]'))){exOuv['c'+b.dataset.kodet]=1;render();return}
    if((b=t.closest('#ko-scan'))){b.disabled=true;toast('Recherche sur le NAS…');post('/api/ko/scan').then(function(r){b.disabled=false;toast(r.n?r.n+' sous-titre'+(r.n>1?'s':'')+' trouvé'+(r.n>1?'s':''):'Rien de nouveau sur le NAS');refresh()}).catch(function(){b.disabled=false});return}
    if((b=t.closest('[data-kopick]'))){var id=b.dataset.kopick;post('/api/ko/film',{id:+id,path:b.dataset.path}).then(function(r){if(r.error){toast(r.error);return}delete choix[id];delete rech[id];refresh()});return}
    if((b=t.closest('[data-koex]'))){exOuv[b.dataset.koex]=1;render();return}
    if((b=t.closest('[data-koexf]'))){delete exOuv[b.dataset.koexf];render();return}
    if((b=t.closest('[data-kopose]'))){var xp=trouve(b.dataset.kopose);if(!xp)return;var dp=parseInt(dls[xp.id]||'0',10)||0;
      post('/api/ko/poser',{id:xp.id,confirm:true,forcer:xp.statut==='refuse',delai:dp}).then(function(r){toast(r.error||r.msg);refresh()});return}
    if((b=t.closest('[data-kodepose]'))){var xd=trouve(b.dataset.kodepose);if(!xd)return;
      modal('Retirer le sous-titre posé ?','Le fichier posé à côté du film est mis à l\'abri dans MouFlencoder/Coreen-a-verifier : rien n\'est supprimé.',
        function(){post('/api/ko/deposer',{id:xd.id,confirm:true}).then(function(r){toast(r.error||r.msg);refresh()})},'Retirer');return}
    if((b=t.closest('[data-koforce]'))){var xf=trouve(b.dataset.koforce);if(!xf)return;
      modal('Intégrer malgré le doute ?','Film : '+xf.film_nom+'. Vous confirmez, après avoir regardé les exemples, que les répliques coréennes correspondent au film. La piste est ajoutée telle que montrée dans les exemples (recalage compris), sans réencodage ; le doute et votre confirmation sont notés dans le journal.',
        function(){post('/api/ko/integrer',{id:xf.id,forcer:true,delai:parseInt(dls[xf.id]||'0',10)||0,remplacer:!!((xf.analyse||{}).anciennes||[]).length,confirm:true}).then(function(r){toast(r.error||r.msg);refresh()})},'Intégrer quand même');return}
    if((b=t.closest('[data-kochg]'))){choix[b.dataset.kochg]=1;render();return}
    if((b=t.closest('[data-koannul]'))){delete choix[b.dataset.koannul];delete rech[b.dataset.koannul];render();return}
    if((b=t.closest('[data-koana]'))){post('/api/ko/reanalyser',{id:+b.dataset.koana}).then(refresh);return}
    if((b=t.closest('[data-kooub]'))){var x0=trouve(b.dataset.kooub);modal('Retirer de la liste ?',(x0&&x0.origine==='nas'?'Le fichier reste à côté du film sur le NAS.':'La copie déposée est supprimée ; rien ne change dans le film.'),function(){post('/api/ko/oublier',{id:+b.dataset.kooub}).then(function(r){if(r.error)toast(r.error);refresh()})},'Retirer');return}
    if((b=t.closest('[data-koint]'))||(b=t.closest('[data-korep]'))){var rep=!!b.dataset.korep, x=trouve(b.dataset.koint||b.dataset.korep);if(!x)return;var a=x.analyse||{};
      var dl=parseInt(dls[x.id]||'0',10)||0;
      modal(rep?'Remplacer la piste coréenne ?':'Intégrer ce sous-titre ?',
        'Film : '+x.film_nom+'. '+(a.verdict==='RECALE'?'Le recalage mesuré est appliqué. ':'')+'Le film passe en tête de la file : un remux ajoute la piste « Coréen (ASS) », jamais par défaut, sans réencodage, avec les contrôles habituels'+(rep?' ; l\'ancienne piste coréenne est retirée seulement si la nouvelle est validée':'')+'.',
        function(){post('/api/ko/integrer',{id:x.id,remplacer:rep,confirm:true,delai:dl}).then(function(r){toast(r.error||r.msg);refresh()})},rep?'Remplacer':'Intégrer');return}
  }
  // enregistrement des clés : même formulaire dans l'onglet Coréen et dans Réglages > Accès et clés
  document.addEventListener('click',function(e){var b=e.target.closest('[data-kosave]');if(!b)return;var box=b.closest('.ko-sites-form'), o={};
    box.querySelectorAll('[data-kocle]').forEach(function(i){if(i.value.trim())o[i.dataset.kocle]=i.value.trim()});
    var msg=box.querySelector('[data-komsg]');b.disabled=true;msg.textContent='Enregistrement et test…';
    post('/api/ko/sites',o).then(function(r){b.disabled=false;if(r.error){msg.textContent=r.error;return}var t2=Object.keys(r.tests||{}).map(function(k){return k+' '+r.tests[k]});
      var txt=t2.length?t2.join(' · '):'Enregistré (aucun site complet à tester).';sites();setTimeout(function(){$$('.ko-sites-form [data-komsg]').forEach(function(m){m.textContent=txt})},400)}).catch(function(){b.disabled=false;msg.textContent='Erreur réseau'})});
  (function(){var st=document.createElement('style');st.textContent=CSS;document.head.appendChild(st)})();   // dès le chargement : le formulaire des clés sert aussi dans Réglages
  window.MFKO={sitesForm:sites,open:function(){build();if(!open_){open_=true;refresh();clearInterval(timer);timer=setInterval(function(){if(!document.hidden)refresh()},3000)}},
    close:function(){open_=false;clearInterval(timer)}};
  var sec=document.getElementById('v-ko');if(sec&&!sec.hidden)window.MFKO.open();
  if(document.querySelector('#v-settings .ko-sites-form'))sites();   // Réglages > Accès et clés
})();
