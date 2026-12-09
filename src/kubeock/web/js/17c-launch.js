// ---------- launcher: the dashboard when Kubeock connects only to what you open (Settings › Connections) ----------
// Everything here is local (server list, kubeconfig, activity history, this browser): opening it contacts no server.
const LR_KEY='kubeock.recent';
function lrGet(){try{return JSON.parse(localStorage.getItem(LR_KEY))||[]}catch(_){return []}}
function lrAdd(name,page){if(!name)return;const a=lrGet().filter(x=>!(x.name===name&&x.page===page));a.unshift({name,page,t:Date.now()});
  try{localStorage.setItem(LR_KEY,JSON.stringify(a.slice(0,24)))}catch(_){}}
const L={srv:{docker:null,pm2:null},cl:[],act:[]};
const lPg={docker:['Docker','box'],pm2:['PM2','bolt'],k8s:['Kubernetes','k8s']};
function lName(it){return it.page==='k8s'?kNice(String(it.name).replace(/^(ctx|ssh):/,'')):it.name}
function lOpen(name,page,bg){if(!name)return;wtOpen(name,page,!bg)}
async function openLaunch(){setView('dash');if(typeof sbSync==='function')sbSync();
  const el=$('#dash');if(!el)return;
  if(!L.srv.docker)el.innerHTML=`<div class="dwrap"><div class="dhead"><div><h1>${hello()}</h1><p>loading your servers…</p></div></div></div>`;
  const pg=p=>api('/api/servers',{page:p}).then(j=>{L.srv[p]=j}).catch(()=>{L.srv[p]=L.srv[p]||{servers:[],layout:{groups:[],ungrouped:[]}}});
  await Promise.all([pg('docker'),pg('pm2'),
    api('/api/k8s_clusters').then(j=>{L.cl=(j.clusters||[]).filter(c=>!c.hidden);if(!K.clusters.length)Object.assign(K,{clusters:j.clusters,kubectl:j.kubectl,helm:j.helm,known:j.known})}).catch(()=>{}),
    api('/api/activity',{limit:12}).then(j=>{L.act=j.items||[]}).catch(()=>{L.act=[]})]);
  if(S.view==='dash')renderLaunch()}
function lAll(){const out=[];for(const p of ['docker','pm2'])for(const s of ((L.srv[p]||{}).servers||[]))out.push({name:s.name,page:p,sub:String(s.host||'').replace(/^@/,''),tag:s.tag,prot:s.protected});
  for(const c of L.cl)out.push({name:c.id,page:'k8s',sub:c.sub||'',label:kNice(c.name)});return out}
function lRow(it,extra){const [pl,pi]=lPg[it.page]||['',''];
  return `<div class="drow lrow" data-lo="${esc(it.name)}" data-lp="${it.page}" title="Open in a tab (Ctrl+click: in the background)">
    <span class="lic ${it.page}">${ic(pi,15)}</span><span class="grow" style="min-width:0"><b class="lnm">${esc(it.label||lName(it))}</b>${it.tag?' '+tagChip(it.tag):''}${it.prot?` <span title="Protected">${ic('shield',12)}</span>`:''}
    <span class="dim small lsub">${esc(pl)}${it.sub?' · '+esc(it.sub):''}</span></span>${extra||''}</div>`}
function lGroups(p){const j=L.srv[p];if(!j||!(j.servers||[]).length)return `<div class="dempty">No ${lPg[p][0]} servers yet<a data-go="${p}" style="cursor:pointer;color:var(--at)">Add one on the ${lPg[p][0]} page</a></div>`;
  const by=Object.fromEntries(j.servers.map(s=>[s.name,s])),lay=j.layout||{groups:[],ungrouped:[]};
  const chip=n=>{const s=by[n];if(!s)return'';return `<button class="lchip" data-lo="${esc(n)}" data-lp="${p}" title="${esc(s.host||n)}">${esc(n)}${s.tag?tagChip(s.tag):''}</button>`};
  const gs=(lay.groups||[]).filter(g=>(g.servers||[]).some(n=>by[n])).map(g=>`<div class="lgrp"><div class="lgh">${ic('folder',12)} ${esc(g.parent?g.parent+' › '+g.name:g.name)} <span class="dim">${g.servers.filter(n=>by[n]).length}</span></div><div class="lchips">${g.servers.map(chip).join('')}</div></div>`);
  const un=(lay.ungrouped||[]).filter(n=>by[n]);
  if(un.length)gs.push(`<div class="lgrp">${gs.length?`<div class="lgh">${ic('server',12)} Ungrouped <span class="dim">${un.length}</span></div>`:''}<div class="lchips">${un.map(chip).join('')}</div></div>`);
  return gs.join('')}
function lBookmarks(){const out=[];try{for(let i=0;i<localStorage.length;i++){const k=localStorage.key(i);if(!k||!k.startsWith('kubeock.fbm.'))continue;
    for(const p of JSON.parse(localStorage.getItem(k))||[])out.push({server:k.slice(12),path:p})}}catch(_){}return out}
function renderLaunch(){const el=$('#dash');if(!el||S.view!=='dash')return;
  const all=lAll(),known=new Set(all.map(x=>x.page+'|'+x.name));
  const rec=lrGet().filter(x=>known.has(x.page+'|'+x.name)).slice(0,8).map(x=>({...all.find(a=>a.page===x.page&&a.name===x.name),t:x.t}));
  const fav=kFavs(),cl=[...L.cl].sort((a,b)=>fav.has(b.id)-fav.has(a.id)),bm=lBookmarks();
  const acts=L.act.slice(0,8).map(e=>{const srv=Array.isArray(e.servers)?e.servers.join(', '):(e.server||'')||(e.cid?kNice(String(e.cid).replace(/^(ctx|ssh):/,'')):'');
    return `<div class="drow" data-goact style="cursor:default"><span class="lic">${ic(actIcon(e),13)}</span><span class="grow" style="min-width:0"><b>${esc(e.what)}</b>${srv?` <span class="dim small">${esc(srv)}</span>`:''}${e.status==='failed'?' <span class="gst bad">failed</span>':''}</span><span class="dim small">${ago(e.t*1000)}</span></div>`}).join('');
  el.innerHTML=`<div class="dwrap first lch">
   <div class="dhead"><div><h1>${hello()}</h1><p>${ic('plug',13)} Kubeock connects only to the server or cluster you open — nothing is checked in the background.</p></div></div>
   <div class="lsearch"><span>${ic('search',18)}</span><input id="lq" placeholder="Open a server or cluster — type a name, Enter opens the first match" autocomplete="off" spellcheck="false"><kbd>Ctrl K</kbd></div>
   <div id="lres" class="dc hidden"></div>
   <div class="lgrid">
    <div class="dc"><div class="dch"><h3>${ic('clock',15)} Recent</h3></div>${rec.map(x=>lRow(x,`<span class="dim small">${ago(x.t)}</span>`)).join('')||'<div class="dempty">Servers and clusters you open show up here</div>'}</div>
    <div class="dc"><div class="dch"><h3>${ic('box',15)} Docker servers</h3><a data-go="docker">Open page ${ic('arrowr',13)}</a></div>${lGroups('docker')}</div>
    <div class="dc"><div class="dch"><h3>${ic('k8s',15)} Kubernetes clusters</h3><a data-go="k8s">Open page ${ic('arrowr',13)}</a></div>
      ${cl.length?`<div class="lchips">${cl.map(c=>`<button class="lchip" data-lo="${esc(c.id)}" data-lp="k8s" title="${esc(c.sub||'')}">${fav.has(c.id)?ic('star',11)+' ':''}${esc(kNice(c.name))}</button>`).join('')}</div>`:'<div class="dempty">No clusters in your kubeconfig</div>'}</div>
    <div class="dc"><div class="dch"><h3>${ic('bolt',15)} PM2 servers</h3><a data-go="pm2">Open page ${ic('arrowr',13)}</a></div>${lGroups('pm2')}</div>
    <div class="dc"><div class="dch"><h3>${ic('activity',15)} What you did lately</h3><a data-go="activity">All activity ${ic('arrowr',13)}</a></div>${acts||'<div class="dempty">Restarts, deploys, commands and terminals you open show up here</div>'}</div>
    <div class="dc"><div class="dch"><h3>${ic('star',15)} Folder bookmarks</h3></div>${bm.map(b=>`<div class="drow" data-bms="${esc(b.server)}" data-bmp="${esc(b.path)}"><span class="lic">${ic('folder',13)}</span><span class="grow" style="min-width:0"><b class="mono lnm">${esc(b.path)}</b><span class="dim small lsub">${esc(b.server)}</span></span></div>`).join('')||'<div class="dempty">Star a folder in Files (⭐ next to the path) to keep it here</div>'}</div>
   </div></div>`;
  const q=$('#lq'),res=$('#lres');
  const find=()=>{const v=q.value.trim().toLowerCase();if(!v){res.classList.add('hidden');return []}
    const nm=x=>(x.label||x.name).toLowerCase(),rank=x=>nm(x)===v?0:nm(x).startsWith(v)?1:nm(x).includes(v)?2:3;
    const hit=all.filter(x=>(nm(x)+' '+x.sub+' '+x.page).toLowerCase().includes(v)).sort((a,b)=>rank(a)-rank(b)||nm(a).localeCompare(nm(b),undefined,{numeric:true})).slice(0,8);
    res.classList.remove('hidden');res.innerHTML=hit.map(x=>lRow(x)).join('')||'<div class="dempty">No server or cluster matches</div>';return hit};
  q.oninput=find;q.onkeydown=e=>{if(e.key==='Enter'){const h=find();if(h[0])lOpen(h[0].name,h[0].page,e.ctrlKey||e.metaKey)}if(e.key==='Escape'){q.value='';find()}};
  el.onclick=e=>{const o=e.target.closest('[data-lo]');if(o)return lOpen(o.dataset.lo,o.dataset.lp,e.ctrlKey||e.metaKey);
    const g=e.target.closest('[data-go]');if(g){const n=g.dataset.go;if(n==='activity')return openActivity();const t=document.querySelector(`#sb [data-nav="${n}"]`);if(t)t.click();return}
    const b=e.target.closest('[data-bms]');if(b)return openFiles(b.dataset.bms,b.dataset.bmp)};
  el.onauxclick=e=>{const o=e.target.closest('[data-lo]');if(o&&e.button===1){e.preventDefault();lOpen(o.dataset.lo,o.dataset.lp,true)}};
  setTimeout(()=>q.focus(),30)}
