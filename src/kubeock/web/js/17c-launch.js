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
    api('/api/activity',{limit:12}).then(j=>{L.act=j.items||[]}).catch(()=>{L.act=[]}),
    api('/api/conns',{op:'all_status'}).then(j=>{L.st=j}).catch(()=>{})]);
  if(S.view==='dash')renderLaunch()}
function lAll(){const out=[];for(const p of ['docker','pm2'])for(const s of ((L.srv[p]||{}).servers||[]))out.push({name:s.name,page:p,sub:String(s.host||'').replace(/^@/,''),tag:s.tag,prot:s.protected});
  for(const c of L.cl)out.push({name:c.id,page:'k8s',sub:c.sub||'',label:kNice(c.name)});return out}
function lBookmarks(){const out=[];try{for(let i=0;i<localStorage.length;i++){const k=localStorage.key(i);if(!k||!k.startsWith('kubeock.fbm.'))continue;
    for(const p of JSON.parse(localStorage.getItem(k))||[])out.push({server:k.slice(12),path:p})}}catch(_){}return out}
// what is open right now: local checks only (SSH control sockets, Kubeock's own port forwards / tunnels), nothing is sent to a server
async function lStatus(){try{L.st=await api('/api/conns',{op:'all_status'})}catch(_){L.st=L.st||null}if(S.view==='dash')renderLaunch()}
function lStrip(){const st=L.st;if(!st)return `<div class="lconn"><span class="lct">${ic('plug',14)} Connected now</span><span class="dim small"><span class="spin"></span> checking…</span></div>`;
  const ch=[...st.servers.map(s=>`<span class="lcc"><i class="cdot"></i><a data-lo="${esc(s)}" data-lp="${lPage(s)}" title="Open">${esc(s)}</a><span class="dim">SSH</span><button data-cx="srv" data-id="${esc(s)}" title="Disconnect ${esc(s)}">${ic('x',11)}</button></span>`),
    ...st.forwards.map(f=>`<span class="lcc pf"><i class="cdot"></i><a href="http://127.0.0.1:${+f.local}" target="_blank" rel="noopener" title="Open http://127.0.0.1:${+f.local} · ${esc(kNice(String(f.cid).replace(/^(ctx|ssh):/,'')))} · ${esc(f.ns)}">${esc(f.name)}</a><span class="dim mono">${+f.port}→${+f.local}</span><button data-cx="pf" data-id="${esc(f.id)}" title="Stop this port forward">${ic('x',11)}</button></span>`),
    ...st.tunnels.map(t=>`<span class="lcc tun"><i class="cdot"></i><a href="http://127.0.0.1:${+t.lport}" target="_blank" rel="noopener" title="Open http://127.0.0.1:${+t.lport}">${esc(t.server)}</a><span class="dim mono">${+t.rport}→${+t.lport}</span><button data-cx="tun" data-id="${esc(t.id)}" title="Stop this tunnel">${ic('x',11)}</button></span>`)];
  return `<div class="lconn${ch.length?' on':''}"><span class="lct">${ic('plug',14)} Connected now${ch.length?` <em>${ch.length}</em>`:''}</span>
    ${ch.length?`<span class="lccs">${ch.join('')}</span><button class="btn sm danger" id="lalloff">${ic('plug',13)} Disconnect everything</button>`:'<span class="dim small grow">Nothing is open — Kubeock connects only when you open a server or cluster.</span>'}
    <button class="btn ghost sm" id="lstr" title="Check again (local only)">${ic('restart',13)}</button></div>`}
function lPage(name){for(const p of ['docker','pm2'])if(((L.srv[p]||{}).servers||[]).some(s=>s.name===name))return p;return 'docker'}
// Lens-style catalog: every server and cluster in one compact table
function lGroupOf(){const m={};for(const p of ['docker','pm2']){const lay=(L.srv[p]||{}).layout||{};for(const g of lay.groups||[])for(const n of g.servers||[])m[p+'|'+n]=g.parent?g.parent+' › '+g.name:g.name}return m}
function lConnected(it){const st=L.st;if(!st)return null;const on=new Set(st.servers);
  if(it.page!=='k8s')return on.has(it.name)?'ssh':'';const n=String(it.name);if(n.startsWith('ssh:')&&on.has(n.slice(4)))return 'ssh';
  return st.forwards.some(f=>f.cid===n)?'pf':''}
function renderLaunch(){const el=$('#dash');if(!el||S.view!=='dash')return;
  const all=lAll(),grp=lGroupOf(),rec=new Map(lrGet().map(x=>[x.page+'|'+x.name,x.t])),fav=kFavs(),bm=lBookmarks();
  const tabs=[['all','All',all.length],['docker','Docker',all.filter(x=>x.page==='docker').length],['pm2','PM2',all.filter(x=>x.page==='pm2').length],['k8s','Kubernetes',all.filter(x=>x.page==='k8s').length],['recent','Recent',all.filter(x=>rec.has(x.page+'|'+x.name)).length]];
  if(!L.tab)L.tab=lsg('kubeock.ltab')||'all';if(!L.sort)L.sort={k:'name',d:1};
  const acts=L.act.slice(0,10).map(e=>{const srv=Array.isArray(e.servers)?e.servers.join(', '):(e.server||'')||(e.cid?kNice(String(e.cid).replace(/^(ctx|ssh):/,'')):'');
    return `<div class="lal"><span class="lic sm">${ic(actIcon(e),12)}</span><span class="grow" style="min-width:0"><span class="lnm">${esc(e.what)}${e.status==='failed'?' <span class="gst bad">failed</span>':''}</span>${srv?`<span class="dim small lsub">${esc(srv)}</span>`:''}</span><span class="dim small nowrap">${ago(e.t*1000)}</span></div>`}).join('');
  el.innerHTML=`<div class="dwrap first lch lens">
   <div class="ldh"><h1>${hello()}</h1>
     <div class="lsearch"><span>${ic('search',16)}</span><input id="lq" placeholder="Filter servers and clusters — Enter opens the first one" autocomplete="off" spellcheck="false" value="${esc(L.q||'')}"><kbd>Ctrl K</kbd></div></div>
   ${lStrip()}
   <div class="lmain">
    <div class="dc lcat"><div class="ltabs">${tabs.map(([k,l,n])=>`<button class="ltab${L.tab===k?' on':''}" data-lt="${k}">${l} <em>${n}</em></button>`).join('')}
      <span class="grow"></span><a data-go="docker">${ic('box',13)} Docker</a><a data-go="pm2">${ic('bolt',13)} PM2</a><a data-go="k8s">${ic('k8s',13)} Kubernetes</a></div>
     <div class="lscroll"><table class="ltbl"><thead><tr>${[['name','Name'],['kind','Kind'],['sub','Address / context'],['grp','Group'],['t','Last opened'],['st','Status']].map(([k,l])=>`<th data-ls="${k}" class="${L.sort.k===k?'on':''}">${l}${L.sort.k===k?(L.sort.d>0?' ↑':' ↓'):''}</th>`).join('')}</tr></thead><tbody id="lbody"></tbody></table></div></div>
    <div class="lside">
     <div class="dc"><div class="dch"><h3>${ic('activity',14)} What you did lately</h3><a data-go="activity">All ${ic('arrowr',12)}</a></div>${acts||'<div class="dempty">Restarts, deploys, commands and terminals you open show up here</div>'}</div>
     <div class="dc"><div class="dch"><h3>${ic('star',14)} Folder bookmarks</h3></div>${bm.map(b=>`<div class="lal" data-bms="${esc(b.server)}" data-bmp="${esc(b.path)}" style="cursor:pointer"><span class="lic sm">${ic('folder',12)}</span><span class="grow" style="min-width:0"><span class="mono lnm">${esc(b.path)}</span><span class="dim small lsub">${esc(b.server)}</span></span></div>`).join('')||'<div class="dempty">Star a folder in Files (⭐ next to the path) to keep it here</div>'}</div>
    </div></div></div>`;
  const q=$('#lq'),body=$('#lbody');
  const rows=()=>{const v=(L.q||'').trim().toLowerCase(),key=x=>x.page+'|'+x.name;
    let ls=all.filter(x=>L.tab==='all'||L.tab===x.page||(L.tab==='recent'&&rec.has(key(x))));
    if(v)ls=ls.filter(x=>((x.label||lName(x))+' '+x.sub+' '+(grp[key(x)]||'')+' '+lPg[x.page][0]).toLowerCase().includes(v));
    const val={name:x=>(x.label||lName(x)).toLowerCase(),kind:x=>x.page,sub:x=>(x.sub||'').toLowerCase(),grp:x=>(grp[key(x)]||'\uffff').toLowerCase(),t:x=>-(rec.get(key(x))||0),st:x=>lConnected(x)?0:1}[L.tab==='recent'&&L.sort.k==='name'?'t':L.sort.k];
    const col=new Intl.Collator(undefined,{numeric:true,sensitivity:'base'});
    ls.sort((a,b)=>{const x=val(a),y=val(b);return L.sort.d*(typeof x==='number'?x-y:col.compare(x,y))||col.compare(lName(a),lName(b))});
    if(v)ls.sort((a,b)=>(lName(a).toLowerCase().startsWith(v)?0:1)-(lName(b).toLowerCase().startsWith(v)?0:1));
    body.innerHTML=ls.map(x=>{const [pl,pi]=lPg[x.page],c=lConnected(x),t=rec.get(key(x));
      return `<tr data-lo="${esc(x.name)}" data-lp="${x.page}" title="Open in a tab (Ctrl+click: in the background)">
        <td><span class="lnmc"><span class="lic sm ${x.page}">${ic(pi,13)}</span>${x.page==='k8s'&&fav.has(x.name)?`<span class="lfav">${ic('star',11)}</span>`:''}<b>${esc(x.label||lName(x))}</b>${x.tag?tagChip(x.tag):''}${x.prot?`<span title="Protected" class="dim">${ic('shield',12)}</span>`:''}</span></td>
        <td class="dim">${pl}</td><td class="mono dim small ltrunc">${esc(x.sub||'—')}</td><td class="dim">${esc(grp[key(x)]||'—')}</td>
        <td class="dim small nowrap">${t?ago(t):'—'}</td><td class="nowrap">${c?`<span class="lstat on"><i class="cdot"></i>${c==='pf'?'Port forward':'Connected'}</span>`:'<span class="lstat">—</span>'}</td></tr>`}).join('')
      ||`<tr class="lnone"><td colspan="6"><div class="dempty">${v?'No server or cluster matches':L.tab==='recent'?'Servers and clusters you open show up here':'Nothing here yet — add servers on the Docker / PM2 page, clusters come from your kubeconfig'}</div></td></tr>`;
    return ls};
  rows();
  q.oninput=()=>{L.q=q.value;rows()};
  q.onkeydown=e=>{if(e.key==='Enter'){const h=rows();if(h[0])lOpen(h[0].name,h[0].page,e.ctrlKey||e.metaKey)}if(e.key==='Escape'){q.value='';L.q='';rows()}};
  el.onclick=async e=>{const cx=e.target.closest('[data-cx]');
    if(cx){e.preventDefault();cx.disabled=true;const id=cx.dataset.id;
      try{if(cx.dataset.cx==='srv'){await api('/api/disconnect',{server:id});toast(`Disconnected ${esc(id)}`,'ok')}
        else if(cx.dataset.cx==='pf')await api('/api/k8s_pf',{op:'stop',id});
        else{await api('/api/tunnel',{op:'forget',id});tunRefresh()}}
      catch(err){toast(esc(err.message),'bad')}return lStatus()}
    if(e.target.closest('#lalloff'))return allOff();
    if(e.target.closest('#lstr'))return lStatus();
    const tb=e.target.closest('[data-lt]');if(tb){L.tab=tb.dataset.lt;lss('kubeock.ltab',L.tab);return renderLaunch()}
    const th=e.target.closest('[data-ls]');if(th){const k=th.dataset.ls;L.sort=L.sort.k===k?{k,d:-L.sort.d}:{k,d:1};return renderLaunch()}
    if(e.target.closest('a[href]'))return;
    const o=e.target.closest('[data-lo]');if(o)return lOpen(o.dataset.lo,o.dataset.lp,e.ctrlKey||e.metaKey);
    const g=e.target.closest('[data-go]');if(g){const n=g.dataset.go;if(n==='activity')return openActivity();const t=document.querySelector(`#sb [data-nav="${n}"]`);if(t)t.click();return}
    const b=e.target.closest('[data-bms]');if(b)return openFiles(b.dataset.bms,b.dataset.bmp)};
  el.onauxclick=e=>{const o=e.target.closest('[data-lo]');if(o&&e.button===1&&!e.target.closest('a[href]')){e.preventDefault();lOpen(o.dataset.lo,o.dataset.lp,true)}};
  setTimeout(()=>{if(document.activeElement===document.body||!document.activeElement){q.focus();q.setSelectionRange(q.value.length,q.value.length)}},30)}
