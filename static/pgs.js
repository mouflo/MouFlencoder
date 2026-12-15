/* MouFlencoder — « Sous-titres en image » (05/12) : films dont les sous-titres français / anglais n'existent qu'en PGS.
   MouFlencoder cherche tout seul les SRT, les cale sur les temps des PGS, les pose à côté du film (Film.fr.srt, Film.en.srt,
   Film.fr.forced.srt) ; l'utilisateur affine le délai à l'œil dans Emby, reporte la valeur ici et valide : le remux les intègre.
   Affiché en haut de l'onglet Coréen (#pgs-zone), rafraîchi avec lui. */
(function(){
  'use strict';
  var $=function(s,r){return (r||document).querySelector(s)};
  function api(p,o){o=o||{};o.credentials='same-origin';o.headers={'Content-Type':'application/json'};return fetch(p,o).then(function(r){return r.json().catch(function(){return {error:'réponse illisible'}})})}
  function post(p,b){return api(p,{method:'POST',body:JSON.stringify(b||{})})}
  var esc=function(s){return String(s==null?'':s).replace(/&/g,'&amp;').replace(/</g,'&lt;').replace(/>/g,'&gt;').replace(/"/g,'&quot;')};
  var toast=function(t){window.MF_toast?MF_toast(t):alert(t)};
  var modal=function(t,p,yes,lbl){window.MF_modal?MF_modal(t,p,yes,lbl):(confirm(t+'\n\n'+p)&&yes())};
  var LIB={fr_complet:'Français complet',en_complet:'Anglais complet',fr_force:'Français forcé'};
  var D=null, vu='', ouvert={rien:false}, saisie={};
  var CSS='\
#pgs-zone .pgsfilm{display:grid;gap:10px;min-width:0}\
#pgs-zone .pgsbes{display:grid;gap:8px;padding:10px 12px;border:1px solid var(--line-soft);border-radius:10px;min-width:0}\
#pgs-zone .pgsbes h4{margin:0;font-size:14px}\
#pgs-zone .pgsbes .sub{overflow-wrap:anywhere}\
#pgs-zone .pgsex{display:grid;grid-template-columns:repeat(auto-fill,minmax(220px,1fr));gap:10px}\
#pgs-zone .pgsex figure{margin:0;display:grid;gap:4px;min-width:0}\
#pgs-zone .pgsex img{width:100%;border-radius:8px;background:var(--raised);aspect-ratio:16/9;object-fit:cover}\
#pgs-zone .pgsex figcaption{font-size:13px;overflow-wrap:anywhere}\
#pgs-zone .pgsval{display:flex;gap:8px;flex-wrap:wrap;align-items:center}\
#pgs-zone .pgsval input{width:110px}\
#pgs-zone .pgsliste{display:grid;gap:6px;margin-top:8px}\
#pgs-zone .pgsliste div{font-size:13px;overflow-wrap:anywhere}\
';
  function compte(c,k){return (D&&D.compte&&D.compte[k])||0}
  function besoin(f,cle,v){
    var h='<div class="pgsbes"><h4>'+esc(LIB[cle]||cle)+'</h4>';
    if(!v||!v.fichier)return h+'<div class="sub">Pas trouvé'+(v&&v.essais&&v.essais.length?' ('+v.essais.length+' essai'+(v.essais.length>1?'s':'')+')':'')+' : la piste en image reste en place.</div></div>';
    h+='<div class="sub">Posé à côté du film : <b>'+esc(v.fichier)+'</b><br>Source : '+esc(v.source||'')+' · '+(v.repliques||0)+' répliques<br>Synchro : '+esc(v.phrase||'')+'</div>';
    if(v.exemples&&v.exemples.length){h+='<div class="pgsex">';v.exemples.forEach(function(e,i){
      h+='<figure><img loading="lazy" alt="Image du film avec le sous-titre en image" src="/api/pgs/image?path='+encodeURIComponent(f.path)+'&cle='+cle+'&i='+i+'"><figcaption><span class="sub">SRT au même moment :</span> '+esc(e.texte)+'</figcaption></figure>'});h+='</div>'}
    return h+'</div>'}
  function carte(f){
    var r=f.resultat||{}, cles=(f.besoins||[]).map(function(b){return b.lang+'_'+b.genre}), n=cles.filter(function(c){return r[c]&&r[c].fichier}).length;
    var h='<div class="card koitem pgsfilm"><div class="kotop"><h3>'+esc(f.titre)+'</h3><span class="tag warn">À valider</span></div>';
    h+='<div class="koavis">'+n+' sous-titre'+(n>1?'s':'')+' posé'+(n>1?'s':'')+' à côté du film, déjà calé'+(n>1?'s':'')+' sur les sous-titres en image. Dans Emby, choisis le sous-titre marqué « SRT » (externe) pour affiner le délai à l\'œil, puis reporte la valeur ici.</div>';
    cles.forEach(function(c){h+=besoin(f,c,r[c])});
    var v=saisie[f.path]!=null?saisie[f.path]:'';
    h+='<div class="pgsval"><label class="sub" for="pgsms-'+esc(btoa(unescape(encodeURIComponent(f.path))).slice(-12))+'">Décalage trouvé dans Emby (ms)</label><input class="search" type="number" step="50" inputmode="numeric" data-pgsms="'+esc(f.path)+'" id="pgsms-'+esc(btoa(unescape(encodeURIComponent(f.path))).slice(-12))+'" value="'+esc(v)+'" placeholder="0"></div>';
    h+='<div class="koacts"><button class="btn primary sm" data-pgsval="'+esc(f.path)+'">Valider et intégrer</button><button class="btn sm" data-pgsrel="'+esc(f.path)+'">Chercher à nouveau</button><button class="btn sm" data-pgsign="'+esc(f.path)+'">Ignorer ce film</button></div>';
    return h+'</div>'}
  function render(){var z=$('#pgs-zone');if(!z||!D)return;
    var k=JSON.stringify(D)+JSON.stringify(ouvert);if(k===vu)return;vu=k;
    var prets=D.films.filter(function(f){return f.etat==='pret'}), valides=D.films.filter(function(f){return f.etat==='valide'}), rien=D.films.filter(function(f){return f.etat==='rien'}), faits=D.films.filter(function(f){return f.etat==='fait'});
    var h='<div class="card" style="margin-top:16px"><h2 style="margin-top:0">Films aux sous-titres en image</h2><p class="sub" style="margin:-4px 0 10px">Films dont les sous-titres français ou anglais n\'existent qu\'en image (PGS). MouFlencoder cherche tout seul les SRT français, anglais et forcés, les cale sur les sous-titres en image du film et les pose à côté : tu valides ici, l\'harmonisation les intègre.</p>';
    h+='<p style="margin:0 0 8px"><b>'+prets.length+'</b> à valider · '+compte(0,'a_chercher')+' à chercher · '+compte(0,'valide')+' en intégration · '+compte(0,'fait')+' intégrés · '+compte(0,'rien')+' sans résultat'+(compte(0,'ignore')?' · '+compte(0,'ignore')+' ignorés':'')+'</p>';
    if(D.etape)h+='<p class="sub" style="margin:0 0 8px"><span class="fzspin"></span> '+esc(D.film?D.film+' — ':'')+esc(D.etape)+'</p>';
    h+='</div>';
    if(prets.length)h+='<div class="kolist">'+prets.map(carte).join('')+'</div>';
    if(valides.length||faits.length)h+='<div class="card sub" style="margin-top:12px"><div class="pgsliste">'+valides.map(function(f){return '<div>⏳ '+esc(f.titre)+' — '+esc(f.detail||'')+'</div>'}).join('')+faits.map(function(f){return '<div>✔ '+esc(f.titre)+' — '+esc(f.detail||'')+'</div>'}).join('')+'</div></div>';
    if(rien.length)h+='<div class="card" style="margin-top:12px"><button class="btn sm" data-pgsrien="1">'+(ouvert.rien?'Masquer':'Voir')+' les '+rien.length+' film'+(rien.length>1?'s':'')+' récents sans résultat</button>'+(ouvert.rien?'<div class="pgsliste">'+rien.map(function(f){return '<div>'+esc(f.titre)+' — '+esc(f.detail||'')+' <button class="btn sm" data-pgsrel="'+esc(f.path)+'">Chercher à nouveau</button></div>'}).join('')+'</div>':'')+'</div>';
    var foc=document.activeElement, fp=foc&&foc.dataset?foc.dataset.pgsms:null;
    z.innerHTML=h;
    if(fp){var i=[].slice.call(z.querySelectorAll('[data-pgsms]')).filter(function(x){return x.dataset.pgsms===fp})[0];if(i){i.focus();try{var n=i.value.length;i.setSelectionRange(n,n)}catch(e){}}}}
  function refresh(){return api('/api/pgs/etat').then(function(d){if(d&&!d.error){D=d;render()}})}
  document.addEventListener('input',function(e){var t=e.target;if(t&&t.dataset&&t.dataset.pgsms!=null)saisie[t.dataset.pgsms]=t.value});
  document.addEventListener('click',function(e){var b=e.target.closest&&e.target.closest('#pgs-zone button');if(!b)return;
    if(b.dataset.pgsrien){ouvert.rien=!ouvert.rien;vu='';render();return}
    if(b.dataset.pgsval){var p=b.dataset.pgsval, ms=parseInt(saisie[p]||'0',10)||0;
      modal('Valider ces sous-titres ?','Les sous-titres posés à côté du film'+(ms?' sont décalés de '+(ms>0?'+':'')+ms+' ms, puis':'')+' vont être intégrés par l\'harmonisation (en tête de file) : ASS au style habituel plus le SRT, la piste en image du même genre retirée. L\'image n\'est pas réencodée et l\'original part dans la Corbeille.',function(){
        b.disabled=true;post('/api/pgs/valider',{path:p,ms:ms}).then(function(r){b.disabled=false;if(r.error)return toast(r.error);toast(r.msg||'Validé');vu='';refresh()})},'Valider');return}
    if(b.dataset.pgsrel){b.disabled=true;post('/api/pgs/relancer',{path:b.dataset.pgsrel}).then(function(){toast('Nouvelle recherche programmée');vu='';refresh()});return}
    if(b.dataset.pgsign){var q=b.dataset.pgsign;modal('Ignorer ce film ?','Les SRT posés à côté du film sont retirés ; les sous-titres en image restent tels quels.',function(){post('/api/pgs/ignorer',{path:q}).then(function(){vu='';refresh()})},'Ignorer');return}});
  (function(){var st=document.createElement('style');st.textContent=CSS;document.head.appendChild(st)})();
  window.MFPGS={refresh:refresh};
})();
