// ---------- PM2 ----------
$$('#mseg .mi,#ptabs .mi').forEach(x=>x.innerHTML=ic(x.dataset.i,14));
const fmtB=b=>{if(b==null)return'–';const u=['B','KB','MB','GB','TB'];let i=0;while(b>=1024&&i<4){b/=1024;i++}return (i?b.toFixed(b<10?1:0):b)+' '+u[i]};
const pRun=p=>p.status==='online'||p.status==='launching';
const pKey=p=>p.user+'|'+p.home+'|'+p.id;
function applyMode(m){S.mode=m;$$('#mseg button').forEach(b=>b.classList.toggle('on',b.dataset.m===m));
  $('#lcomp').classList.toggle('hidden',m==='pm2');$('#pmusers').classList.toggle('hidden',m!=='pm2');$('#pmlogs').classList.toggle('hidden',m!=='pm2');
  if(m==='pm2'&&S.dtab!=='containers')setDtab('containers');$('#dtabs').classList.toggle('hidden',m!=='docker'||!S.fserver);renderBulk();
  $('#q').placeholder=m==='pm2'?'Filter PM2 processes, users, scripts…':'Filter containers, images, projects…';
  const s2=S.fleet.find(x=>x.name===S.fserver);if(s2&&S.view==='list')$('#lmon').innerHTML=monPanel(s2)}
$('#mseg').onclick=async e=>{const b=e.target.closest('[data-m]');if(!b||b.dataset.m===S.mode)return;
  if(S.sel&&!await closeDetail())return;applyMode(b.dataset.m);renderRows();
  if(S.mode==='pm2'&&!S.pm2[S.fserver])pm2Scan()};
function pm2Data(){return S.pm2[S.fserver]}
// which users' PM2 to show: chosen list, or automatic = users that have processes (+ locked/error ones, count unknown)
function pmVisible(d){return d.daemons.filter(dm=>d.users?d.users.includes(dm.user):(dm.procs.length||dm.locked||dm.error))}
function pm2Procs(){const d=pm2Data();if(!d)return[];
  return pmVisible(d).flatMap(dm=>dm.procs.map(p=>({...p,server:S.fserver,user:dm.user,home:dm.home,mine:dm.mine})))}
function modeCounts(){const d=pm2Data(),sv=S.fleet.find(x=>x.name===S.fserver);
  $('#m-docker').textContent=S.fserver?scoped().length:'·';
  $('#m-pm2').textContent=d?pm2Procs().length:(sv?.m?.pm2?'…':'0');
  $('#mseg').classList.add('hidden')}
async function pm2Scan(quiet){const srv=S.fserver;if(!srv)return;const b=$('#rescan'),mine=S.mode==='pm2'&&!quiet;
  if(mine){b.disabled=true;b.innerHTML='<span class="spin"></span> Scanning'}
  try{const j=await raw('/api/pm2',{server:srv});if(!j.ok)throw new Error(j.error);S.pm2[srv]=j.pm2;if(j.servers)mergeFleet(j.servers)}
  catch(e){if(S.mode==='pm2'&&!quiet)toast(esc(e.message),'bad');if(!S.pm2[srv])S.pm2[srv]={me:'',daemons:[],error:e.message}}
  finally{if(mine){b.disabled=false;b.innerHTML=ic('restart',15)+' Refresh'}}
  if(S.fserver!==srv)return;modeCounts();
  if(S.mode==='pm2'&&S.view==='list'){renderRows(quiet);const s2=S.fleet.find(x=>x.name===srv);if(s2)$('#lmon').innerHTML=monPanel(s2);pRefreshSel();
    if(S.pendingP){const p=pm2Procs().find(x=>x.user===S.pendingP.user&&x.name===S.pendingP.name);S.pendingP=null;if(p)pselect(p)}}}
function pRefreshSel(){if(!S.sel||S.sel.kind!=='pm2')return;const p=pm2Procs().find(x=>pKey(x)===pKey(S.sel));if(p){S.sel={...p,kind:'pm2'};renderPHead();updPGauges()}}
function role(dm){return dm.mine?'<span class="urole me">you</span>':dm.user==='root'?'<span class="urole root">root · sudo</span>':'<span class="urole">via sudo</span>'}
function renderPm2Rows(quiet){
  const d=pm2Data(),all=pm2Procs();
  $('#c-all').textContent=all.length;$('#c-run').textContent=all.filter(pRun).length;$('#c-stop').textContent=all.filter(p=>!pRun(p)).length;modeCounts();
  if(!d){$('#rows').innerHTML=`<div class="grp">${'<div class="sk" style="height:52px;margin:8px;border-radius:10px"></div>'.repeat(4)}</div>`;return}
  if(d.error&&!d.daemons.length){$('#rows').innerHTML=`<div class="empty"><div class="bigic">${ic('alert',22)}</div><b>Could not check PM2</b><div>${esc(d.error)}</div></div>`;return}
  if(!d.daemons.length){$('#rows').innerHTML=`<div class="empty"><div class="bigic">${ic('bolt',22)}</div><b>No PM2 running on this server</b><div>No PM2 daemon found for any user.</div></div>`;return}
  const q=$('#q').value.toLowerCase().trim().split(/\s+/).filter(Boolean);
  const ok=p=>(S.filter==='all'||(S.filter==='run')===pRun(p))&&q.every(w=>(p.name+' '+p.user+' '+(p.script||'')+' '+(p.cwd||'')+' '+p.status).toLowerCase().includes(w));
  const vis=pmVisible(d),hid=d.daemons.length-vis.length;
  $('#rows').innerHTML=vis.map((dm,gi)=>{const k='pm2:'+dm.user+dm.home,col=S.collapsed[k];
    const procs=dm.procs.map(p=>({...p,server:S.fserver,user:dm.user,home:dm.home,mine:dm.mine})),shown=procs.filter(ok);
    if(q.length&&!shown.length&&!dm.locked&&!dm.error)return'';
    let body='';
    if(dm.locked)body=`<div class="lockrow">${ic('lock',16)}<span>PM2 of <b>${esc(dm.user)}</b> needs your <b>sudo</b> password to view.</span><button class="btn primary" data-unlock="1">${ic('lock',14)} Unlock</button></div>`;
    else if(dm.error)body=`<div class="lockrow">${ic('alert',16)}<span>${esc(dm.error)}</span></div>`;
    else if(!procs.length)body=`<div class="lockrow"><span>No processes in this PM2.</span></div>`;
    else body=shown.map(prow).join('')||`<div class="lockrow"><span>No processes match.</span></div>`;
    return `<div class="grp ${quiet?'':'anim'}" style="animation-delay:${Math.min(gi,8)*40}ms"><div class="ghead" data-g="${esc(k)}"><span class="chev ${col?'':'open'}">${ic('chev',14)}</span><span class="gico">${ic(dm.user==='root'?'lock':'bolt',14)}</span>
      <b>${esc(dm.user)}</b>${role(dm)}<span class="dim mono small" style="overflow:hidden;text-overflow:ellipsis;white-space:nowrap;min-width:0">${esc(dm.home)} · pm2 ${esc(dm.pm2ver)}</span><span class="grow"></span>
      ${dm.locked?'':`<span class="gcount"><span style="color:var(--ok)">●</span> ${procs.filter(pRun).length}/${procs.length}</span>`}</div>
      ${col?'':body}</div>`}).join('')+(hid?`<div class="hidnote">${ic('info',14)} ${hid} PM2 user${hid>1?'s':''} hidden (${d.daemons.filter(x=>!vis.includes(x)).map(x=>esc(x.user)).join(', ')}) — ${d.users?'not selected':'no processes'} · <a data-pmusers="1">Manage users</a></div>`:'')
    ||`<div class="empty"><div class="bigic">${ic('search',22)}</div><b>No processes match</b><div>Try a different filter.</div></div>`;
}
function pStatus(p){const r=pRun(p),e=p.status==='errored';return `<span class="spill ${r?'run':e?'err':'stop'}"><i></i>${esc((p.status||'?').toUpperCase())}</span>`}
function pUp(p){return pRun(p)&&p.uptime?'up '+fmtUp((Date.now()-p.uptime)/1000):esc(p.status||'')}
function prow(p){const sel=S.sel&&S.sel.kind==='pm2'&&pKey(S.sel)===pKey(p),cl=(p.mode||'').startsWith('cluster');
  return `<div class="crow ${sel?'sel':''}" data-pk="${esc(pKey(p))}">
    <div>${pStatus(p)}</div>
    <div class="c-name"><b title="${esc(p.name)}">${esc(p.name)} <span class="dim small">#${p.id}</span></b><span title="${esc(p.script)}">${esc(p.script||'')}</span></div>
    <div class="c-ports ports"><span class="port">${cl?'cluster':'fork'}</span>${p.pid?`<span class="dim small">pid ${p.pid}</span>`:''}</div>
    <div class="c-up">${pUp(p)}${p.restarts?`<span class="hb ${p.restarts>20?'bad':''}" title="restarts">↺ ${p.restarts}</span>`:''}</div>
    <div class="bars">${pRun(p)?bar('CPU',p.cpu||0)+`<div class="bar"><span>MEM</span><em class="memtxt" style="text-align:left">${fmtB(p.mem)}</em></div>`:''}</div>
  </div>`}
$('#rows').addEventListener('click',async e=>{if(S.mode!=='pm2')return;
  if(e.target.closest('[data-pmusers]')){e.stopPropagation();return pmUsers()}
  if(e.target.closest('[data-unlock]')){e.stopPropagation();if(await askSudo(S.fserver))pm2Scan();return}
  const r=e.target.closest('[data-pk]');if(r){const p=pm2Procs().find(x=>pKey(x)===r.dataset.pk);if(p)pselect(p)}},true);

$('#pmusers').innerHTML=ic('lock',15)+' PM2 users';$('#pmusers').onclick=()=>pmUsers();
function pmUsers(){const d=pm2Data();if(!d||!d.daemons.length){toast('No PM2 found on this server','info');return}
  let auto=!d.users;
  const info=dm=>dm.skip?'<span class="dim">not loaded</span>':dm.locked?`<span style="color:var(--warn)">${ic('lock',12)} locked</span>`:dm.error?'<span style="color:var(--bad)">error</span>':`<b>${dm.procs.length}</b> process${dm.procs.length==1?'':'es'}`;
  modal(`<div class="form"><h3><span class="bigic" style="width:36px;height:36px;border-radius:11px">${ic('lock',18)}</span> PM2 users on ${esc(S.fserver)}</h3>
    <p style="margin-top:-4px">Choose whose PM2 to show. You log in as <b>${esc(d.me||'you')}</b>; other users are read with sudo.</p>
    <div class="seg" style="width:100%"><button data-um="auto" class="${auto?'on':''}" style="flex:1;justify-content:center">Automatic</button><button data-um="pick" class="${auto?'':'on'}" style="flex:1;justify-content:center">Only selected users</button></div>
    <div id="um_note" class="mut small" style="margin-top:8px"></div>
    <div class="pick" id="um_pick" style="margin-top:8px">${d.daemons.map(dm=>`<label class="pk"><input type="checkbox" value="${esc(dm.user)}" ${(d.users?d.users.includes(dm.user):(dm.procs.length||dm.locked||dm.error))?'checked':''}>
      <div><b>${esc(dm.user)} ${dm.mine?'<span class="urole me">you</span>':''}</b><span class="mono">${esc(dm.home)}</span></div><span class="small">${info(dm)}</span></label>`).join('')}</div>
    <div id="um_err" class="err" style="margin-top:8px"></div>
    <div class="row end" style="margin-top:8px"><button class="btn ghost" id="mno">Cancel</button><button class="btn primary" id="myes">${ic('check',15)} Save</button></div></div>`);
  const upd=()=>{$$('#mbox [data-um]').forEach(b=>b.classList.toggle('on',(b.dataset.um==='auto')===auto));
    $('#um_note').textContent=auto?'Shows users that have PM2 processes. Empty PM2s are hidden.':'Only the ticked users are shown and read — the others are not touched (no sudo needed for them).';
    $$('#um_pick input').forEach(i=>i.disabled=auto);$('#um_pick').style.opacity=auto?.55:1};
  $$('#mbox [data-um]').forEach(b=>b.onclick=()=>{auto=b.dataset.um==='auto';upd()});upd();
  $('#mno').onclick=closeModal;
  $('#myes').onclick=async()=>{const users=auto?null:$$('#um_pick input:checked').map(i=>i.value);
    if(!auto&&!users.length){$('#um_err').textContent='Tick at least one user, or choose Automatic';return}
    $('#myes').disabled=true;$('#um_err').innerHTML='<span class="spin"></span>';
    try{const j=await api('/api/pm2_users',{server:S.fserver,users});S.pm2[S.fserver]=j.pm2;closeModal();renderRows();toast(auto?'Showing users that have processes':`Showing ${users.map(esc).join(', ')}`,'ok')}
    catch(e){$('#um_err').textContent=e.message;$('#myes').disabled=false}};
}
function pselect(p){stopLogs();S.sel={...p,kind:'pm2'};S.file=null;S.tab='overview';
  $('#detail').classList.remove('hidden');$('#scrim').classList.remove('hidden');renderRows(true);renderPDetail()}
function renderPDetail(){
  $('#detail').innerHTML=`<div class="dr-head"><div class="dr-ico"></div><div class="grow" id="dh" style="min-width:0"></div>
      <button class="icon-btn" id="dclose" title="Close (Esc)">${ic('x',18)}</button></div>
    <div class="dr-actions">
      <button class="act" data-p="restart">${ic('restart',15)}<span>Restart</span></button>
      <button class="act" data-p="reload" title="zero-downtime reload (cluster mode)">${ic('bolt',15)}<span>Reload</span></button>
      <button class="act danger" data-p="stop">${ic('stop',13)}<span>Stop</span></button>
      <button class="act" data-p="start">${ic('play',13)}<span>Start</span></button>
      <span class="vsep"></span>
      <button class="act" data-p="flush">${ic('x',14)}<span>Flush logs</span></button>
      <button class="act accent" id="psave" title="pm2 save — restore this list on reboot">${ic('download',15)}<span>pm2 save</span></button>
    </div>
    <div class="dgauges" id="dg"></div>
    <pre id="out" class="term hidden"></pre>
    <nav class="tabs">${[['overview','info'],['logs','logs']].map(([t,i])=>`<a data-t="${t}" class="${t===S.tab?'on':''}">${ic(i,14)} ${t[0].toUpperCase()+t.slice(1)}</a>`).join('')}<i class="ink"></i></nav>
    <div id="tabbody"></div>`;
  renderPHead();updPGauges();
  $('#dclose').onclick=()=>closeDetail();
  $$('#detail [data-p]').forEach(b=>b.onclick=()=>pAction(b,b.dataset.p));
  $('#psave').onclick=e=>pSave(e.currentTarget);
  $$('#detail .tabs a').forEach(a=>a.onclick=()=>{stopLogs();S.tab=a.dataset.t;$$('#detail .tabs a').forEach(x=>x.classList.toggle('on',x===a));moveInk();pTab()});
  requestAnimationFrame(moveInk);pTab();
}
function pTab(){({overview:pOverview,logs:pLogs})[S.tab]($('#tabbody'),S.sel)}
function renderPHead(){const p=S.sel,dh=$('#dh');if(!dh)return;
  dh.innerHTML=`<h2>${esc(p.name)} <span class="dim" style="font-weight:500">#${p.id}</span></h2><div class="dr-sub">${pStatus(p)}<span>${pUp(p)}</span><span>${ic('server',13)} ${esc(p.server)}</span><span>${ic('lock',13)} ${esc(p.user)}</span></div>`;
  const ico=$('#detail .dr-ico');if(ico){ico.className='dr-ico '+(pRun(p)?'run':'stop');ico.innerHTML=ic('bolt',24)}}
function updPGauges(){const p=S.sel,dg=$('#dg');if(!dg)return;
  const g=(l,v,suf,pc)=>`<div class="g"><div class="l">${l}</div><div class="v">${v}<small>${suf}</small></div>${pc!=null?`<div class="t"><i style="width:${clamp(pc)}%;background:${pgrad(pc)}"></i></div>`:''}</div>`;
  const [mv,mu]=fmtB(p.mem).split(' ');
  dg.innerHTML=(pRun(p)?g('CPU',(p.cpu||0).toFixed(1),'%',p.cpu||0)+g('Memory',mv,' '+(mu||'')):'')+g('Restarts',p.restarts||0,p.unstable?` · ${p.unstable} unstable`:'')+g(pRun(p)?'Uptime':'Status',pRun(p)?fmtUp((Date.now()-p.uptime)/1000):esc(p.status),'')}
function pArgs(p){return{server:p.server,user:p.user,home:p.home,id:p.id}}
async function pAction(btn,a){const p=S.sel;
  if(a!=='start'&&!await confirmBox(`<b>pm2 ${a}</b> <code>${esc(p.name)}</code> (user <b>${esc(p.user)}</b>) on <b>${esc(p.server)}</b>?`,a[0].toUpperCase()+a.slice(1),a==='stop'||a==='flush'))return;
  const head=`<span class="p">$ pm2 ${a} ${p.id}</span>  <span class="ts">${esc(p.user)}@${esc(p.server)}</span>\n`;out(head+'<span class="spin"></span> running…');
  await busy(btn,async()=>{try{const j=await api('/api/pm2_action',{...pArgs(p),action:a});
      if(j.pm2)S.pm2[p.server]=j.pm2;
      out(head+colorize(j.output||'')+`\n<span class="${j.rc?'e':'ok'}">${j.rc?'✗ exit '+j.rc:'✓ done'}</span>`);
      toast(`${esc(p.name)}: ${a} ${j.rc?'failed':'done'}`,j.rc?'bad':'ok')}
    catch(e){out(head+`<span class="e">${esc(e.message)}</span>`);toast(esc(e.message),'bad')}});
  renderRows(true);pRefreshSel();if(S.tab==='logs')pTab()}
async function pSave(btn){const p=S.sel;
  if(!await confirmBox(`Run <code>pm2 save</code> for user <b>${esc(p.user)}</b> on <b>${esc(p.server)}</b>?<br><br><span class="dim">Saves the current process list (online + stopped) so PM2 restores it after a reboot.</span>`,'Save'))return;
  await busy(btn,async()=>{try{const j=await api('/api/pm2_save',pArgs(p));out(`<span class="p">$ pm2 save</span>\n${colorize(j.output||'')}`);toast('pm2 list saved','ok')}
    catch(e){toast(esc(e.message),'bad')}})}
function pOverview(b,p){
  const cp=v=>`<span class="copy" data-copy="${esc(v)}" title="copy">${ic('copy',13)}</span>`;
  const pm=p.mine?`pm2`:`sudo -u ${p.user} PM2_HOME=${p.home} pm2`;
  const term=`ssh -t ${p.server} "${pm} logs ${p.id}"`;
  const row=(k,v)=>v===''||v==null?'':`<div>${k}</div><div>${v}</div>`;
  b.innerHTML=`<div class="kv">
   ${row('Script',p.script?`<code>${esc(p.script)}</code>${cp(p.script)}`:'')}
   ${row('Directory',p.cwd?`<code>${esc(p.cwd)}</code>${cp(p.cwd)}`:'')}
   ${row('Arguments',p.args?`<code>${esc(p.args)}</code>`:'')}
   ${row('Runs as',`<b>${esc(p.user)}</b> <span class="dim">· PM2_HOME</span> <code>${esc(p.home)}</code>`)}
   ${row('Mode',`${esc((p.mode||'').replace('_mode',''))}${p.instances>1?` · ${p.instances} instances`:''} <span class="dim">· pid</span> ${p.pid||'–'}`)}
   ${row('Interpreter',`${esc(p.interp||'')}${p.node?` <span class="dim">· node</span> ${esc(p.node)}`:''}`)}
   ${row('Version',p.version&&p.version!=='N/A'?esc(p.version):'')}
   ${row('Auto restart',(p.autorestart?'yes':'no')+(p.maxmem?` <span class="dim">· max memory</span> ${fmtB(+p.maxmem||0)}`:'')+(p.cron?` <span class="dim">· cron</span> <code>${esc(p.cron)}</code>`:'')+(p.watch?' <span class="dim">· watching files</span>':''))}
   ${row('Started',p.created?new Date(p.created).toLocaleString():'')}
   ${row('Out log',p.out?`<code>${esc(p.out)}</code>${cp(p.out)}`:'')}
   ${row('Error log',p.err?`<code>${esc(p.err)}</code>${cp(p.err)}`:'')}
   ${row('Terminal',`<code>${esc(term)}</code>${cp(term)}`)}
  </div>
  <div class="row"><button class="btn primary" id="golog">${ic('logs',15)} View logs</button></div>`;
  b.querySelectorAll('[data-copy]').forEach(x=>x.onclick=()=>{navigator.clipboard?.writeText(x.dataset.copy).then(()=>toast('Copied to clipboard','ok',1500),()=>toast('Copy failed','bad'))});
  $('#golog').onclick=()=>$('#detail [data-t=logs]').click();
}
function pLogs(b,p){
  b.innerHTML=`<div class="row"><div class="seg" id="lstream"><button data-s="all" class="on">Both</button><button data-s="stdout">Out</button><button data-s="stderr">Error</button></div>
   <select id="ltail"><option value="100">Last 100</option><option value="300" selected>Last 300</option><option value="1000">Last 1000</option><option value="5000">Last 5000</option></select>
   <div class="search" style="min-width:140px"><span>${ic('search',14)}</span><input id="lgrep" placeholder="Filter lines…"></div>
   <label class="toggle" title="show only lines that look like errors"><input type="checkbox" id="lerr"><span></span>Errors only</label>
   <label class="toggle"><input type="checkbox" id="lauto"><span></span>Follow</label><button class="btn" id="lref">${ic('restart',14)}</button></div>
   <pre id="logs" class="term chrome" style="flex:1;min-height:340px"><span class="spin"></span></pre>`;
  let L=[],stream='all';
  const show=()=>{const g=$('#lgrep')?.value.toLowerCase(),el=$('#logs');if(!el)return;const atBottom=el.scrollHeight-el.scrollTop-el.clientHeight<60;
    const parts=L.filter(l=>stream==='all'||l.name===stream).sort((a,b)=>(a.name==='stderr'?0:1)-(b.name==='stderr'?0:1));
    if(!parts.length){el.innerHTML='<span class="dim">(no log files)</span>';return}
    const eo=$('#lerr')?.checked;
    el.innerHTML=parts.map(l=>{let t=l.text.replace(/\n$/,'');if(g||eo)t=t.split('\n').filter(x=>(!g||x.toLowerCase().includes(g))&&(!eo||ERR_RE.test(x))).join('\n');
      return `<span class="p">── ${l.name==='stderr'?'error':'out'} · ${esc(l.path)} ──</span>\n${t?colorHL(t,$('#lgrep').value,l.name==='stderr'):'<span class="dim">(nothing'+(g||eo?' matching':'')+')</span>'}`}).join('\n\n');
    if(atBottom||!el.dataset.init){el.scrollTop=el.scrollHeight;el.dataset.init=1}};
  const load=async()=>{try{const j=await api('/api/pm2_logs',{...pArgs(p),tail:$('#ltail').value});L=j.logs||[];show()}catch(e){const el=$('#logs');if(el)el.innerHTML=`<span class="e">${esc(e.message)}</span>`}};
  $('#lstream').onclick=e=>{const x=e.target.closest('[data-s]');if(!x)return;stream=x.dataset.s;$$('#lstream button').forEach(y=>y.classList.toggle('on',y===x));show()};
  $('#lref').onclick=load;$('#ltail').onchange=load;$('#lgrep').oninput=show;$('#lerr').onchange=show;
  $('#lauto').onchange=e=>{stopLogs();if(e.target.checked){S.logTimer=setInterval(load,3000);load()}};
  load();
}

