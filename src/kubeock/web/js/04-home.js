// ---------- home ----------
let HC=!OD&&document.documentElement.dataset.hc!=='0';   // check every server when the home page opens
const notChecked=s=>!HC&&s.state==='unknown';
async function loadHome(check){
  if(S.page==='k8s')return k8Home();
  setView('home');renderPTabs();const pg=S.page;
  if(!S.layout||S.layoutPage!==pg)$('#home').innerHTML=`<div class="hero" style="margin-bottom:22px"><div><h1 style="font-size:24px;margin:0">${PGT[pg]} servers</h1><p class="mut small" style="margin-top:4px">${HC?'<span class="spin"></span> checking servers…':'loading…'}</p></div></div>
    <div class="grid">${'<div class="sk" style="height:230px"></div>'.repeat(3)}</div>`;
  try{const j=await api('/api/servers',{page:pg,check:!!check});if(S.page!==pg)return;applyPage(j);if(j.homecheck!=null)HC=j.homecheck;if(HC||check)S.lastCheck=new Date()}catch(e){toast(esc(e.message),'bad');return}
  renderHome();bgScan(check);
}
const PGT={docker:'Docker',pm2:'PM2',k8s:'Kubernetes'};
function applyPage(j){S.layout=j.layout;S.layoutPage=S.page;S.known=(j.known||[]).sort((a,b)=>byName(a.name,b.name));S.fleet=(j.servers||[]).sort((a,b)=>byName(a.name,b.name))}
function mergeFleet(list){const by=Object.fromEntries((list||[]).map(x=>[x.name,x]));S.fleet=S.fleet.map(x=>by[x.name]||x)}
function renderPTabs(){$$('#ptabs a').forEach(a=>a.classList.toggle('on',a.dataset.pg===S.page))}
$('#ptabs').onclick=async e=>{const a=e.target.closest('[data-pg]');if(!a)return;if(!EMBED&&WT.cur)wtShow(null);
  if(a.dataset.pg===S.page&&(S.view==='home'||S.view==='k8s'&&!K.cid))return;if(!await closeDetail())return;if(S.view==='k8s'&&!await k8CloseD())return;
  S.page=a.dataset.pg;S.hgroup=S.hgNext||null;S.hgNext=null;S.hq='';S.sel=null;S.hstate=null;try{localStorage.setItem('kubeock.page',S.page)}catch(_){}S.fleet=[];S.layout=null;loadHome()};
let scanning=false;
async function bgScan(check){const pg=S.page,may=s=>!OD&&(HC||check||s.keep);   // status check off: leave the other servers alone
  const names=S.fleet.filter(s=>s.state!=='unreachable'&&s.state!=='unknown'&&may(s)).map(s=>s.name);if(!names.length)return;
  if(pg==='pm2'){await Promise.all(S.fleet.filter(s=>s.state!=='unreachable'&&s.m&&s.m.pm2&&may(s)).map(async s=>{
      try{const j=await raw('/api/pm2',{server:s.name});if(j.ok){S.pm2[s.name]=j.pm2;if(S.view==='home'&&S.page==='pm2')renderHome(true)}}catch(_){}}));return}
  if(scanning)return;scanning=true;
  try{const j=await api('/api/scan',{servers:names});S.containers=j.containers;mergeFleet(j.servers);if(S.view==='home'&&S.page===pg)renderHome(true)}catch(e){}
  scanning=false}
function pmSum(n){const d=S.pm2[n];if(!d)return null;const v=pmVisible(d),ps=v.flatMap(x=>x.procs);
  return{on:ps.filter(pRun).length,all:ps.length,locked:v.filter(x=>x.locked).length}}
function renderHome(quiet){
  if(quiet&&(S.drag||!$('#modal').classList.contains('hidden'))){S.homeDirty=true;return}
  const L=S.layout||{ungrouped:[],groups:[]},by=Object.fromEntries(S.fleet.map(s=>[s.name,s]));
  const t=S.lastCheck?S.lastCheck.toLocaleTimeString():'';let i=0;
  const hadFocus=document.activeElement&&document.activeElement.id==='hq',caret=hadFocus?document.activeElement.selectionStart:0;
  if(S.hgroup&&!L.groups.some(g=>g.name===S.hgroup))S.hgroup=null;
  const tiles=(names,g)=>`<div class="tgrid">${names.filter(n=>by[n]).sort(byName).map(n=>stile(by[n],++i)).join('')}
      ${g!==null?`<div class="stile ttile-add" data-addg="${esc(g)}" style="--d:${(++i)*25}ms">${ic('plus',16)} <b>Add server${g?` to ${esc(g)}`:''}</b></div>`:''}</div>`;
  const online=names=>names.filter(n=>by[n]&&!OFF.includes(by[n].state)&&!notChecked(by[n])).length;
  const empty=!L.ungrouped.length&&!L.groups.length,q=(S.hq||'').toLowerCase().trim();
  let body;
  const SF={off:['offline',s=>OFF.includes(s.state)&&!notChecked(s)],locked:['locked (sudo password needed)',s=>s.state==='need_password'],nc:['not checked',s=>notChecked(s)]};
  if(S.hstate&&SF[S.hstate]&&!q){const [lbl,f]=SF[S.hstate],all=[...L.ungrouped,...L.groups.flatMap(g=>g.servers)].filter(n=>by[n]&&f(by[n]));
    body=`<div class="thd" style="display:flex;align-items:center;gap:8px">${all.length} ${lbl} server${all.length==1?'':'s'} <button class="btn ghost sm" data-hclr>${ic('x',12)} Show all</button></div>${all.length?tiles(all,null):''}`}
  else if(q){const all=[...L.ungrouped,...L.groups.flatMap(g=>g.servers)].filter(n=>by[n]&&(n.toLowerCase().includes(q)||(by[n].host||'').toLowerCase().includes(q)));
    body=`<div class="thd">${all.length} server${all.length==1?'':'s'} matching “${esc(S.hq)}”</div>${all.length?tiles(all,null):''}`}
  else if(S.hgroup){const gi=L.groups.findIndex(g=>g.name===S.hgroup),g=L.groups[gi],subs=subsOf(L,g.name),all=gAll(L,g);
    const first=!L.groups.slice(0,gi).some(x=>(x.parent||'')===(g.parent||''));
    body=`<div class="ghead"><button class="icon-btn" data-gback="${esc(g.parent||'')}" title="${g.parent?'Back to '+esc(g.parent):'Back to all groups'}">${ic('back',16)}</button>
      <h2><span class="gico" ${g.color?`style="background:color-mix(in srgb,${TAGC[g.color]} 18%,transparent);color:${TAGC[g.color]}"`:''}>${g.icon?`<span class="gemo">${esc(g.icon)}</span>`:ic('folder',16)}</span>${gPath(L,g.parent).map(p=>`<span class="gpar" data-opg="${esc(p)}" title="Open ${esc(p)}">${esc(p)}</span><span class="gsep">›</span>`).join('')}<span class="gnm">${esc(g.name)}</span></h2><span class="gcount"><span style="color:var(--ok)">●</span> ${online(all)}/${all.length} online</span><span class="grow"></span>
      <span class="gacts">${first?'':`<button class="btn ghost sm" data-gact="up" data-g="${esc(g.name)}" title="Show this group earlier in the list">${ic('up',13)} Move up</button>`}
      ${gPath(L,g.name).length>=GDEPTH?'':`<button class="btn ghost sm" data-gact="sub" data-g="${esc(g.name)}" title="Make a group inside ${esc(g.name)}">${ic('folder',13)} New subgroup</button>`}
      <button class="btn ghost sm" data-gact="gmove" data-g="${esc(g.name)}" title="Put ${esc(g.name)} (with its servers and subgroups) inside another group, or make it a top-level group">${ic('folder',13)} Move to…</button>
      <button class="btn ghost sm" data-gact="run" data-g="${esc(g.name)}" title="Run a command on all servers of this group${subs.length?' and its subgroups':''}">${ic('play',12)} Run on all</button>
      <button class="btn ghost sm" data-gact="style" data-g="${esc(g.name)}" title="Colour and icon of this group">${ic('tagi',13)} Colour & icon</button>
      <button class="btn ghost sm" data-gact="ren" data-g="${esc(g.name)}">${ic('edit',13)} Rename</button>
      <button class="btn ghost sm" data-gact="del" data-g="${esc(g.name)}">${ic('x',13)} Delete ${g.parent?'subgroup':'group'}</button></span></div>
      ${gStrip(gStats(all.map(n=>by[n]).filter(Boolean)))}
      ${subs.length?`<section class="gsec"><div class="thd">Subgroups <span class="gcount">${subs.length}</span></div><div class="tgrid">${subs.map(x=>gtile(x,by,++i)).join('')}</div></section>
      <section class="gsec"><div class="thd">${g.servers.length?'Servers directly in '+esc(g.name):'Servers'} <span class="gcount">${g.servers.length}</span></div>${tiles(g.servers,g.name)}</section>`:tiles(g.servers,g.name)}`}
  else{const top=L.groups.filter(g=>!g.parent);   // groups, then servers without a group, then the (collapsible) group overview table
    body=`${homeWidgets(L,by)}${top.length?`<section class="gsec"><div class="thd">Groups <span class="gcount">${top.length}</span></div><div class="tgrid">${top.map(g=>gtile(g,by,++i)).join('')}</div></section>`:''}
    ${L.ungrouped.length||!L.groups.length?`<section class="gsec" data-dropg=""><div class="thd">${L.groups.length?'Servers not in a group':'Servers'} <span class="gcount">${L.ungrouped.length}</span></div>${tiles(L.ungrouped,'')}</section>`:''}
    ${top.length?gOverview(L,top,by):''}`}
  const wel=empty&&!(S.known||[]).length;
  $('#home').innerHTML=`
  <div class="${wel?'hidden':''}">${pageHead(S.page==='pm2'?'bolt':'box',`${PGT[S.page]} servers`,L.ungrouped.length+L.groups.reduce((a,g)=>a+g.servers.length,0),
      S.hgroup?'Click a server to open it in its own tab':'Click a group to see its servers, or a server to open it in a tab'+(HC&&t?' · last checked '+t:''),
      `<div class="tgroup"><button class="btn ghost" id="hrefresh" ${OD?'style="display:none"':''} title="${HC?'Check all servers again':'Status check is off: this checks all servers once (SSH to each)'}">${ic('restart',15)} ${HC?'Refresh':'Check all now'}</button><button class="btn ghost" id="hcon" title="${S.hgroup?'Connect to every server in this group':'Connect to every server on this page'}">${ic('plug',15)} Connect all</button><button class="btn ghost" id="hdis" title="${S.hgroup?'Close the SSH connection of every server in this group':'Close the SSH connection of every server on this page'} and forget their sudo passwords">${ic('x',15)} Disconnect all</button><button class="btn ghost" id="hio" title="Export your server list to a file, or import servers from a file / pasted list">${ic('upload',15)} Import / Export</button><button class="btn ghost ${S.sel?'on':''}" id="hsel" title="Select several servers to move, label, connect or remove them together">${ic('check',15)} ${S.sel?'Done':'Select'}</button><button class="btn ghost" id="hgroup">${ic('folder',15)} New group</button></div><button class="btn primary" id="hadd">${ic('plus',15)} Add server</button>`)}
    ${OD&&!empty?`<div class="hnote">${ic('plug',15)}<span>Kubeock connects only to the server you open — click a server to open it. Nothing is checked in the background.</span></div>`:''}
    ${!OD&&!HC&&!empty?`<div class="hnote">${ic('plug',15)}<span><b>Status check is off.</b> Servers connect only when you open them, so their state shows as unknown.</span><button class="btn sm" data-hcb="now">${ic('restart',13)} Check all now</button><button class="btn sm ghost" data-hcb="set">Turn on</button></div>`:''}</div>
  ${empty?(!(S.known||[]).length?welcomeHTML():`<div class="empty ecard"><div class="bigic">${ic(S.page==='pm2'?'bolt':'box',22)}</div><b>No servers on the ${PGT[S.page]} page yet</b>
      <div class="emsg">Add one of your servers to this page, or a new one.</div><div class="eacts"><button class="btn primary" data-addg="">${ic('plus',15)} Add server</button></div></div>`)
    :`<div class="search hfilter"><span>${ic('search',15)}</span><input id="hq" placeholder="Filter servers by name or address…" autocomplete="off" value="${esc(S.hq||'')}"></div>${body}`}`;
  const hq=$('#hq');if(hq){hq.oninput=()=>{S.hq=hq.value;renderHome(true)};if(hadFocus){hq.focus();hq.setSelectionRange(caret,caret)}}
  $('#hrefresh').onclick=e=>busy(e.currentTarget,()=>loadHome(true));$('#hadd').onclick=()=>addServer(S.hgroup||'');$('#hio').onclick=openServerIO;$('#hgroup').onclick=newGroup;
  $('#hsel').onclick=()=>selMode(!S.sel);$('#home').classList.toggle('selmode',!!S.sel);selBar();
  $('#hcon').onclick=()=>connMany(scopeNames(),true);$('#hdis').onclick=()=>connMany(scopeNames(),false);connMark();
}
// connect / disconnect many servers at once (toolbar: the whole page or the open group; select bar: the ticked ones)
function scopeNames(){const L=S.layout||{ungrouped:[],groups:[]},g=S.hgroup&&L.groups.find(x=>x.name===S.hgroup);
  const all=g?gAll(L,g):[...L.ungrouped,...L.groups.flatMap(x=>x.servers)],have=new Set(S.fleet.map(x=>x.name));return [...new Set(all)].filter(n=>have.has(n))}
// which servers have an open SSH connection: asks the local SSH control sockets only, nothing is sent to the servers
async function connMark(force){const names=scopeNames();if(!names.length||S.view!=='home')return;
  const now=Date.now(),k=S.page+'|'+(S.hgroup||'');if(!force&&connMark.t&&now-connMark.t<4000&&connMark.k===k){connPaint();return}
  connMark.t=now;connMark.k=k;
  try{const j=await api('/api/conns',{op:'status',servers:names});S.conn=new Set(j.connected||[])}catch(_){return}connPaint()}
function connPaint(){const c=S.conn||new Set(),n=scopeNames().filter(x=>c.has(x)).length;
  $$('#home [data-ds]').forEach(t=>{const on=c.has(t.dataset.ds);t.classList.toggle('conn',on);const d=t.querySelector('.cdot');
    if(on&&!d){const e=document.createElement('span');e.className='cdot';e.title='Connected (SSH connection open)';t.querySelector('.tname .tn')?.after(e)}else if(!on&&d)d.outerHTML=''});
  const b=$('#hdis');if(b&&!b.querySelector('.spin')){b.innerHTML=`${ic('x',15)} Disconnect all${n?` <span class="cnum">${n}</span>`:''}`}}
async function connMany(names,on){names=[...new Set(names)];if(!names.length)return;
  const open=names.filter(x=>(S.conn||new Set()).has(x)),pl=k=>`${k} server${k==1?'':'s'}`;
  if(!on){if(!await confirmBox(`Close the SSH connection of <b>${pl(names.length)}</b>${open.length?` (${open.length} open now)`:''} and forget their sudo passwords?<br><span class="small">Open terminals, log streams and tunnels on them stop. The next action connects from scratch.</span>`,'Disconnect all',true))return}
  else if(names.length>15&&!await confirmBox(`Connect to <b>${pl(names.length)}</b> now? (8 at a time)`,'Connect'))return;
  const b=$(on?'#hcon':'#hdis'),h=b&&b.innerHTML;if(b){b.disabled=true;b.innerHTML=`<span class="spin"></span> ${on?'Connecting…':'Closing…'}`}
  try{const j=await api('/api/conns',{op:on?'connect':'disconnect',servers:names});
    if(on){const f=j.failed||[];toast(`Connected to ${pl(j.ok)}`+(f.length?`<br><span class="bad">${f.length} failed:</span> ${f.slice(0,6).map(x=>esc(x.name)).join(', ')}${f.length>6?'…':''}`:''),f.length?'warn':'ok')}
    else toast(`Disconnected ${pl(j.closed)}`,'ok');
    if(S.sel)S.sel.clear();connMark.t=0;await loadHome()}
  catch(err){toast(esc(err.message),'bad')}
  finally{const x=$(on?'#hcon':'#hdis');if(x&&x.querySelector('.spin')){x.disabled=false;x.innerHTML=h;connMark(true)}}}
// servers are always shown A→Z, numbers in natural order (web-2 before web-10)
function byName(a,b){return (byName.c||(byName.c=new Intl.Collator(undefined,{numeric:true,sensitivity:'base'}))).compare(a,b)}
// first start, no servers at all: a welcome page instead of an empty list
function welcomeHTML(){const f=(i,t,d)=>`<div class="wlf"><span class="wlfi">${ic(i,18)}</span><b>${t}</b><span>${d}</span></div>`;
  return `<div class="welcome"><img src="/logo.svg" alt="" class="wl-logo"><h2>Welcome to Kube<b class="wmk">ock</b></h2>
    <p class="wl-sub">One dashboard for Docker, PM2 and Kubernetes on all your servers. Nothing to install on them — only SSH.</p>
    <div class="wl-feats">${f('box','Docker','Containers, compose files, logs, images and volumes')}${f('bolt','PM2','Processes of every user, logs and restarts')}${f('k8s','Kubernetes','Clusters, workloads, pods, shells and files')}${f('term','And the rest','Terminal, files, databases, disk cleanup, tunnels')}</div>
    <div class="wl-acts"><button class="btn primary lg" data-addg="">${ic('plus',16)} Add your first server</button><button class="btn ghost lg" data-wl="import">${ic('upload',16)} Import servers</button><button class="btn ghost lg" data-wl="k8s">${ic('k8s',16)} Open Kubernetes</button></div>
    <p class="dim small" style="margin-top:18px">Hosts from <code>~/.ssh/config</code> show up here by themselves.</p></div>`}
const subsOf=(L,n)=>L.groups.filter(g=>g.parent===n),
  gAll=(L,g,seen=new Set())=>seen.has(g.name)?[]:(seen.add(g.name),[...g.servers,...subsOf(L,g.name).flatMap(x=>gAll(L,x,seen))]),
  gPath=(L,n)=>{const out=[];while(n&&!out.includes(n)){const g=L.groups.find(x=>x.name===n);if(!g)break;out.unshift(n);n=g.parent}return out},
  // every group as a tree, depth-first: [{g,depth}]
  gTree=L=>{const out=[],walk=(p,d)=>L.groups.filter(g=>(g.parent||'')===p).forEach(g=>{if(out.some(o=>o.g===g))return;out.push({g,depth:d});walk(g.name,d+1)});walk('',0);return out},
  GDEPTH=10;

// ---------- widgets at the top of the home page ----------
function widgetsOn(){if(OD)return false;try{return localStorage.getItem('kubeock.widgets')!=='0'}catch(_){return true}}
function homeWidgets(L,by){if(!widgetsOn())return'';
  const all=[...new Set([...L.ungrouped,...L.groups.flatMap(g=>g.servers)])].map(n=>by[n]).filter(Boolean);if(!all.length)return'';
  const pm=S.page==='pm2',nc=all.filter(notChecked),ck=all.filter(s=>!notChecked(s)),off=ck.filter(s=>OFF.includes(s.state)),lock=ck.filter(s=>s.state==='need_password'),up=ck.filter(s=>!OFF.includes(s.state));
  let run=0,tot=0,stp=0;
  if(pm){for(const s of up){const p=pmSum(s.name);if(p){run+=p.on;tot+=p.all}}}else{for(const s of up){const c=counts(s);if(c){run+=c.run;tot+=c.all}}}stp=tot-run;
  const top=(f)=>up.map(s=>[s,f(s.m||{})]).filter(x=>x[1]!=null).sort((a,b)=>b[1]-a[1])[0];
  const disk=top(m=>m.disk),cpu=top(m=>cpuPct(m)),mem=top(m=>m.mem);
  const meter=(x,l)=>x?`<div class="wgm" data-open="${esc(x[0].name)}" title="Open ${esc(x[0].name)}"><span class="dim">${l}</span><b class="grow">${esc(x[0].name)}</b><span style="color:${pcol(clamp(x[1]))}">${Math.round(clamp(x[1]))}%</span><i><u style="width:${clamp(x[1])}%;background:${pcol(clamp(x[1]))}"></u></i></div>`:'';
  const bad=off.length+lock.length;
  return `<section class="wgrow">
    <div class="wg"><div class="wgl">${ic('server',14)} Servers</div><div class="wgv"><b style="color:var(--ok)">${up.length}</b><span class="dim">/ ${all.length} online</span></div>
      <div class="wgs">${nc.length?`<a data-wst="nc">${nc.length} not checked</a>`:'all checked'}</div></div>
    <div class="wg ${bad?'wbad':''}" ${off.length?'data-wst="off"':lock.length?'data-wst="locked"':''}><div class="wgl">${ic('alert',14)} Needs attention</div>
      <div class="wgv">${bad?`<b style="color:var(--bad)">${bad}</b><span class="dim">server${bad==1?'':'s'}</span>`:`<b style="color:var(--ok)">${ic('check',18)}</b><span class="dim">all good</span>`}</div>
      <div class="wgs">${off.length?`<a data-wst="off">${off.length} offline</a>`:''}${off.length&&lock.length?' · ':''}${lock.length?`<a data-wst="locked">${lock.length} locked</a>`:''}${bad?'':(ck.length?'every checked server answers':'nothing checked yet')}</div></div>
    <div class="wg"><div class="wgl">${ic(pm?'bolt':'box',14)} ${pm?'PM2 processes':'Containers'}</div><div class="wgv"><b>${run}</b><span class="dim">/ ${tot} running</span></div>
      <div class="wgs">${stp?`<span style="color:var(--warn)">${stp} stopped</span>`:tot?'all running':'—'}</div></div>
    <div class="wg wide"><div class="wgl">${ic('cpu',14)} Busiest servers</div>${meter(disk,'Disk')}${meter(cpu,'CPU')}${meter(mem,'RAM')}${disk||cpu||mem?'':'<div class="wgs">no data yet</div>'}</div>
  </section>`}
// group monitoring: combined numbers of the servers in a group (and its subgroups), from the last check
function gStats(ss){const nc=ss.filter(notChecked),up=ss.filter(s=>!OFF.includes(s.state)&&!notChecked(s)),pm=S.page==='pm2';
  const avg=f=>{const v=up.map(s=>f(s.m||{})).filter(x=>x!=null);return v.length?v.reduce((a,b)=>a+b,0)/v.length:null};
  const mx=f=>{const v=up.map(s=>[s,f(s.m||{})]).filter(x=>x[1]!=null).sort((a,b)=>b[1]-a[1]);return v[0]||null};
  let run=0,tot=0;for(const s of up){const c=pm?pmSum(s.name):counts(s);if(c){run+=pm?c.on:c.run;tot+=pm?c.all:c.all}}
  return {n:ss.length,up:up.length,nc:nc.length,off:ss.length-up.length-nc.length,cpu:avg(cpuPct),mem:avg(m=>m.mem),disk:mx(m=>m.disk),hot:mx(cpuPct),run,tot,pm}}
const gBar=(v,w)=>v==null?'<span class="dim">—</span>':`<span class="gob" style="${w?'min-width:'+w+'px':''}"><i><u style="width:${clamp(v)}%;background:${pcol(clamp(v))}"></u></i><b style="color:${pcol(clamp(v))}">${Math.round(clamp(v))}%</b></span>`;
function gStrip(x){if(!x.n)return'';
  return `<div class="gstrip"><div><span class="dim">${ic('server',13)} Online</span><b style="color:${x.off?'var(--bad)':'var(--ok)'}">${x.up}<small>/ ${x.n}</small></b>${x.nc?`<small class="dim">${x.nc} not checked</small>`:''}</div>
    <div><span class="dim">${ic('cpu',13)} Avg CPU</span>${gBar(x.cpu,110)}</div><div><span class="dim">${ic('activity',13)} Avg RAM</span>${gBar(x.mem,110)}</div>
    <div><span class="dim">${ic('disk',13)} Fullest disk</span>${x.disk?`${gBar(x.disk[1],110)}<small class="dim" title="${esc(x.disk[0].name)}">${esc(x.disk[0].name)}</small>`:'<span class="dim">—</span>'}</div>
    <div><span class="dim">${ic(x.pm?'bolt':'box',13)} ${x.pm?'PM2':'Containers'}</span><b>${x.run}<small>/ ${x.tot} running</small></b>${x.tot-x.run?`<small style="color:var(--warn)">${x.tot-x.run} stopped</small>`:''}</div></div>`}
document.addEventListener('toggle',e=>{const d=e.target;if(d.classList&&d.classList.contains('gover'))try{localStorage.setItem('kubeock.gover',d.open?'1':'0')}catch(_){}},true);
function gOverview(L,top,by){if(top.length<2)return'';
  const rows=top.map(g=>[g,gStats(gAll(L,g).map(n=>by[n]).filter(Boolean))]);
  let open=true;try{open=localStorage.getItem('kubeock.gover')!=='0'}catch(_){}
  return `<details class="gsec gover" ${open?'open':''}><summary class="thd">${ic('chev',13)} Group overview <span class="gcount">${top.length}</span><span class="dim small" style="font-weight:400;margin-left:6px">combined numbers from the last check</span></summary>
   <div class="gotab"><table><thead><tr><th>Group</th><th>Online</th><th>Avg CPU</th><th>Avg RAM</th><th>Fullest disk</th><th>${S.page==='pm2'?'PM2 running':'Containers running'}</th><th>Busiest</th></tr></thead><tbody>
   ${rows.map(([g,x])=>`<tr data-opg="${esc(g.name)}" title="Open ${esc(g.name)}"><td><span class="godot" style="background:${g.color?TAGC[g.color]:avColor(g.name)}"></span><b>${esc(g.name)}</b></td>
     <td><b style="color:${x.off?'var(--bad)':x.up?'var(--ok)':'var(--dim)'}">${x.up}</b><span class="dim"> / ${x.n}</span>${x.off?` <span class="gst bad">${x.off} off</span>`:''}</td>
     <td>${gBar(x.cpu)}</td><td>${gBar(x.mem)}</td><td>${x.disk?gBar(x.disk[1]):'<span class="dim">—</span>'}</td>
     <td>${x.tot?`<b>${x.run}</b><span class="dim"> / ${x.tot}</span>${x.tot-x.run?` <span style="color:var(--warn)">· ${x.tot-x.run} stopped</span>`:''}`:'<span class="dim">—</span>'}</td>
     <td>${x.hot?`<span class="dim">${esc(x.hot[0].name)}</span> ${Math.round(clamp(x.hot[1]))}%`:'<span class="dim">—</span>'}</td></tr>`).join('')}</tbody></table></div></details>`}
function gtile(g,by,i){const L=S.layout,sub=subsOf(L,g.name).length,ss=gAll(L,g).map(n=>by[n]).filter(Boolean),nc=ss.filter(notChecked).length,on=ss.filter(s=>!OFF.includes(s.state)&&!notChecked(s)).length,off=ss.length-on-nc;
  const lock=ss.filter(s=>s.state==='need_password').length,run=S.page==='pm2'?null:ss.reduce((a,s)=>a+((counts(s)||{}).run||0),0);
  const gc=g.color?TAGC[g.color]:'',av=gc||avColor(g.name),ck=ss.length-nc,pc=n=>ss.length?(n/ss.length*100).toFixed(1)+'%':'0';
  const meta=[sub?`${sub} subgroup${sub==1?'':'s'}`:'',`${ss.length} server${ss.length==1?'':'s'}`,run?`${run} running`:''].filter(Boolean).join(' · ');
  const health=ck?`<div class="ghb" title="${on} online · ${off} offline${lock?` · ${lock} locked`:''}${nc?` · ${nc} not checked`:''}"><i class="on" style="width:${pc(on-lock)}"></i><i class="lk" style="width:${pc(lock)}"></i><i class="off" style="width:${pc(off)}"></i></div>`:'';
  const badge=!ck?'':off?`<span class="gst bad">${off} offline</span>`:lock?`<span class="gst warn">${lock} locked</span>`:`<span class="gst ok">${on}/${ss.length} online</span>`;
  return `<div class="gtile ${gc?'tg':''}" draggable="true" data-dg="${esc(g.name)}" data-opg="${esc(g.name)}" style="--d:${i*25}ms;--tg:${gc||'transparent'};--av:${av}" title="Drag a server here to move it into ${esc(g.name)}; drag the group to change the order">
    <span class="gav">${g.icon?`<span class="gemo">${esc(g.icon)}</span>`:esc(initials(g.name))}</span>
    <div class="tbody2"><div class="tname"><span class="tn">${esc(g.name)}</span>${badge}</div><div class="tsub">${meta}</div>${health}</div>
    <span class="gchev">${ic('chev',16)}</span></div>`}
// why a server is not usable, in a few words: offline (host down) is not the same as a refused SSH port or a failed login
function offWhy(s){const e=String(s.error||'');if(s.state==='no_access')return ['No access',e||'docker needs sudo or the docker group'];if(s.state==='error')return ['Error',e||'check failed'];
  const r=[[/could not resolve|name or service not known|nodename nor servname/i,'Unknown host','the name does not resolve (DNS)'],[/timed out|no route to host|network is unreachable|host is down/i,'Offline','the server does not answer'],
    [/connection refused/i,'SSH refused','the server is up but SSH is not listening'],[/permission denied|authentication|too many authentication/i,'Login failed','SSH key / password not accepted'],
    [/host key verification failed|remote host identification has changed/i,'Host key changed','the server\'s key is not the one you trusted'],[/connection (reset|closed)|kex_exchange|broken pipe/i,'Unreachable','the connection was dropped']];
  for(const [re,l,t] of r)if(re.test(e))return [l,t];return ['Unreachable',e||'not reachable']}
function stile(s,i){
  const pm=S.page==='pm2',st=pm&&s.state!=='unreachable'?'ok':s.state,off=pm?s.state==='unreachable':OFF.includes(s.state),m=s.m||{},c=counts(s),ps=pm?pmSum(s.name):null;
  let sub;
  if(notChecked(s))return `<div class="stile st-unknown ${s.tag&&s.tag.c?'tg':''} ${S.sel&&S.sel.has(s.name)?'picked':''}" draggable="true" data-ds="${esc(s.name)}" data-open="${esc(s.name)}" style="--d:${i*25}ms;--tg:${tagCol(s.tag)}" title="${esc(s.name)} · ${esc(s.host||'')} · not checked">
    <span class="tic">${ic('server',17)}</span>
    <div class="tbody2"><div class="tname"><span class="tn">${esc(s.name)}</span>${cpBtn(ipOf(s.host),'IP')}${tagChip(s.tag)}${s.protected?`<span class="shield" title="Protected: changes ask you to type the server name">${ic('shield',12)}</span>`:''}</div><div class="tsub dim"><span class="nck" title="Status check is off: this server is checked only when you open it">Not checked</span> · <span class="mono">${esc(String(s.host||'').split('@').pop()||'')}</span></div></div>
    <button class="icon-btn kp ${s.keep?'on':''}" ${OD?'style="display:none"':''} data-keep="${esc(s.name)}" title="${s.keep?'Always connected':'Click to keep it connected all the time'}">${ic('plug',15)}</button>
    <button class="icon-btn x" data-menu="${esc(s.name)}" title="Edit, move to group, protect, remove">${ic('more',15)}</button></div>`;
  if(off){const w=offWhy(s);sub=`<span class="bad" title="${esc(s.error||'')}">${esc(w[0])}</span> · ${esc(w[1])}`}
  else if(st==='need_password')sub=`<span class="warn">${ic('lock',11)} Locked</span> · click to unlock with sudo`;
  else if(pm)sub=ps?`<span class="ok">${ps.on} online</span> · ${ps.all-ps.on} stopped${ps.locked?` · <span class="warn">${ps.locked} locked</span>`:''}`:m.pm2?'loading…':'No PM2 running';
  else sub=c?`<span class="ok">${c.run} running</span> · ${c.all-c.run} stopped`:m.hasdocker===false?'Docker not installed':'loading…';
  const bar=(p,l)=>{if(p==null)return'';p=clamp(p);return `<i title="${l} ${p}%"><b style="height:${p}%;background:${pcol(p)}"></b></i>`};
  return `<div class="stile st-${st} ${off?'off':''} ${s.tag&&s.tag.c?'tg':''} ${S.sel&&S.sel.has(s.name)?'picked':''}" draggable="true" data-ds="${esc(s.name)}" data-open="${esc(s.name)}" style="--d:${i*25}ms;--tg:${tagCol(s.tag)}" title="${esc(s.name)} · ${esc(s.host||'')}">
    <span class="tic">${ic('server',17)}</span>
    <div class="tbody2"><div class="tname"><span class="tn">${esc(s.name)}</span>${cpBtn(ipOf(s.host),'IP')}${tagChip(s.tag)}${s.protected?`<span class="shield" title="Protected: changes ask you to type the server name">${ic('shield',12)}</span>`:''}</div><div class="tsub">${sub}</div></div>
    ${off?'':`<span class="tmeters" title="CPU · Memory · Disk">${bar(cpuPct(m),'CPU')}${bar(m.mem,'Memory')}${bar(m.disk,'Disk')}</span>`}
    <button class="icon-btn kp ${s.keep?'on':''}" ${OD?'style="display:none"':''} data-keep="${esc(s.name)}" title="${s.keep?'Always connected: the SSH connection stays open all the time (fast). Click to connect only when needed':'Connects only when needed and closes 20s after. Click to keep it connected all the time'}">${ic('plug',15)}</button>
    <button class="icon-btn x" data-menu="${esc(s.name)}" title="Edit, move to group, protect, remove">${ic('more',15)}</button></div>`}
function card(s,i){
  const pm=S.page==='pm2',st=pm&&s.state!=='unreachable'?'ok':s.state;
  const off=pm?s.state==='unreachable':OFF.includes(s.state),m=s.m||{},c=counts(s),cpu=cpuPct(m),ps=pm?pmSum(s.name):null;
  const meta=[m.os&&esc(m.os),pm?(m.pm2&&'pm2 ×'+m.pm2):(m.ver&&'docker '+esc(m.ver)),m.nproc&&m.nproc+' vCPU',m.uptime&&'up '+fmtUp(m.uptime)].filter(Boolean);
  let foot;
  if(pm)foot=ps&&!ps.all&&!ps.locked?`<div class="cbar none"></div><div class="sc-foot"><span>No PM2 processes</span></div>`:ps?`<div class="cbar"><i style="width:${ps.all?ps.on/ps.all*100:0}%"></i></div><div class="sc-foot"><span><b>${ps.on}</b> online</span><span><b>${ps.all-ps.on}</b> stopped</span>${ps.locked?`<span style="color:var(--warn)">${ic('lock',12)} ${ps.locked} locked</span>`:''}</div>`
    :`<div class="cbar none"></div><div class="sc-foot"><span>${m.pm2?`<b>${m.pm2}</b> PM2 daemon${m.pm2==1?'':'s'} · loading…`:'No PM2 running'}</span></div>`;
  else foot=c?`<div class="cbar"><i style="width:${c.all?c.run/c.all*100:0}%"></i></div><div class="sc-foot"><span><b>${c.run}</b> running</span><span><b>${c.all-c.run}</b> stopped</span></div>`
    :m.hasdocker===false?`<div class="cbar none"></div><div class="sc-foot"><span>Docker not installed</span></div>`
    :`<div class="cbar none"></div><div class="sc-foot">${s.state==='need_password'?`<span style="color:var(--warn)">${ic('lock',13)} Click to unlock with sudo password</span>`:'<span>container counts loading…</span>'}</div>`;
  return `<div class="scard st-${st} ${off?'off':''}" data-open="${esc(s.name)}" style="--d:${i*55}ms">
    <div class="sc-top"><span class="pulse"></span><div class="grow" style="min-width:0"><div class="sc-name">${esc(s.name)}${s.protected?` <span class="shield" title="Protected: changes ask you to type the server name">${ic('shield',13)}</span>`:''}</div><div class="sc-host">${esc(s.host||'')}</div></div>
      <span class="tag">${st==='need_password'?ic('lock',11):''}${STATE[st]||st}</span>
      <button class="icon-btn x" data-menu="${esc(s.name)}" title="Move to group / remove server">${ic('more',16)}</button></div>
    ${off?`<div class="sc-err">${esc(s.error||'Not reachable')}</div><div class="mut small">Check VPN / firewall / SSH</div>`:`
    <div class="rings">${ring(cpu,'CPU')}${ring(m.mem,'MEMORY')}${ring(m.disk,'DISK')}</div>${foot}`}
    ${meta.length?`<div class="sc-meta">${meta.map(x=>`<span class="pill">${x}</span>`).join('')}</div>`:''}
  </div>`}
let menuAt=0;
$('#home').addEventListener('pointerdown',e=>{const mn=e.target.closest('[data-menu]');if(!mn||e.button!==0)return;
  e.preventDefault();e.stopPropagation();menuAt=Date.now();serverMenu(mn.dataset.menu)},true);
$('#home').addEventListener('click',async e=>{
  if(Date.now()-menuAt<1500){e.stopPropagation();return}
  const kp=e.target.closest('[data-keep]');if(kp){e.stopPropagation();return toggleKeep(kp.dataset.keep)}
  const mn=e.target.closest('[data-menu]'),ga=e.target.closest('[data-gact]'),ad=e.target.closest('[data-addg]'),op=e.target.closest('[data-open]');
  if(mn){e.stopPropagation();return serverMenu(mn.dataset.menu)}
  const hcb=e.target.closest("[data-hcb]");if(hcb){if(hcb.dataset.hcb==='now')$('#hrefresh').click();else openSettings().then(()=>{const b=[...document.querySelectorAll('.snav [data-sn]')].find(x=>/Connections/.test(x.title));if(b)b.click()});return}
  const wl=e.target.closest('[data-wl]');if(wl){if(wl.dataset.wl==='import')openServerIO();else document.querySelector('#ptabs [data-pg="k8s"]').click();return}
  const og=e.target.closest('[data-opg]');if(og){S.hgroup=og.dataset.opg;S.hq='';renderHome(true);window.scrollTo(0,0);return}
  const ws=e.target.closest('[data-wst]');if(ws&&!e.target.closest('[data-open]')){S.hstate=ws.dataset.wst;renderHome(true);return}
  if(e.target.closest('[data-hclr]')){S.hstate=null;renderHome(true);return}
  const gb=e.target.closest('[data-gback]');if(gb){S.hgroup=gb.dataset.gback||null;renderHome(true);return}
  if(ga){const g=ga.dataset.g,a=ga.dataset.gact;
    if(a==='col'){S.gcol[S.page+':'+g]=!S.gcol[S.page+':'+g];renderHome(true)}
    else if(a==='up')layoutOp('group_up',{group:g});
    else if(a==='add')addServer(g);
    else if(a==='run'){const G=S.layout.groups.find(x=>x.name===g);openRun(G?gAll(S.layout,G):[])}
    else if(a==='sub')newGroup(g);
    else if(a==='gmove')groupMoveMenu(ga,g);
    else if(a==='style')styleGroup(g);
    else if(a==='ren')renameGroup(g);
    else if(a==='del'){const G=S.layout.groups.find(x=>x.name===g)||{},ns=subsOf(S.layout,g).length;
      if(await confirmBox(`Delete ${G.parent?'subgroup':'group'} <b>${esc(g)}</b>? Its servers move to <b>${esc(G.parent||'Ungrouped')}</b>${ns?` and its ${ns} subgroup${ns==1?'':'s'} ${G.parent?`move${ns==1?'s':''} into <b>${esc(G.parent)}</b>`:`become${ns==1?'s a':''} normal group${ns==1?'':'s'}`}`:''} — nothing changes on the servers.`,'Delete '+(G.parent?'subgroup':'group'),true)){
        await layoutOp('group_delete',{group:g}).catch(()=>{});if(S.hgroup===null||S.hgroup===g){S.hgroup=G.parent||null;renderHome(true)}}}
    return}
  if(ad)return addServer(ad.dataset.addg);
  if(S.sel&&op){e.preventDefault();e.stopPropagation();const n=op.dataset.open;S.sel.has(n)?S.sel.delete(n):S.sel.add(n);op.classList.toggle('picked',S.sel.has(n));selBar();return}
  if(op&&(e.ctrlKey||e.metaKey)&&!EMBED){e.preventDefault();return wtOpen(op.dataset.open)}
  if(op){const s=S.fleet.find(x=>x.name===op.dataset.open);
    if(S.page==='pm2'){if(s&&s.state==='unreachable'){toast(`<b>${esc(s.name)}</b>: ${esc(s.error||'offline')}`,'bad',6000);return}return wtOpen(op.dataset.open)}
    if(s&&OFF.includes(s.state)){toast(`<b>${esc(s.name)}</b>: ${esc(s.error||STATE[s.state])}`,'bad',6000);return}
    if(s&&s.state==='need_password'&&!s.unlocked&&!await askSudo(s.name))return;
    wtOpen(op.dataset.open)}
});
async function toggleKeep(name){const s=S.fleet.find(x=>x.name===name);if(!s)return;const on=!s.keep;
  try{await api('/api/keep',{server:name,on});for(const x of S.fleet)if(x.name===name)x.keep=on;renderHome(true);
    toast(on?`${ic('plug',14)} <b>${esc(name)}</b> stays connected all the time`:`<b>${esc(name)}</b> connects only when needed now`,'ok')}catch(e){toast(esc(e.message),'bad')}}

// ---------- group colour & icon ----------
const GEMO=['🚀','🔥','🟢','🟡','🔴','🔵','🧪','🛠️','💾','🌐','☁️','🏢','🏠','🔒','⚡','📦','🐳','🧩','💼','🎯','⭐','🛒','📊','🇮🇳'];
function styleGroup(name){const g=(S.layout.groups||[]).find(x=>x.name===name);if(!g)return;let c=g.color||'',icn=g.icon||'';
  modal(`<div class="form"><h3><span class="bigic" style="width:36px;height:36px;border-radius:11px">${ic('tagi',18)}</span> Colour & icon · ${esc(name)}</h3>
    <label>Colour</label><div class="swrow" id="gs_c">${['',...Object.keys(TAGC)].map(k=>`<button class="sw ${k?'':'none'} ${k===c?'on':''}" data-c="${k}" style="--tg:${k?TAGC[k]:'transparent'}" title="${k||'No colour'}"></button>`).join('')}</div>
    <label>Icon</label><div class="emgrid" id="gs_e"><button class="emb ${icn?'':'on'}" data-e="" title="Folder (default)">${ic('folder',16)}</button>${GEMO.map(x=>`<button class="emb ${x===icn?'on':''}" data-e="${x}">${x}</button>`).join('')}</div>
    <div class="row" style="margin-top:10px;gap:8px;align-items:center"><span class="small dim">or type / paste any emoji:</span><input id="gs_cu" maxlength="8" style="width:80px;flex:none" value="${icn&&!GEMO.includes(icn)?esc(icn):''}"></div>
    <div class="row end" style="margin-top:10px"><span id="gs_err" class="err grow"></span><button class="btn ghost" id="mno">Cancel</button><button class="btn primary" id="myes">${ic('check',14)} Save</button></div></div>`);
  $$('#gs_c [data-c]').forEach(b=>b.onclick=()=>{c=b.dataset.c;$$('#gs_c [data-c]').forEach(x=>x.classList.toggle('on',x===b))});
  $$('#gs_e [data-e]').forEach(b=>b.onclick=()=>{icn=b.dataset.e;$('#gs_cu').value='';$$('#gs_e [data-e]').forEach(x=>x.classList.toggle('on',x===b))});
  $('#gs_cu').oninput=e=>{icn=e.target.value.trim();$$('#gs_e [data-e]').forEach(x=>x.classList.toggle('on',x.dataset.e===icn))};
  $('#mno').onclick=closeModal;
  $('#myes').onclick=async()=>{try{const j=await api('/api/layout',{page:S.page,op:'group_style',group:name,color:c,icon:icn});applyPage(j);closeModal();renderHome(true)}catch(e){$('#gs_err').textContent=e.message}}}

// ---------- drag & drop on the home page ----------
let dropEl=null;
function dropTarget(e){const d=S.drag;if(!d||!S.layout)return null;
  const g=e.target.closest('[data-dg]'),bk=e.target.closest('[data-gback]'),ug=e.target.closest('[data-dropg]');
  if(d.t==='s'){if(g)return{el:g,group:g.dataset.dg};if(bk)return{el:bk,group:bk.dataset.gback||''};if(ug)return{el:ug,group:''};return null}
  if(!g||g.dataset.dg===d.name)return null;
  const G=S.layout.groups,a=G.find(x=>x.name===d.name),b=G.find(x=>x.name===g.dataset.dg);
  if(!a||!b||(a.parent||'')!==(b.parent||''))return null;
  const lvl=G.filter(x=>(x.parent||'')===(a.parent||'')),ia=lvl.indexOf(a),ib=lvl.indexOf(b);
  return{el:g,before:ia<ib?((lvl[ib+1]||{}).name||''):b.name}}
function dndEnd(){S.drag=null;document.body.classList.remove('dnd');if(dropEl){dropEl.classList.remove('dropok');dropEl=null}
  if(S.homeDirty&&$('#modal').classList.contains('hidden')){S.homeDirty=false;renderHome(true)}}
$('#home').addEventListener('dragstart',e=>{const sv=e.target.closest('[data-ds]'),gg=e.target.closest('[data-dg]');
  if(sv){const n=sv.dataset.ds;S.drag={t:'s',names:S.sel&&S.sel.has(n)?[...S.sel]:[n]}}else if(gg)S.drag={t:'g',name:gg.dataset.dg};else return;
  e.dataTransfer.effectAllowed='move';try{e.dataTransfer.setData('text/plain',S.drag.names?S.drag.names.join(','):S.drag.name)}catch(_){}
  setTimeout(()=>document.body.classList.add('dnd'))});
$('#home').addEventListener('dragover',e=>{const t=dropTarget(e);if(dropEl&&(!t||t.el!==dropEl)){dropEl.classList.remove('dropok');dropEl=null}
  if(!t)return;e.preventDefault();e.dataTransfer.dropEffect='move';if(!dropEl){dropEl=t.el;dropEl.classList.add('dropok')}});
$('#home').addEventListener('drop',async e=>{const t=dropTarget(e),d=S.drag;if(!t||!d)return dndEnd();e.preventDefault();dndEnd();
  if(d.t==='g')return layoutOp('group_move',{group:d.name,before:t.before}).catch(()=>{});
  const L=S.layout,inG=n=>t.group?((L.groups.find(x=>x.name===t.group)||{servers:[]}).servers.includes(n)):L.ungrouped.includes(n),names=d.names.filter(n=>!inG(n));
  if(!names.length)return;
  try{await layoutOp('move_many',{servers:names,group:t.group});if(S.sel)S.sel.clear();renderHome(true);
    toast(`${names.length>1?names.length+' servers':esc(names[0])} → <b>${esc(t.group||'Ungrouped')}</b>`,'ok')}catch(_){}});
$('#home').addEventListener('dragend',dndEnd);

// ---------- select several servers on the home page ----------
function selMode(on){S.sel=on?new Set():null;renderHome(true);selBar()}
addEventListener('keydown',e=>{if(e.key==='Escape'&&!e.defaultPrevented&&S.sel&&$('#modal').classList.contains('hidden')&&!LOCKUI)selMode(false)});
function selBar(){let b=$('#selbar');if(EMBED||!S.sel||S.view!=='home'){if(b)b.remove();$('#sbmm')?._close();return}
  if(!b){b=document.createElement('div');b.id='selbar';document.body.appendChild(b)}
  const n=S.sel.size,L=S.layout||{groups:[]},dis=n?'':'disabled',names=[...S.sel];
  b.innerHTML=`<span class="small"><b style="font-size:14px">${n}</b> selected</span><span class="sep"></span>
    <button class="btn ghost sm" id="sb_move" ${dis} title="Move the selected servers to a group">${ic('folder',13)} Move to… ▾</button>
    <button class="btn ghost sm" id="sb_con" ${dis} title="Connect to the selected servers">${ic('plug',13)} Connect</button><button class="btn ghost sm" id="sb_dis" ${dis} title="Close the SSH connection of the selected servers">${ic('x',13)} Disconnect</button>
    <button class="btn ghost sm" id="sb_kon" ${dis} ${OD?'style="display:none"':''} title="Keep their SSH connection open all the time">${ic('plug',13)} Always connected</button>
    <button class="btn ghost sm" id="sb_koff" ${dis} ${OD?'style="display:none"':''} title="Connect only when needed">Connect when needed</button>
    <span class="swrow" id="sb_tag" title="Colour label">${['',...Object.keys(TAGC)].map(c=>`<button class="sw ${c?'':'none'}" data-tc="${c}" style="--tg:${c?TAGC[c]:'transparent'}" title="${c?'Colour label: '+c:'Remove colour label'}" ${dis}></button>`).join('')}</span>
    <button class="btn ghost sm" id="sb_rm" style="color:var(--bad)" ${dis}>${ic('x',13)} Remove from page</button><span class="sep"></span>
    <button class="btn ghost sm" id="sb_all">Select all</button><button class="btn primary sm" id="sb_done">Done</button>`;
  const after=(msg)=>{renderHome(true);toast(msg,'ok')};
  $('#sb_done').onclick=()=>selMode(false);
  $('#sb_all').onclick=()=>{const vis=$$('#home [data-ds]').map(x=>x.dataset.ds);const all=vis.every(x=>S.sel.has(x));vis.forEach(x=>all?S.sel.delete(x):S.sel.add(x));renderHome(true)};
  $('#sb_move').onclick=e=>sbMoveMenu(e.currentTarget);
  const keep=async on=>{let ok=0;for(const x of names){try{await api('/api/keep',{server:x,on});ok++;for(const f of S.fleet)if(f.name===x)f.keep=on}catch(err){toast(esc(err.message),'bad')}}
    after(on?`${ok} server${ok==1?'':'s'} always connected`:`${ok} server${ok==1?'':'s'} connect only when needed`)};
  $('#sb_con').onclick=()=>connMany(names,true);$('#sb_dis').onclick=()=>connMany(names,false);$('#sb_kon').onclick=()=>keep(true);$('#sb_koff').onclick=()=>keep(false);
  $$('#sb_tag [data-tc]').forEach(x=>x.onclick=async()=>{const c=x.dataset.tc;for(const nm of names){const f=S.fleet.find(z=>z.name===nm)||{};
      try{const j=await api('/api/tag',{server:nm,c,l:(f.tag&&f.tag.l)||''});for(const z of S.fleet)if(z.name===nm)z.tag=j.tag}catch(err){toast(esc(err.message),'bad')}}
    if(typeof wtRender==='function')wtRender();after(c?`Colour label set on ${names.length} server${names.length==1?'':'s'}`:'Colour label removed')});
  $('#sb_rm').onclick=async()=>{if(!await confirmBox(`Remove <b>${names.length}</b> server${names.length==1?'':'s'} from the ${PGT[S.page]} page? Nothing changes on the servers — you can add them back any time.`,'Remove',true))return;
    try{await layoutOp('remove_many',{servers:names});S.sel.clear();after(`${names.length} server${names.length==1?'':'s'} removed from the ${PGT[S.page]} page`)}catch(_){}}}
// a real menu (not a native <select>): the bar is rebuilt on every refresh, which broke an open dropdown
// and picked whatever group the mouse was over
function sbMoveMenu(btn){treeMenu(btn,'Ungrouped',null,async g=>{const names=[...(S.sel||[])];if(!names.length)return;
  try{await layoutOp('move_many',{servers:names,group:g});S.sel&&S.sel.clear();renderHome(true);toast(`${names.length} server${names.length==1?'':'s'} → <b>${esc(g||'Ungrouped')}</b>`,'ok')}catch(_){}})}
// "Move to…" of a group: every group except itself and its own subgroups
function groupMoveMenu(btn,name){const L=S.layout||{groups:[]},cur=(L.groups.find(x=>x.name===name)||{}).parent||'';
  treeMenu(btn,'Top level (no parent group)',g=>g.name!==name&&!gPath(L,g.name).includes(name),async to=>{if(to===cur)return;
    try{await layoutOp('group_parent',{group:name,parent:to});S.hgroup=name;renderHome(true);toast(`<b>${esc(name)}</b> → ${to?`inside <b>${esc(gPath(S.layout,to).join(' › '))}</b>`:'top level'}`,'ok')}catch(_){}},cur)}
function treeMenu(btn,rootLabel,filt,pick,cur){if($('#sbmm')){$('#sbmm')._close();return}const L=S.layout||{groups:[]};
  const m=document.createElement('div');m.className='wtmenu';m.id='sbmm';m.style.cssText='max-height:min(60vh,420px);overflow:auto';
  const o=(v,t,d)=>`<button data-g="${esc(v)}" style="padding-left:${10+(d||0)*16}px${cur!=null&&v===cur?';color:var(--at);font-weight:650':''}" title="${esc(gPath(L,v).join(' › ')||rootLabel)}">${ic('folder',13)} ${t}${cur!=null&&v===cur?' <span class="dim small" style="margin-left:auto">current</span>':''}</button>`;
  const tr=gTree(L).filter(({g})=>!filt||filt(g));
  m.innerHTML=o('',rootLabel)+(tr.length?'<div class="wtsep"></div>':'')+tr.map(({g,depth})=>o(g.name,esc(g.name),depth)).join('');
  document.body.appendChild(m);const r=btn.getBoundingClientRect(),mr=m.getBoundingClientRect();
  m.style.left=Math.max(8,Math.min(r.left,innerWidth-mr.width-8))+'px';m.style.top=(r.top-mr.height-6>=8?r.top-mr.height-6:Math.min(r.bottom+6,innerHeight-mr.height-8))+'px';
  const close=()=>{m.remove();removeEventListener('pointerdown',off,true);removeEventListener('keydown',esc_,true)};
  m._close=close;const off=e=>{if(!m.contains(e.target)&&!btn.contains(e.target))close()};
  const esc_=e=>{if(e.key==='Escape'){e.preventDefault();e.stopPropagation();close()}};
  setTimeout(()=>{addEventListener('pointerdown',off,true);addEventListener('keydown',esc_,true)});
  m.onclick=e=>{const b=e.target.closest('[data-g]');if(!b)return;close();pick(b.dataset.g)}}
async function layoutOp(op,extra){
  try{const j=await api('/api/layout',{page:S.page,op,...extra});applyPage(j);renderHome(true);return j}
  catch(e){toast(esc(e.message),'bad');throw e}}
function groupSelect(sel){const L=S.layout||{groups:[]};
  const o=({g,depth})=>`<option value="${esc(g.name)}" ${g.name===sel?'selected':''}>${'\u00a0\u00a0\u00a0'.repeat(depth)}${depth?'› ':''}${esc(g.name)}</option>`;
  return `<select id="as_group" style="width:100%"><option value="">Ungrouped</option>${gTree(L).map(o).join('')}<option value="__new">+ New group…</option></select>
    <input id="as_gnew" class="hidden" placeholder="New group name, e.g. Production" style="margin-top:8px">`}
function wireGroupSelect(){$('#as_group').onchange=e=>{$('#as_gnew').classList.toggle('hidden',e.target.value!=='__new');if(e.target.value==='__new')$('#as_gnew').focus()}}
function groupValue(){const v=$('#as_group').value;return v==='__new'?$('#as_gnew').value.trim():v}
function nameModal(title,label,val,okTxt){return new Promise(res=>{
  modal(`<div class="form"><h3><span class="bigic" style="width:36px;height:36px;border-radius:11px">${ic('folder',18)}</span> ${title}</h3>
    <label>${label}</label><input id="gname" value="${esc(val||'')}" placeholder="e.g. Production, Staging, Clients"><div id="gerr" class="err" style="margin-top:8px"></div>
    <div class="row end" style="margin-top:6px"><button class="btn ghost" id="mno">Cancel</button><button class="btn primary" id="myes">${okTxt}</button></div></div>`);
  const go=()=>{const v=$('#gname').value.trim();if(!v){$('#gerr').textContent='Enter a name';return}closeModal();res(v)};
  $('#myes').onclick=go;$('#gname').onkeydown=e=>{if(e.key==='Enter')go()};$('#mno').onclick=()=>{closeModal();res(null)};$('#gname').focus();$('#gname').select()})}
async function newGroup(parent){parent=typeof parent==='string'?parent:'';
  const n=await nameModal(parent?`New subgroup in ${esc(parent)}`:`New group on ${PGT[S.page]} page`,parent?'Subgroup name':'Group name','',parent?'Create subgroup':'Create');
  if(n){try{await layoutOp('group_add',{group:n,parent})}catch(_){return}toast(`${parent?'Subgroup':'Group'} <b>${esc(n)}</b> created${parent?` in <b>${esc(parent)}</b>`:''} — open it and use <b>+</b> to add servers`,'ok')}}
async function renameGroup(g){const n=await nameModal('Rename group','New name',g,'Rename');if(n&&n!==g)layoutOp('group_rename',{group:g,to:n}).catch(()=>{})}
function serverMenu(name){
  const s=S.fleet.find(x=>x.name===name)||{name},L=S.layout||{groups:[],ungrouped:[]},cur=(L.groups.find(g=>g.servers.includes(name))||{}).name||'';
  const other=S.page==='pm2'?'docker':'pm2',k=(S.known||[]).find(x=>x.name===name),onOther=k&&k.pages.includes(other);
  modal(`<div class="form"><h3><span class="bigic" style="width:36px;height:36px;border-radius:11px">${ic('server',18)}</span> ${esc(name)}</h3>
    <div class="row" style="margin-top:-6px;gap:8px;align-items:center"><p class="mono small grow" style="margin:0">${esc(s.host||'')}</p>
      ${s.added?`<button class="btn sm" id="medit" title="Change host, user, port, key, jump host or name">${ic('edit',13)} Edit</button>`:`<span class="dim small" title="This server comes from ~/.ssh/config">edit in ~/.ssh/config</span>`}</div>
    <div class="row mconn" style="gap:8px;margin:6px 0 10px;align-items:center"><span style="color:var(--mut)">${ic('plug',15)}</span>
      <span class="small grow" id="mcst">SSH connection${s.keep?' · <span class="dim">kept open: it reconnects by itself after Disconnect</span>':''}</span>
      <button class="btn sm" id="mdisc" title="Close the SSH connection to this server and forget its sudo password and status. The next action connects from scratch.">${ic('x',13)} Disconnect</button>
      <button class="btn sm" id="mrecon" title="Close the SSH connection and connect again from scratch now">${ic('restart',13)} Reconnect</button></div>
    <div class="row" style="gap:8px;margin-top:4px"><button class="btn primary" id="mterm" style="flex:1;justify-content:center">${ic('term',15)} Terminal</button>${EMBED?'':`<button class="btn" id="mtab" style="flex:1;justify-content:center" title="Open this server in its own tab">${ic('plus',15)} Open in new tab</button>`}
      <button class="btn" id="mrun" style="flex:1;justify-content:center">${ic('play',13)} Run command</button><button class="btn" id="mdisk" style="flex:1;justify-content:center">${ic('disk',15)} Disk cleanup</button></div>
    <div class="row" style="gap:8px;margin-top:8px"><button class="btn" id="mfiles" style="flex:1;justify-content:center">${ic('folder',15)} Files</button><button class="btn" id="msvc" style="flex:1;justify-content:center">${ic('cpu',15)} Services</button><button class="btn" id="mdb" style="flex:1;justify-content:center">${ic('disk',15)} Databases</button><button class="btn" id="mtun" style="flex:1;justify-content:center" title="Open a port of this server on this computer (ssh -L)">${ic('link',15)} Port forward</button></div>
    <div class="row" style="gap:10px;margin-top:12px;align-items:center"><span class="shield">${ic('shield',18)}</span>
      <div class="grow small">${s.protected?'<b>Protected.</b> Restart, stop, delete, edit, cleanup… ask you to type the server name first.':'<b>Protect this server</b> (e.g. production): every change asks you to type its name first.'}</div>
      <button class="btn sm" id="mprot">${s.protected?'Remove protection':'Protect'}</button></div>
    <div class="row" style="gap:10px;margin-top:12px;align-items:center;flex-wrap:wrap"><span style="color:var(--mut)">${ic('tagi',16)}</span><span class="small" style="min-width:70px">Colour label</span>
      <div class="swrow" id="mtagc">${['',...Object.keys(TAGC)].map(c=>`<button class="sw ${c?'':'none'} ${(s.tag&&s.tag.c||'')===c?'on':''}" data-tc="${c}" style="--tg:${c?TAGC[c]:'transparent'}" title="${c||'No colour'}"></button>`).join('')}</div>
      <input id="mtagl" maxlength="14" placeholder="label, e.g. PROD" value="${esc((s.tag&&s.tag.l)||'')}" style="width:150px;flex:none"><button class="btn sm" id="mtags">${ic('check',13)} Save</button></div>
    <label>Group on ${PGT[S.page]} page</label>${groupSelect(cur)}
    <div class="row end" style="margin-top:4px"><button class="btn primary" id="mmove">${ic('check',14)} Move</button></div>
    <div class="msep"></div>
    <div class="row" style="flex-wrap:wrap;gap:8px">
      <button class="btn" id="mother">${ic(other==='pm2'?'bolt':'box',14)} Move to ${PGT[other]} page</button>
      <span class="grow"></span><button class="btn danger" id="mrm">${ic('x',14)} Remove from ${PGT[S.page]} page</button></div>
    ${s.added?`<div class="row end" style="margin-top:8px"><button class="btn ghost" id="mforget" style="color:var(--bad)">Forget this server completely</button></div>`:''}
    <div class="row end" style="margin-top:10px"><button class="btn ghost" id="mno">Close</button></div></div>`);
  const conn=async re=>{const b=$(re?'#mrecon':'#mdisc'),h=b.innerHTML;$('#mdisc').disabled=$('#mrecon').disabled=true;b.innerHTML=`<span class="spin"></span> ${re?'Connecting…':'Closing…'}`;
    try{const j=await api('/api/disconnect',{server:name,...(re?{reconnect:1}:{})});
      if(j.entry){const i=S.fleet.findIndex(x=>x.name===name);if(i>=0)S.fleet[i]={...S.fleet[i],...j.entry}}
      const pw=j.forgot_sudo?' · sudo password forgotten':'';
      if(!re){toast(`Disconnected <b>${esc(name)}</b>${pw} — the next action connects from scratch`,'ok',5000);if($('#mcst'))$('#mcst').innerHTML=`SSH connection · <b>closed</b>${pw}`}
      else{const ok=j.state&&j.state!=='unreachable';toast(ok?`Reconnected <b>${esc(name)}</b> in ${(j.ms/1000).toFixed(1)} s${pw}`:`Could not reconnect <b>${esc(name)}</b>: ${esc(j.error||j.state||'')}`,ok?'ok':'bad',6000);
        if($('#mcst'))$('#mcst').innerHTML=ok?`SSH connection · <b style="color:var(--ok)">new connection</b> (${(j.ms/1000).toFixed(1)} s)${pw}`:`SSH connection · <b style="color:var(--bad)" title="${esc(j.error||'')}">could not connect</b>`}
      S.homeDirty=true}
    catch(e){toast(esc(e.message),'bad')}
    if($('#mdisc')){$('#mdisc').disabled=$('#mrecon').disabled=false;b.innerHTML=h}};
  $('#mdisc').onclick=()=>conn(false);$('#mrecon').onclick=()=>conn(true);
  wireGroupSelect();$('#mno').onclick=closeModal;$('#mterm').onclick=()=>{closeModal();openTerm(name)};if($('#mtab'))$('#mtab').onclick=()=>{closeModal();wtOpen(name)};$('#mrun').onclick=()=>{closeModal();openRun([name])};$('#mdisk').onclick=()=>{closeModal();openDisk(name)};$('#mfiles').onclick=()=>{closeModal();openFiles(name)};$('#msvc').onclick=()=>{closeModal();openSvc(name)};$('#mdb').onclick=()=>{closeModal();openDb(name)};$('#mtun').onclick=()=>{closeModal();openTunnel(name)};
  let tc=(s.tag&&s.tag.c)||'';
  const saveTag=async()=>{try{const j=await api('/api/tag',{server:name,c:tc,l:$('#mtagl').value});for(const x of S.fleet)if(x.name===name)x.tag=j.tag;s.tag=j.tag;
      if(S.view==='home')renderHome(true);else renderLHead();if(typeof wtRender==='function')wtRender();toast(j.tag?`Label saved for <b>${esc(name)}</b>`:`Label removed from <b>${esc(name)}</b>`,'ok')}catch(e){toast(esc(e.message),'bad')}};
  $$('#mtagc [data-tc]').forEach(b=>b.onclick=()=>{tc=b.dataset.tc;$$('#mtagc [data-tc]').forEach(x=>x.classList.toggle('on',x===b));saveTag()});
  $('#mtags').onclick=saveTag;$('#mtagl').onkeydown=e=>{if(e.key==='Enter')saveTag()};
  $('#mprot').onclick=async()=>{const on=!s.protected;try{await api('/api/protect',{server:name,on});s.protected=on;
      for(const x of S.fleet)if(x.name===name)x.protected=on;closeModal();toast(on?`${ic('shield',14)} <b>${esc(name)}</b> is now protected`:`Protection removed from <b>${esc(name)}</b>`,'ok');
      if(S.view==='home')renderHome(true);else renderLHead()}catch(e){toast(esc(e.message),'bad')}};
  $('#mmove').onclick=async()=>{const g=groupValue();if($('#as_group').value==='__new'&&!g){$('#as_gnew').focus();return}closeModal();
    await layoutOp('move',{server:name,group:g}).catch(()=>{});toast(`${esc(name)} → <b>${esc(g||'Ungrouped')}</b>`,'ok')};
  $('#mrm').onclick=async()=>{closeModal();if(!await confirmBox(`Remove <b>${esc(name)}</b> from the ${PGT[S.page]} page? Nothing changes on the server — you can add it back any time.`,'Remove',true))return;
    await layoutOp('remove',{server:name}).catch(()=>{});toast(`${esc(name)} removed from ${PGT[S.page]} page`,'ok');if(S.view==='list')goHome()};
  $('#mother').onclick=async()=>{try{await api('/api/layout',{page:other,op:'add',server:name,group:''});closeModal();toast(`${esc(name)} moved to the <b>${PGT[other]}</b> page`,'ok');
    if(S.view==='list'){goHome();return}const j=await api('/api/servers',{page:S.page});applyPage(j);renderHome(true)}catch(e){toast(esc(e.message),'bad')}};
  $('#medit')&&($('#medit').onclick=()=>{closeModal();editServer(name)});
  $('#mforget')&&($('#mforget').onclick=async()=>{closeModal();
    if(await confirmBox(`Forget <b>${esc(name)}</b>? It is removed from all pages and from kubeock. Nothing changes on the server itself.`,'Forget',true)){
      try{await api('/api/server_remove',{name});toast(`${esc(name)} removed`,'ok')}catch(err){toast(esc(err.message),'bad')}loadHome()}});
}
async function editServer(name){
  let a;try{a=await api('/api/server_get',{name})}catch(e){toast(esc(e.message),'bad');return}
  let auth='key';
  modal(`<div class="form"><h3><span class="bigic" style="width:36px;height:36px;border-radius:11px">${ic('edit',18)}</span> Edit ${esc(name)}</h3>
    <div class="two"><div><label>Host / IP</label><input id="es_host" value="${esc(a.host)}"></div><div><label>Port</label><input id="es_port" value="${esc(a.port||22)}"></div></div>
    <div class="two" style="grid-template-columns:1fr 1fr"><div><label>Display name</label><input id="es_name" value="${esc(a.name)}"></div><div><label>SSH user</label><input id="es_user" value="${esc(a.user)}" placeholder="ubuntu"></div></div>
    <label>Authentication</label>
    <div class="seg" style="width:100%"><button data-auth="key" class="on" style="flex:1;justify-content:center">${ic('lock',14)} SSH key</button><button data-auth="pw" style="flex:1;justify-content:center">${ic('term',14)} Password</button></div>
    <div id="es_key_box"><label>Private key file (optional — your default keys are used if empty)</label><input id="es_key" value="${esc(a.key)}" placeholder="~/.ssh/my-server.pem"></div>
    <div id="es_pw_box" class="hidden"><label>SSH password</label><input id="es_pw" type="password">
      <div class="note" style="margin-top:10px;font-size:12.5px">Used <b>once</b> to add your SSH public key to the server. The password is never stored.</div></div>
    <label>Jump host <span class="dim">(optional)</span></label>
    <input id="es_jump" list="es_jumps" value="${esc(a.jump)}" placeholder="bastion   or   user@bastion.example.com:22" autocomplete="off">
    <datalist id="es_jumps">${(S.known||[]).filter(k=>k.name!==name).map(k=>`<option value="${esc(k.name)}">${esc(k.host||'')}</option>`).join('')}</datalist>
    <div class="note" style="margin-top:12px;font-size:12.5px">If you change the connection, Kubeock tests it before saving. Nothing changes on the server.</div>
    <div id="es_err" class="err" style="margin-top:10px"></div>
    <div class="row end" style="margin-top:8px"><button class="btn ghost" id="mno">Cancel</button><button class="btn primary" id="myes">${ic('check',15)} Save</button></div></div>`,true);
  $$('#mbox [data-auth]').forEach(b=>b.onclick=()=>{auth=b.dataset.auth;$$('#mbox [data-auth]').forEach(x=>x.classList.toggle('on',x===b));
    $('#es_key_box').classList.toggle('hidden',auth!=='key');$('#es_pw_box').classList.toggle('hidden',auth!=='pw')});
  $('#mno').onclick=closeModal;$('#es_host').focus();
  const go=async()=>{
    const d={old:name,name:$('#es_name').value.trim(),host:$('#es_host').value.trim(),port:$('#es_port').value.trim(),user:$('#es_user').value.trim(),
             key:auth==='key'?$('#es_key').value.trim():(a.key||''),password:auth==='pw'?$('#es_pw').value:'',jump:$('#es_jump').value.trim()};
    if(auth==='pw'&&!d.password){$('#es_err').textContent='Enter the SSH password';return}
    $('#myes').disabled=true;$('#es_err').innerHTML='<span class="spin"></span> <span class="mut">checking…</span>';
    try{const j=await api('/api/server_edit',d);closeModal();
      toast(j.renamed?`<b>${esc(name)}</b> renamed to <b>${esc(j.server)}</b>`:`<b>${esc(j.server)}</b> saved`,'ok');
      if(S.view==='list'&&S.fserver===name){if(j.renamed)goHome();else openServer(name)}else await loadHome();
    }catch(e){$('#es_err').textContent=e.message;$('#myes').disabled=false}};
  $('#myes').onclick=go;$$('#mbox input').forEach(i=>i.onkeydown=e=>{if(e.key==='Enter')go()});
}
let AS_DEF={user:'',key:'',port:''};
// ---------- import / export the server list ----------
function ioParse(txt,df){   // one server per line: name host [user] [port] [key]  (spaces or commas; user@host:port works)
  return txt.split(/\r?\n/).map(l=>l.trim()).filter(l=>l&&!l.startsWith('#')).map(l=>{
    const f=l.split(/\s*,\s*|\s+/).filter(Boolean);let [name,host,user,port,key]=f;
    if(f.length===1)host=name;
    const m=/^(?:([^@\s]+)@)?([^:\s]+)(?::(\d+))?$/.exec(host||'');
    if(m){host=m[2];if(m[1]&&!user)user=m[1];if(m[3]&&!port)port=m[3]}
    if(port&&!/^\d+$/.test(port)&&!key){key=port;port=''}                            // "name host user ~/.ssh/k.pem" / "name host 22 ~/k.pem"
    if(user&&/^\d+$/.test(user)&&!port){port=user;user=''}                           // "name host 2222"
    if(user&&/(\.pem|\.key|^~|\/)/.test(user)&&!key){key=user;user=''}               // "name host ~/.ssh/k.pem"
    if(f.length===1)name=host.split('.')[0];
    return {name,host,user:user||df.user,port:+(port||df.port||22),key:key||df.key}})}
function openServerIO(){let items=null,checked=null;
  modal(`<div class="form"><h3><span class="bigic" style="width:36px;height:36px;border-radius:11px">${ic('upload',18)}</span> Import / Export servers</h3>
    <div class="dbsec"><b>Export</b><p class="small mut" style="margin:4px 0 10px">Every server with its host, user, port, key file path, jump host, page and group, as one <code>.json</code> file. Servers from <code>~/.ssh/config</code> are included too. Passwords are never in it; key files are referenced by path only, so copy them to <code>~/.ssh/</code> on the other computer yourself.</p>
      <a class="btn primary" id="io_exp" style="text-decoration:none" href="/export_servers?t=${encodeURIComponent(TOKEN)}" download>${ic('download',15)} Download servers file</a></div>
    <div class="dbsec" style="margin-top:12px"><b>Import</b><p class="small mut" style="margin:4px 0 10px">A file exported from kubeock, or paste one server per line: <code>name host [user] [port] [key]</code> (spaces or commas; <code>user@host:port</code> works too). Empty user / port / key use your defaults. Servers whose name already exists are skipped.</p>
      <div class="row" style="gap:8px;flex-wrap:wrap"><label class="btn" style="cursor:pointer">${ic('folder',15)} Choose file…<input type="file" id="io_file" accept=".json,.txt,.csv,application/json,text/plain" class="hidden"></label><span class="dim small" id="io_fname"></span></div>
      <textarea id="io_paste" spellcheck="false" placeholder="prod-api   10.0.0.12   ubuntu   22   ~/.ssh/prod.pem&#10;staging    deploy@10.0.0.20:2222&#10;web-1, 10.0.1.5" style="width:100%;min-height:96px;margin-top:10px;font:12.5px var(--mono);background:rgba(8,10,18,.7);border:1px solid var(--line2);border-radius:10px;padding:8px 12px;color:var(--fg);resize:vertical"></textarea>
      <div id="io_prev" style="margin-top:10px"></div></div>
    <div id="io_err" class="err" style="margin-top:10px"></div>
    <div class="row end" style="margin-top:8px"><button class="btn ghost" id="mno">Close</button><button class="btn" id="io_check">${ic('search',15)} Check</button><button class="btn primary hidden" id="myes">${ic('check',15)} Import</button></div></div>`,true);
  $('#mno').onclick=closeModal;
  const err=t=>{$('#io_err').textContent=t||''};
  const read=async()=>{
    const txt=$('#io_paste').value.trim();if(!txt)throw new Error('Choose a file or paste some servers first');
    if(/^[\[{]/.test(txt)){let j;try{j=JSON.parse(txt)}catch(_){throw new Error('This is not a valid Kubeock servers file (bad JSON)')}
      const a=Array.isArray(j)?j:j.servers;if(!Array.isArray(a))throw new Error('No "servers" list in this file');return a}
    return ioParse(txt,(await api('/api/defaults',{})).defaults)};
  const count=()=>{const k=$$('#io_prev input:checked').length;$('#myes').innerHTML=ic('check',15)+` Import ${k} server${k===1?'':'s'}`;$('#myes').disabled=!k};
  const check=async()=>{err('');try{items=await read()}catch(e){err(e.message);return}
    $('#io_prev').innerHTML='<span class="spin"></span> <span class="mut">checking…</span>';
    try{checked=(await api('/api/servers_import',{servers:items,check:1,page:S.page})).result}catch(e){$('#io_prev').innerHTML='';err(e.message);return}
    const n=checked.filter(r=>r.status==='new').length;
    $('#io_prev').innerHTML=`<div class="fblist" style="max-height:34vh">${checked.map((r,i)=>`<div class="dbrow" style="grid-template-columns:22px minmax(110px,1fr) minmax(120px,1fr) minmax(150px,1.4fr)">
        <input type="checkbox" data-i="${i}" ${r.status==='new'?'checked':'disabled'}><span class="mono" title="${esc(r.name)}"><b>${esc(r.name||'(no name)')}</b></span>
        <span class="mono dim small" style="overflow:hidden;text-overflow:ellipsis;white-space:nowrap" title="${esc((r.user?r.user+'@':'')+r.host)}">${esc((r.user?r.user+'@':'')+r.host)}</span>
        <span class="small" style="white-space:normal;color:${r.status==='error'?'var(--bad)':r.status==='exists'?'var(--dim)':'var(--mut)'}">${r.status==='new'?esc((r.page==='pm2'?'PM2':'Docker')+(r.path&&r.path.length?' › '+r.path.join(' › '):(r.parent?' › '+r.parent:'')+(r.group?' › '+r.group:''))+(r.note?' · '+r.note:'')):esc(r.note)}</span></div>`).join('')}</div>
      <div class="small dim" style="margin-top:6px">${n} new · ${checked.filter(r=>r.status==='exists').length} already there · ${checked.filter(r=>r.status==='error').length} with problems. Connections are not tested now; unreachable servers show as offline.</div>`;
    $('#myes').classList.toggle('hidden',!n);count();
    $$('#io_prev input[type=checkbox]').forEach(c=>c.onchange=count)};
  $('#io_file').onchange=async e=>{const f=e.target.files[0];if(!f)return;if(f.size>2e6){err('File is too big');return}
    $('#io_fname').textContent=f.name;$('#io_paste').value=await f.text();check()};
  $('#io_paste').oninput=()=>{$('#myes').classList.add('hidden');$('#io_prev').innerHTML=''};
  $('#io_check').onclick=check;
  $('#myes').onclick=async()=>{const pick=$$('#io_prev input:checked').map(c=>checked[+c.dataset.i].name);if(!pick.length)return;
    $('#myes').disabled=true;err('');
    try{const j=await api('/api/servers_import',{servers:items,pick,page:S.page});closeModal();
      toast(`${j.added.length} server${j.added.length===1?'':'s'} imported`,'ok');await loadHome()}
    catch(e){err(e.message);$('#myes').disabled=false}}}

function addServer(group){
  let mode='existing',auth='key';
  const avail=(S.known||[]).filter(k=>!k.pages.includes(S.page));
  if(!avail.length)mode='new';
  modal(`<div class="form"><h3><span class="bigic" style="width:36px;height:36px;border-radius:11px">${ic('server',18)}</span> Add server to ${PGT[S.page]} page</h3>
    <div class="seg" style="width:100%"><button data-mode="existing" class="${mode==='existing'?'on':''}" style="flex:1;justify-content:center">${ic('list',14)} From my servers <span>${avail.length}</span></button><button data-mode="new" class="${mode==='new'?'on':''}" style="flex:1;justify-content:center">${ic('plus',14)} New server</button></div>
    <div id="as_ex" class="${mode==='existing'?'':'hidden'}">
      ${avail.length?`<label>Server <span class="dim">(from ~/.ssh/config or added before)</span></label>
      <div class="pick" id="as_pick">${avail.map((k,i)=>`<label class="pk"><input type="checkbox" value="${esc(k.name)}"><div><b>${esc(k.name)}</b><span class="mono">${esc(k.host||'')}</span></div>${k.pages.length?`<span class="pill" title="Adding it here removes it from the ${k.pages.map(p=>PGT[p]).join(', ')} page">moves from ${k.pages.map(p=>PGT[p]).join(', ')}</span>`:''}</label>`).join('')}</div>`
      :`<div class="note" style="margin-top:12px">All your servers are already on this page. Use <b>New server</b>.</div>`}
    </div>
    <div id="as_new" class="${mode==='new'?'':'hidden'}">
    <div class="two"><div><label>Host / IP</label><input id="as_host" placeholder="10.0.0.12"></div><div><label>Port</label><input id="as_port" value="22"></div></div>
    <div class="two" style="grid-template-columns:1fr 1fr"><div><label>Display name</label><input id="as_name" placeholder="prod-api"></div><div><label>SSH user</label><input id="as_user" placeholder="ubuntu"></div></div>
    <label>Authentication</label>
    <div class="seg" style="width:100%"><button data-auth="key" class="on" style="flex:1;justify-content:center">${ic('lock',14)} SSH key</button><button data-auth="pw" style="flex:1;justify-content:center">${ic('term',14)} Password</button></div>
    <div id="as_key_box"><label>Private key file (optional — your default keys are used if empty)</label><input id="as_key" placeholder="~/.ssh/my-server.pem"></div>
    <label class="small" style="display:flex;gap:8px;align-items:center;margin-top:10px;cursor:pointer;text-transform:none;letter-spacing:0"><input type="checkbox" id="as_def"> Remember this user, port and key for the next new server</label>
    <div id="as_pw_box" class="hidden"><label>SSH password</label><input id="as_pw" type="password">
      <div class="note" style="margin-top:10px;font-size:12.5px">Used <b>once</b> to add your SSH public key to the server (like <code>ssh-copy-id</code>). Afterwards no password is needed. The password is never stored.</div></div>
    <label>Jump host <span class="dim">(optional: only if this server is reachable just through another server / bastion)</span></label>
    <input id="as_jump" list="as_jumps" placeholder="bastion   or   user@bastion.example.com:22" autocomplete="off">
    <datalist id="as_jumps">${(S.known||[]).map(k=>`<option value="${esc(k.name)}">${esc(k.host||'')}</option>`).join('')}</datalist>
    </div>
    <label>Group</label>${groupSelect(group)}
    <div id="as_err" class="err" style="margin-top:10px"></div>
    <div class="row end" style="margin-top:8px"><button class="btn ghost" id="mno">Cancel</button><button class="btn primary" id="myes">${ic('check',15)} Add</button></div></div>`,true);
  wireGroupSelect();
  $$('#mbox [data-mode]').forEach(b=>b.onclick=()=>{mode=b.dataset.mode;$$('#mbox [data-mode]').forEach(x=>x.classList.toggle('on',x===b));
    $('#as_ex').classList.toggle('hidden',mode!=='existing');$('#as_new').classList.toggle('hidden',mode!=='new');$('#myes').innerHTML=ic('check',15)+(mode==='new'?' Test &amp; add':' Add');if(mode==='new')$('#as_host').focus()});
  $$('#mbox [data-auth]').forEach(b=>b.onclick=()=>{auth=b.dataset.auth;$$('#mbox [data-auth]').forEach(x=>x.classList.toggle('on',x===b));
    $('#as_key_box').classList.toggle('hidden',auth!=='key');$('#as_pw_box').classList.toggle('hidden',auth!=='pw')});
  $('#mno').onclick=closeModal;
  if(mode==='new')$('#myes').innerHTML=ic('check',15)+' Test &amp; add';
  api('/api/defaults',{}).then(j=>{const df=j.defaults;if(!$('#as_user'))return;   // pre-fill the saved defaults
    if(df.user&&!$('#as_user').value)$('#as_user').value=df.user;if(df.key&&!$('#as_key').value)$('#as_key').value=df.key;
    if(df.port&&$('#as_port').value==='22')$('#as_port').value=df.port;AS_DEF=df;$('#as_def').checked=!(df.user||df.key||df.port)}).catch(()=>{});
  const go=async()=>{
    const g=groupValue();if($('#as_group').value==='__new'&&!g){$('#as_err').textContent='Enter the new group name';return}
    if(mode==='existing'){const picked=$$('#as_pick input:checked').map(x=>x.value);if(!picked.length){$('#as_err').textContent='Tick at least one server';return}
      $('#myes').disabled=true;$('#as_err').innerHTML='<span class="spin"></span>';
      try{let j;for(const n of picked)j=await api('/api/layout',{page:S.page,op:'add',server:n,group:g});applyPage(j);closeModal();
        toast(`${picked.length} server${picked.length>1?'s':''} added${g?` to <b>${esc(g)}</b>`:''}`,'ok');renderHome();bgScan()}
      catch(e){$('#as_err').textContent=e.message;$('#myes').disabled=false}return}
    const d={name:$('#as_name').value,host:$('#as_host').value,port:$('#as_port').value,user:$('#as_user').value,
             key:auth==='key'?$('#as_key').value:'',password:auth==='pw'?$('#as_pw').value:'',jump:$('#as_jump').value.trim(),page:S.page,group:g};
    if(auth==='pw'&&!d.password){$('#as_err').textContent='Enter the SSH password';return}
    $('#myes').disabled=true;$('#as_err').innerHTML='<span class="spin"></span> <span class="mut">connecting…</span>';
    try{const j=await raw('/api/server_add',d);
      if(!j.ok){$('#as_err').textContent=j.error;$('#myes').disabled=false;return}
      if($('#as_def').checked){const pt=String(d.port||'').trim(),nd={user:d.user.trim(),key:auth==='pw'?(AS_DEF.key||''):d.key.trim(),port:pt==='22'?'':pt};
        try{await api('/api/defaults',{set:1,...nd})}catch(e){toast('Defaults not saved: '+esc(e.message),'bad')}}
      closeModal();toast(`<b>${esc(j.server)}</b> added`,'ok');await loadHome();
    }catch(e){$('#as_err').textContent=e.message;$('#myes').disabled=false}};
  $('#myes').onclick=go;$$('#as_new input').forEach(i=>i.onkeydown=e=>{if(e.key==='Enter')go()});
}

