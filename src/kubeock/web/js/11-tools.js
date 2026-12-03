// ---------- disk cleanup ----------
const hb=b=>fmtB(b);
// the three parts load in parallel and fill in as they arrive; the last result shows at once while it refreshes
const DISKC={};let diskSeq=0;
// ---- "delete container logs older than ..." : a preset period (relative to today) or any date ----
const OLDP=[[7,'7 days'],[15,'15 days'],[30,'1 month'],[60,'2 months'],[90,'3 months']];
const dayStr=t=>{const d=new Date(t);return d.getFullYear()+'-'+String(d.getMonth()+1).padStart(2,'0')+'-'+String(d.getDate()).padStart(2,'0')};
const dayFmt=s=>new Date(s+'T00:00:00').toLocaleDateString([],{weekday:'short',day:'numeric',month:'short',year:'numeric'});
function oldGet(){try{const v=JSON.parse(localStorage.getItem('kubeock.oldlogs')||'{}');if(v.date&&/^\d{4}-\d\d-\d\d$/.test(v.date))return {date:v.date};if(v.days>0)return {days:+v.days}}catch(_){}return {days:30}}
function oldSet(v){try{localStorage.setItem('kubeock.oldlogs',JSON.stringify(v))}catch(_){}}
const oldDate=v=>v.date||dayStr(Date.now()-v.days*864e5);
const oldPicker=v=>`<div class="oldp">${OLDP.map(([n,l])=>`<button type="button" class="fccat ${v.days===n?'on':''}" data-oldd="${n}">${l}</button>`).join('')}<label class="oldc ${v.date?'on':''}" title="Or pick any date">${ic('clock',12)}<input type="date" data-oldc value="${oldDate(v)}" max="${dayStr(Date.now())}"></label></div>`;
function oldWire(root,cb){root.querySelectorAll('[data-oldd]').forEach(b=>b.onclick=e=>{e.stopPropagation();const v={days:+b.dataset.oldd};oldSet(v);cb(v)});
  const c=root.querySelector('[data-oldc]');if(c){c.onclick=e=>e.stopPropagation();c.onchange=()=>{if(!/^\d{4}-\d\d-\d\d$/.test(c.value))return;if(c.value>dayStr(Date.now())){toast('Pick a day in the past','bad');return}const v={date:c.value};oldSet(v);cb(v)}}}
const OLDC={};    // server|day -> preview result
async function openDisk(server){
  modal(`<h3><span class="bigic" style="width:36px;height:36px;border-radius:11px">${ic('disk',18)}</span> Disk cleanup · ${esc(server)}</h3><div id="dkstat" class="dim small" style="margin:-4px 0 10px"></div><div id="dkbody"><div class="mut" style="padding:30px 0;text-align:center"><span class="spin"></span> Analysing disk usage…</div></div>
    <div class="row end" style="margin-top:12px"><a class="small" id="dkall" style="cursor:pointer;color:var(--at);margin-right:auto">Many servers at once…</a><button class="btn ghost" id="dkre" disabled>${ic('restart',14)} Refresh</button><button class="btn ghost" id="mno">Close</button></div>`,'xl');
  $('#mno').onclick=closeModal;$('#dkall').onclick=()=>{diskSeq++;openFleetClean()};
  const run=++diskSeq,alive=()=>diskSeq===run&&$('#dkbody');
  let prev=DISKC[server];
  if(!prev){try{const c=await api('/api/disk',{server,cached:1});if(c&&c.data&&c.t)prev=DISKC[server]={t:c.t*1000,d:c.data}}catch(_){}}
  const d={...(prev?prev.d:{})},pend=new Set(['fast','docker','slow']),errs=[];
  const stat=()=>{const el=$('#dkstat');if(!el)return;
    el.innerHTML=pend.size?`<span class="spin" style="width:10px;height:10px"></span> ${prev?`Showing the result from ${ago(prev.t)} · `:''}checking ${[...pend].map(p=>({fast:'disks & logs',docker:'Docker',slow:'folder sizes'})[p]).join(', ')}…`
      :errs.length?`<span style="color:var(--warn)">${esc(errs.join(' · '))}</span>`:`Analysed just now`;
    $('#dkre').disabled=pend.size>0};
  const draw=()=>{if(!alive())return;if(d.df)renderDisk(server,d,pend);stat()};
  draw();$('#dkre').onclick=()=>{delete DISKC[server];openDisk(server)};
  await Promise.all([...pend].map(async part=>{try{Object.assign(d,await api('/api/disk',{server,part}))}catch(e){if(!errs.includes(e.message))errs.push(e.message)}pend.delete(part);if(alive())draw()}));
  if(!alive())return;
  if(!d.df){$('#dkbody').innerHTML=`<div class="note warn">${esc(errs.join('\n')||'Could not analyse the disk')}</div>`;return}
  DISKC[server]={t:Date.now(),d:{...d}};
}
function renderDisk(server,d,pend){pend=pend||new Set();const wait=p=>pend.has(p)&&`<div class="dim small"><span class="spin" style="width:10px;height:10px"></span> checking…</div>`;
  const btn=(a,label,danger,arg)=>`<button class="btn sm ${danger?'danger':''}" data-clean="${a}" data-arg="${esc(arg||'')}">${label}</button>`;
  const dbar=f=>{const p=f.used/f.size*100;return `<div class="dkdf"><b class="mono">${esc(f.mount)}</b><div class="t"><i style="width:${clamp(p)}%;background:${pgrad(p)}"></i></div><span><b>${clamp(p)}%</b> · ${hb(f.used)} of ${hb(f.size)} · <b style="color:var(--ok)">${hb(f.free)} free</b></span></div>`};
  const dk=Object.fromEntries((d.docker||[]).map(x=>[x.type,x])),slowP=pend.has('slow')&&d.topdirs==null;
  const sec=(title,icon,body)=>`<section class="dksec"><h4>${ic(icon,15)} ${title}</h4>${body}</section>`;
  const row=(label,size,actions,sub)=>`<div class="dkrow"><div class="grow" style="min-width:0"><div>${label}</div>${sub?`<div class="dim small mono" style="overflow:hidden;text-overflow:ellipsis;white-space:nowrap">${sub}</div>`:''}</div><b class="mono">${size}</b>${actions||''}</div>`;
  let h=`${d.elevated?'':'<div class="note warn" style="margin-bottom:10px">Running without sudo — some folders could not be read, numbers may be incomplete.</div>'}
  <div class="dkdfs">${d.df.map(dbar).join('')}</div><div class="dkgrid">`;
  if(d.has_docker){const im=dk.Images||{},bc=dk['Build Cache']||{},ct=dk.Containers||{},vo=dk['Local Volumes']||{};
    h+=sec('Docker','box',(pend.has('docker')&&!d.docker)?wait('docker'):
      row(`Images <span class="dim">· ${esc(im.total||0)} total, ${esc(im.active||0)} in use</span>`,`${hb(im.size)} <span class="dim">· ${hb(im.reclaim)} free-able</span>`,btn('docker_dangling','Dangling')+btn('docker_images','All unused',1))
      +row('Build cache',hb(bc.size),bc.size?btn('docker_builder','Clear'):'')
      +row(`Stopped containers <span class="dim">· ${esc((+ct.total||0)-(+ct.active||0))} stopped</span>`,hb(ct.reclaim),(+ct.total||0)>(+ct.active||0)?btn('docker_containers','Remove stopped',1):'')
      +row(`Volumes <span class="dim">· not touched (may hold data)</span>`,hb(vo.size),''));
    const big=d.clogs.filter(c=>c.size>100e6);
    h+=sec('Container logs','logs',(d.clogs.length?d.clogs.slice(0,8).map(c=>row(esc(c.name),hb(c.size),c.size>1e6?btn('clog','Empty',0,c.path):'')).join(''):'<div class="dim small">No container log files found.</div>')
      +(big.length?`<div class="row end" style="margin-top:8px">${btn('clogs_big',`Empty all &gt; 100 MB (${big.length})`)}</div>`:'')
      +(d.clogs.length?`<div class="dkold" id="dkold"></div>`:''));}
  h+=sec('System logs','file',row('systemd journal',hb(d.journal),d.journal>250e6?btn('journal','Shrink to 200 MB'):'')
    +row(`/var/log <span class="dim">· total</span>`,d.varlog==null?'<span class="spin" style="width:10px;height:10px"></span>':hb(d.varlog),'')
    +row(`Old rotated logs <span class="dim">· ${d.rotated.count} files (*.gz, *.1)</span>`,hb(d.rotated.size),d.rotated.count?btn('rotated','Delete'):'')
    +d.biglogs.slice(0,5).map(b=>row(`<span class="dim">big file</span>`,hb(b.size),'',esc(b.path))).join(''));
  if((d.pm2||[]).length)h+=sec('PM2 logs','bolt',d.pm2.map(p=>row(esc(p.path.replace('/.pm2/logs','')),hb(p.size),p.size>1e6?btn('pm2logs','Empty',0,p.path):'',esc(p.path))).join(''));
  h+=sec(`Biggest folders <button class="btn sm ghost" data-bigf="1" style="margin-left:auto">${ic('search',12)} Find big files</button>`,'folder',slowP?wait('slow'):(d.topdirs||[]).filter(t=>!['/var','/var/lib','/home','/opt','/srv','/root','/tmp','/usr/local'].includes(t.path)).slice(0,10).map(t=>row(`<span class="mono">${esc(t.path)}</span>`,hb(t.size),'')).join('')||'<div class="dim small">—</div>');
  h+='</div>';
  $('#dkbody').innerHTML=h;
  const bfb=$('#dkbody [data-bigf]');if(bfb)bfb.onclick=()=>{diskSeq++;openBigFiles(server)};
  const ob=$('#dkold');if(ob){const draw=()=>{const v=oldGet(),day=oldDate(v),r=OLDC[server+'|'+day];
      ob.innerHTML=`<div class="dkoldh"><b>Delete logs older than</b><span class="dim small">keeps every line from <b>${esc(dayFmt(day))}</b> on</span></div>${oldPicker(v)}
        <div class="row" style="gap:8px;align-items:center;margin-top:8px"><span class="small grow" id="dkoldr">${r==null?'<span class="dim">Check how much space this frees first.</span>':r.busy?'<span class="spin" style="width:10px;height:10px"></span> reading the log files…':r.error?`<span style="color:var(--bad)">${esc(r.error)}</span>`
          :r.bytes?`Frees <b>${hb(r.bytes)}</b> · ${r.files.slice(0,4).map(f=>`${esc(f.name)} ${hb(f.old)}`).join(', ')}${r.files.length>4?` +${r.files.length-4} more`:''}${r.rotated_n?` · ${r.rotated_n} old rotated part${r.rotated_n>1?'s':''}`:''}`:'<span class="dim">No container logs from before that day.</span>'}</span>
          <button class="btn sm ghost" id="dkoldp" ${r&&r.busy?'disabled':''}>${ic('search',12)} Check size</button>${btn('clogs_old',`${ic('trash',12)} Delete older logs`,0,day)}</div>`;
      const go=ob.querySelector('[data-clean]');if(r&&!r.busy&&!r.error&&!r.bytes)go.disabled=true;
      oldWire(ob,()=>{draw();chk()});
      $('#dkoldp').onclick=chk;
      wireClean(ob)};
    const chk=async()=>{const day=oldDate(oldGet()),k=server+'|'+day;OLDC[k]={busy:1};draw();
      try{OLDC[k]=await api('/api/oldlogs',{server,before:day})}catch(e){OLDC[k]={error:e.message}}if(ob.isConnected)draw()};
    draw()}
  wireClean($('#dkbody'));
  function wireClean(root){root.querySelectorAll('[data-clean]').forEach(b=>b.onclick=async()=>{const a=b.dataset.clean,arg=b.dataset.arg;
    const what={clogs_old:`delete the container log lines written <b>before ${esc(dayFmt(arg))}</b> (newer lines are kept)${(OLDC[server+'|'+arg]||{}).bytes?` — about <b>${hb(OLDC[server+'|'+arg].bytes)}</b>`:''}`,docker_dangling:'remove dangling (untagged) Docker images',docker_images:'remove <b>ALL Docker images not used by a container</b> (they will be pulled again when needed)',
      docker_builder:'clear the Docker build cache',docker_containers:'<b>delete all STOPPED containers</b> (their compose/run config is gone; compose projects can recreate them with up -d)',
      clogs_big:'empty every container log file bigger than 100 MB',clog:`empty the log file of this container`,journal:'shrink the systemd journal to 200 MB',
      rotated:'delete old rotated log files in /var/log (*.gz, *.1, *.old)',pm2logs:`empty all PM2 log files in <code>${esc(arg)}</code>`}[a];
    closeModal();const ok=await confirmBox(`On <b>${esc(server)}</b>: ${what}?<br><br><span class="dim">This cannot be undone.</span>`,'Clean up',/images|containers/.test(a));
    if(!ok)return openDiskCached(server,d);
    if(/^docker_/.test(a))return cleanJob(server,a);
    openDiskCached(server,d,true);
    try{const j=await api('/api/cleanup',{server,action:a,arg});toast(j.rc?`Cleanup finished with errors`:`Freed <b>${j.freed!=null?hb(Math.max(0,j.freed)):'space'}</b> on ${esc(server)}`,j.rc?'bad':'ok',6000)}
    catch(e){toast(esc(e.message),'bad')}
    if(a==='clogs_old')Object.keys(OLDC).forEach(k=>k.startsWith(server+'|')&&delete OLDC[k]);
    openDisk(server)})}
}
// slow Docker prunes run on the server in the background: show what is freed so far; closing the window keeps it going
const CJ_NAME={docker_builder:'Clearing the Docker build cache',docker_images:'Removing unused Docker images',docker_containers:'Removing stopped containers',docker_dangling:'Removing dangling images'};
const durTxt=s=>s<60?`${s}s`:`${Math.floor(s/60)}m ${String(s%60).padStart(2,'0')}s`;
async function cleanJob(server,a){let j;
  try{j=await api('/api/cleanup',{server,action:a,bg:1})}catch(e){toast(esc(e.message),'bad');return openDisk(server)}
  modal(`<h3><span class="bigic" style="width:36px;height:36px;border-radius:11px">${ic('disk',18)}</span> ${esc(CJ_NAME[a]||'Cleaning up')} · ${esc(server)}</h3>
    <div class="cjp" id="cjp-${j.job}"><div class="cjn"><span class="spin"></span><b data-cjf>starting…</b></div><div class="dim small" data-cjt></div><pre class="wfout" data-cjo style="display:none"></pre></div>
    <div class="row" style="margin-top:12px;align-items:center;gap:8px"><span class="dim small grow">It keeps running on the server if you close this window.</span><button class="btn ghost" id="mno">Close</button></div>`);
  $('#mno').onclick=closeModal;
  for(;;){await new Promise(r=>setTimeout(r,3000));let r;
    try{r=await api('/api/cleanup_job',{server,job:j.job})}catch(e){const el=document.getElementById('cjp-'+j.job);if(el)el.querySelector('[data-cjt]').textContent=e.message;return}
    const el=document.getElementById('cjp-'+j.job);
    if(el){el.querySelector('[data-cjf]').innerHTML=r.freed!=null?`${hb(r.freed)} freed so far`:'working…';el.querySelector('[data-cjt]').textContent=`${durTxt(r.elapsed)} · large caches can take several minutes (the server deletes many small files)`;
      const o=el.querySelector('[data-cjo]');const tail=(r.output||'').split('\n').filter(Boolean).slice(-6).join('\n');o.style.display=tail?'':'none';o.textContent=tail}
    if(!r.running){toast(r.rc?`${esc(CJ_NAME[a]||'Cleanup')} on ${esc(server)} finished with errors`:`Freed <b>${r.freed!=null?hb(r.freed):'space'}</b> on ${esc(server)} (${durTxt(r.elapsed)})`,r.rc?'bad':'ok',8000);
      if(el){delete DISKC[server];openDisk(server)}return}}}
function openDiskCached(server,d,busyNote){modal(`<h3><span class="bigic" style="width:36px;height:36px;border-radius:11px">${ic('disk',18)}</span> Disk cleanup · ${esc(server)}</h3><div id="dkbody"></div>
  <div class="row end" style="margin-top:12px"><button class="btn ghost" id="mno">Close</button></div>`,'xl');$('#mno').onclick=closeModal;
  if(busyNote){$('#dkbody').innerHTML='<div class="mut" style="padding:30px 0;text-align:center"><span class="spin"></span> Cleaning up…</div>'}else renderDisk(server,d)}

// ---------- run command on servers + saved commands ----------
const R={sel:new Set(),cmds:[],last:null};
async function openRun(pre){
  if(pre)R.sel=new Set(pre);
  let idx;try{idx=await ensureIndex(false)}catch(_){}
  try{R.cmds=(await api('/api/cmds',{})).cmds}catch(_){R.cmds=[]}
  const lay=await getLayouts();
  const grp=(pg)=>{const L=lay[pg];if(!L)return'';const blocks=[];if(L.ungrouped.length)blocks.push(['',[...L.ungrouped].sort(byName)]);L.groups.forEach(g=>g.servers.length&&blocks.push([gPath(L,g.name).join(' › ')||g.name,[...g.servers].sort(byName)]));
    return blocks.map(([g,arr])=>`<div class="rg"><label class="rgh"><input type="checkbox" data-rgall="${esc(arr.join(','))}"> ${ic(pg==='pm2'?'bolt':'box',13)} ${esc(PGT[pg])}${g?` · ${esc(g)}`:''}</label>
      ${arr.map(n=>`<label class="rs"><input type="checkbox" value="${esc(n)}" ${R.sel.has(n)?'checked':''}>${esc(n)}</label>`).join('')}</div>`).join('')};
  modal(`<h3><span class="bigic" style="width:36px;height:36px;border-radius:11px">${ic('term',18)}</span> Run command on servers</h3>
   <div class="rwrap"><div class="rleft"><div class="small mut" style="margin-bottom:6px">Servers</div><div id="rsrv">${grp('docker')}${grp('pm2')}</div></div>
   <div class="rright">
     <div class="small mut">Saved commands</div><div id="rcmds" class="rcmds"></div>
     <textarea id="rcmd" spellcheck="false" placeholder="e.g.  df -h /   ·   docker ps   ·   pm2 list   ·   systemctl status nginx"></textarea>
     <div class="row" style="flex-wrap:wrap;gap:10px">
       <label class="toggle"><input type="checkbox" id="rsudo"><span></span>Run with sudo</label>
       <select id="rtmo"><option value="30">30s timeout</option><option value="120" selected>2 min timeout</option><option value="600">10 min timeout</option></select>
       <span class="grow"></span><button class="btn" id="rsave">${ic('download',14)} Save command</button><button class="btn primary" id="rgo">${ic('play',13)} Run</button></div>
     <div id="rres"></div></div></div>
   <div class="row end" style="margin-top:10px"><button class="btn ghost" id="mno">Close</button></div>`,'xl');
  $('#mno').onclick=closeModal;
  const upd=()=>{R.sel=new Set($$('#rsrv .rs input:checked').map(i=>i.value));$('#rgo').innerHTML=`${ic('play',13)} Run on ${R.sel.size} server${R.sel.size==1?'':'s'}`;
    $$('#rsrv [data-rgall]').forEach(g=>{const a=g.dataset.rgall.split(',');g.checked=a.every(n=>R.sel.has(n));g.indeterminate=!g.checked&&a.some(n=>R.sel.has(n))})};
  $('#rsrv').onchange=e=>{const g=e.target.closest('[data-rgall]');if(g){const a=g.dataset.rgall.split(',');$$('#rsrv .rs input').forEach(i=>{if(a.includes(i.value))i.checked=g.checked})}upd()};
  renderCmds();upd();
  $('#rsave').onclick=saveCmd;$('#rgo').onclick=()=>runCmd();
  $('#rcmd').onkeydown=e=>{if((e.ctrlKey||e.metaKey)&&e.key==='Enter'){e.preventDefault();runCmd()}};
  $('#rcmd').focus();
  if(R.last)showResults(R.last);
}
async function getLayouts(){const out={};for(const pg of ['docker','pm2']){try{out[pg]=(await api('/api/layout_get',{page:pg})).layout}catch(_){}}return out}
function renderCmds(){$('#rcmds').innerHTML=R.cmds.map(c=>`<span class="rc" data-cid="${esc(c.id)}" title="${esc(c.cmd)}">${c.sudo?ic('lock',11):''}${esc(c.name)}<i data-cdel="${esc(c.id)}" title="Delete">${ic('x',11)}</i></span>`).join('')||'<span class="dim small">None yet — type a command and press Save.</span>';
  $('#rcmds').onclick=async e=>{const del=e.target.closest('[data-cdel]');
    if(del){e.stopPropagation();try{R.cmds=(await api('/api/cmds',{op:'delete',id:del.dataset.cdel})).cmds;renderCmds();toast('Command deleted','ok',1500)}catch(er){toast(esc(er.message),'bad')}return}
    const c=R.cmds.find(x=>x.id===e.target.closest('[data-cid]')?.dataset.cid);if(c){$('#rcmd').value=c.cmd;$('#rsudo').checked=c.sudo;$('#rcmd').focus()}}}
async function saveCmd(){const cmd=$('#rcmd').value.trim();if(!cmd){toast('Type a command first','info');return}
  const box=$('#rres');const prev=box.innerHTML;
  box.innerHTML=`<div class="form" style="margin-top:6px"><label>Name for this command</label><div class="row"><input id="rname" placeholder="e.g. Restart nginx" style="flex:1"><button class="btn primary" id="rnok">Save</button><button class="btn ghost" id="rncancel">Cancel</button></div></div>`;
  $('#rname').focus();const back=()=>{box.innerHTML=prev};$('#rncancel').onclick=back;
  const go=async()=>{const name=$('#rname').value.trim();if(!name)return;try{R.cmds=(await api('/api/cmds',{op:'save',name,cmd,sudo:$('#rsudo').checked})).cmds;renderCmds();back();toast(`Saved <b>${esc(name)}</b>`,'ok')}catch(e){toast(esc(e.message),'bad')}};
  $('#rnok').onclick=go;$('#rname').onkeydown=e=>{if(e.key==='Enter')go()}}
async function runCmd(only){const cmd=$('#rcmd').value.trim(),sudo=$('#rsudo').checked,servers=only||[...R.sel];
  if(!cmd){toast('Type a command','info');return}if(!servers.length){toast('Tick at least one server','info');return}
  if(!only&&servers.length>1){const box=$('#rres');box.innerHTML=`<div class="note" style="margin-top:6px">Run <code>${esc(cmd)}</code>${sudo?' <b>with sudo</b>':''} on <b>${servers.length}</b> servers?
     <div class="row end" style="margin-top:8px"><button class="btn ghost" id="rcx">Cancel</button><button class="btn primary" id="rcy">Yes, run</button></div></div>`;
    const ok=await new Promise(r=>{$('#rcy').onclick=()=>r(true);$('#rcx').onclick=()=>r(false)});if(!ok){box.innerHTML='';return}}
  const res=only&&R.last?R.last:{cmd,results:[]};res.cmd=cmd;
  servers.forEach(s=>{res.results=res.results.filter(r=>r.server!==s);res.results.push({server:s,pending:true})});R.last=res;showResults(res);
  try{const j=await api('/api/multirun',{servers,cmd,sudo,timeout:$('#rtmo').value});
    j.results.forEach(r=>{const i=res.results.findIndex(x=>x.server===r.server);res.results[i]=r});}
  catch(e){res.results.forEach(r=>{if(r.pending){r.pending=false;r.output=e.message;r.rc=null}})}
  if($('#rres'))showResults(res)}
function showResults(res){const box=$('#rres');if(!box)return;
  const ok=res.results.filter(r=>r.rc===0).length,bad=res.results.filter(r=>!r.pending&&r.rc!==0).length;
  box.innerHTML=`<div class="rsum rcsum"><code>${esc(res.cmd)}</code><span class="grow"></span>${ok?`<span style="color:var(--ok)">✓ ${ok}</span>`:''}${bad?`<span style="color:var(--bad)">✗ ${bad}</span>`:''}</div>`+
   res.results.map(r=>`<details class="rr" ${res.results.length<=3||r.rc!==0?'open':''}><summary><b>${esc(r.server)}</b>${r.pending?'<span class="spin"></span>':r.rc===0?'<span class="hb ok">exit 0</span>':r.need_sudo?'<span class="hb bad">locked</span>':`<span class="hb bad">${r.rc==null?'error':'exit '+r.rc}</span>`}
     ${r.ms!=null?`<span class="dim small">${(r.ms/1000).toFixed(1)}s</span>`:''}<span class="grow"></span>${r.need_sudo?`<button class="btn sm" data-unl="${esc(r.server)}">${ic('lock',12)} Unlock &amp; retry</button>`:''}</summary>
     ${r.pending?'':`<pre class="term">${colorize(r.output||'(no output)')}</pre>`}</details>`).join('');
  $$('#rres [data-unl]').forEach(b=>b.onclick=async e=>{e.preventDefault();const s=b.dataset.unl;const keep=$('#mbox').innerHTML;
    const st={cmd:$('#rcmd').value,sudo:$('#rsudo').checked,sel:[...R.sel]};
    if(await askSudo(s)){await openRun(st.sel);$('#rcmd').value=st.cmd;$('#rsudo').checked=st.sudo;runCmd([s])}else openRun(st.sel).then(()=>{$('#rcmd').value=st.cmd;$('#rsudo').checked=st.sudo})});
}

// ---------- global search index ----------
async function ensureIndex(force){
  if(!force&&S.idx&&Date.now()-S.idx.t<90000)return S.idx;
  if(S.idxP)return S.idxP;
  S.idxP=api('/api/index',{force}).then(j=>{S.idx={...j,t:Date.now()};S.idxP=null;return S.idx}).catch(e=>{S.idxP=null;throw e});
  return S.idxP}
