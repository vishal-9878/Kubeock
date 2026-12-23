// ---------- container list ----------
function openServer(name,thenSelect){
  if(S.sel&&name&&S.sel.server!==name)forceCloseDetail();
  if(thenSelect&&S.page!=='docker'){S.page='docker';renderPTabs()}
  if(S.fserver!==name){S.picked.clear();S.rpicked.clear();if(S.dtab!=='containers'){S.dtab='containers';$$('#dtabs a').forEach(x=>x.classList.toggle('on',x.dataset.dt==='containers'));['#fseg','#llive'].forEach(x=>$(x).classList.remove('hidden'))}}
  applyMode(S.page);
  S.fserver=name;syncDtabs();setView('list');$('#q').value='';renderLHead();renderRows();
  if(S.mode==='pm2'){if(name)pm2Scan();if($('#flive').checked)startLive();return}
  scan(name||undefined).then(()=>{if(thenSelect){const c=S.containers.find(x=>x.server===thenSelect.server&&x.name===thenSelect.name);if(c&&(!S.sel||S.sel.name!==c.name))select(c)}});
  if(thenSelect)select(thenSelect);
  if($('#flive').checked)startLive();
}
function monPanel(s){const m=s.m||{},cpu=cpuPct(m),pm=S.mode==='pm2';
  const rc=(p,label,sub)=>p==null?'':`<div class="mcard">${ring(p,label)}<div style="min-width:0"><h5>${label}</h5><div class="sm2">${sub}</div></div></div>`;
  let work;
  if(pm){const ps=pmSum(s.name);work=`<div class="mcard" style="display:block"><h5>PM2 processes</h5>${ps?`<div class="big">${ps.on}<span class="sm2"> online</span></div><div class="sm2">${ps.all-ps.on} stopped${ps.locked?` · ${ps.locked} locked`:''}</div><div class="cbar"><i style="width:${ps.all?ps.on/ps.all*100:0}%"></i></div>`:'<div class="sm2">loading…</div>'}</div>`}
  else{const cs=S.containers.filter(c=>c.server===s.name),run=cs.length?cs.filter(c=>c.running).length:m.run,all=cs.length||m.all;
    work=`<div class="mcard" style="display:block"><h5>Containers</h5>${all!=null?`<div class="big">${run}<span class="sm2"> running</span></div><div class="sm2">${all-run} stopped · ${all} total</div><div class="cbar ${all?'':'none'}"><i style="width:${all?run/all*100:0}%"></i></div>`:`<div class="sm2">${m.hasdocker===false?'Docker not installed':'loading…'}</div>`}</div>`}
  const kv=[['OS',m.os],['Uptime',m.uptime&&fmtUp(m.uptime)],['Docker',!pm&&m.ver],['Address',s.host]].filter(x=>x[1]);
  return rc(cpu,'CPU',m.load!=null?`load ${m.load} on ${m.nproc} vCPU`:'')+rc(m.mem,'Memory','RAM in use')+rc(m.disk,'Disk','root filesystem (/)')+work
    +(kv.length?`<div class="mcard"><div class="kv2">${kv.map(([k,v])=>`<span>${k}</span><b title="${esc(v)}">${esc(v)}${k==='Address'?cpBtn(ipOf(v),'IP'):''}</b>`).join('')}</div></div>`:'')}
function renderLHead(){
  const s=S.fleet.find(x=>x.name===S.fserver);
  $('#ltitle').innerHTML=S.fserver?`<span class="pulse st-${s?.state||'ok'}" style="margin:0"></span>${esc(S.fserver)}${tagChip(s&&s.tag)}${s?.protected?` <span class="tag prot" title="Changes ask you to type the server name">${ic('shield',11)} protected</span>`:''}`:`${ic('globe',22)} All servers`;
  $('#lsub').innerHTML=S.fserver?`${esc(s?.host||'')}${cpBtn(ipOf(s?.host),'IP')}`:`${S.fleet.filter(x=>!OFF.includes(x.state)).length} servers online`;
  const m=s?.m||{},chip=(l,p)=>p==null?'':`<div class="chip">${l} <div class="mbar"><i style="width:${clamp(p)}%;background:${pgrad(p)}"></i></div><b>${clamp(p)}%</b></div>`;
  $('#lmetrics').innerHTML='';void chip;
  $('#lmon').innerHTML=S.fserver&&s?monPanel(s):'';
  modeCounts();
}
async function scan(server){
  const b=$('#rescan');b.disabled=true;b.innerHTML='<span class="spin"></span> Scanning';
  if(!S.containers.some(c=>!server||c.server===server))$('#rows').innerHTML=`<div class="grp">${'<div class="sk" style="height:52px;margin:8px;border-radius:10px"></div>'.repeat(6)}</div>`;
  try{const j=await api('/api/scan',{server});mergeFleet(j.servers);S.containers=j.containers;
    const ks=new Set(S.containers.map(c=>c.server+'/'+c.name));[...S.picked].forEach(k=>ks.has(k)||S.picked.delete(k))}
  catch(e){toast(esc(e.message),'bad')}
  finally{b.disabled=false;b.innerHTML=ic('restart',15)+' Refresh'}
  renderLHead();renderRows();
  if(S.sel&&S.sel.kind!=='pm2'){const c=S.containers.find(c=>c.server===S.sel.server&&c.name===S.sel.name);if(c){S.sel=c;renderHead()}}
}
function scoped(){return S.containers.filter(c=>!S.fserver||c.server===S.fserver)}
function filtered(){
  const q=$('#q').value.toLowerCase().trim().split(/\s+/).filter(Boolean);
  return scoped().filter(c=>(S.filter==='all'||(S.filter==='run')===c.running)&&(!$('#fcomp').checked||c.files.length)
    &&q.every(w=>(c.server+' '+c.name+' '+c.image+' '+c.project+' '+c.workdir+' '+c.ports).toLowerCase().includes(w)));
}
function shortStatus(st){let m;
  if((m=st.match(/^Up (.+?)( \((healthy|unhealthy|health: starting)\))?$/)))return{t:'up '+m[1].replace('About ','~'),h:m[3]};
  if((m=st.match(/^Exited \((\d+)\) (.+)$/)))return{t:`exit ${m[1]} · ${m[2]}`};return{t:st}}
function portsOf(p){const out=[],seen=new Set();for(const m of (p||'').matchAll(/:(\d+)->(\d+)\/(tcp|udp)/g)){const k=m[1]+'>'+m[2];if(!seen.has(k)){seen.add(k);out.push(`:${m[1]}→${m[2]}`)}}return out}
function bar(l,p,txt){const w=clamp(p);return `<div class="bar"><span>${l}</span><div class="t"><i style="width:${Math.max(w,p>0?2:0)}%;background:${pgrad(w)}"></i></div><em>${txt??(p.toFixed(1)+'%')}</em></div>`}
function groupItems(k){return filtered().filter(c=>(S.fserver?'':c.server+'  ›  ')+(c.project||'Standalone containers')===k)}
function renderRows(quiet){
  renderBulk();
  if(S.mode==='pm2')return renderPm2Rows(quiet);
  if(S.dtab!=='containers')return renderRes();
  const sc=scoped();$('#c-all').textContent=sc.length;$('#dt-containers').textContent=sc.length;$('#c-run').textContent=sc.filter(c=>c.running).length;$('#c-stop').textContent=sc.filter(c=>!c.running).length;
  const rows=filtered(),groups=new Map();
  rows.forEach(c=>{const k=(S.fserver?'':c.server+'  ›  ')+(c.project||'Standalone containers');if(!groups.has(k))groups.set(k,[]);groups.get(k).push(c)});
  if(!rows.length){$('#rows').innerHTML=sc.length?`<div class="empty ecard"><div class="bigic">${ic('search',22)}</div><b>No containers match</b><div class="emsg">Try a different filter, or clear it.</div></div>`
      :!scanning?`<div class="empty ecard"><div class="bigic">${ic('box',22)}</div><b>No containers ${S.fserver?'on this server':'yet'}</b><div class="emsg">${((S.fleet.find(x=>x.name===S.fserver)||{}).m||{}).hasdocker===false?'Docker is not installed on this server (or this user cannot use it).':'There are no containers here. Start one with <code>docker run</code> or a compose file, then press <b>Refresh</b>.'}</div></div>`:'';return}
  $('#rows').innerHTML=[...groups].map(([k,arr],gi)=>{const run=arr.filter(c=>c.running).length,col=S.collapsed[k];
    const allp=arr.every(c=>S.picked.has(c.server+'/'+c.name));
    return `<div class="grp ${quiet?'':'anim'}" style="animation-delay:${Math.min(gi,8)*40}ms"><div class="ghead" data-g="${esc(k)}"><input type="checkbox" class="ck" data-gpick="${esc(k)}" ${allp?'checked':''} title="Select all in this group"><span class="chev ${col?'':'open'}">${ic('chev',14)}</span><span class="gico">${ic(arr[0].project?'box':'term',14)}</span>
      <b>${esc(k)}</b><span class="dim mono small" style="overflow:hidden;text-overflow:ellipsis;white-space:nowrap;min-width:0">${esc(arr[0].project?arr[0].workdir:'')}</span><span class="grow"></span>
      <span class="gcount"><span style="color:var(--ok)">●</span> ${run}/${arr.length}</span>${arr.some(c=>c.files&&c.files.length)?`<button class="btn ghost sm gstk" data-stk="${esc(k)}" title="Actions for the whole stack: up, pull, restart, stop, start, down, logs">${ic('layers',13)} Stack ▾</button>`:''}</div>
      ${col?'':arr.map(row).join('')}</div>`}).join('');
}
function row(c){
  const st=S.stats[c.server+'/'+c.name],ss=shortStatus(c.status),ports=portsOf(c.ports),sel=S.sel&&S.sel.server===c.server&&S.sel.name===c.name;
  const pk=c.server+'/'+c.name;
  return `<div class="crow dk ${sel?'sel':''} ${S.picked.has(pk)?'picked':''}" data-s="${esc(c.server)}" data-n="${esc(c.name)}">
    <div><input type="checkbox" class="ck" data-pick="${esc(pk)}" ${S.picked.has(pk)?'checked':''} title="Select"></div>
    <div><span class="spill ${c.running?'run':'stop'}"><i></i>${c.running?'RUNNING':'STOPPED'}</span></div>
    <div class="c-name"><b title="${esc(c.name)}">${esc(c.name)}</b><span title="${esc(c.image)}">${esc(c.image)}</span></div>
    <div class="c-ports ports">${ports.slice(0,3).map(p=>`<span class="port">${p}</span>`).join('')}${ports.length>3?`<span class="dim small">+${ports.length-3}</span>`:''}</div>
    <div class="c-up">${esc(ss.t)}${ss.h==='healthy'?'<span class="hb ok">healthy</span>':ss.h==='unhealthy'?'<span class="hb bad">unhealthy</span>':''}</div>
    <div class="bars">${st?bar('CPU',st.cpu)+bar('MEM',st.memp,st.mem.split('/')[0].trim()):c.running&&S.liveTimer?'<span class="dim small"><span class="spin" style="width:9px;height:9px"></span> stats…</span>':''}</div>
  </div>`}
$('#rows').addEventListener('click',e=>{
  if(S.mode!=='docker'||S.dtab!=='containers')return;
  const pk=e.target.closest('[data-pick]');if(pk){e.stopPropagation();S.picked.has(pk.dataset.pick)?S.picked.delete(pk.dataset.pick):S.picked.add(pk.dataset.pick);renderRows(true);return}
  const gp=e.target.closest('[data-gpick]');if(gp){e.stopPropagation();const arr=groupItems(gp.dataset.gpick),all=arr.every(c=>S.picked.has(c.server+'/'+c.name));
    arr.forEach(c=>all?S.picked.delete(c.server+'/'+c.name):S.picked.add(c.server+'/'+c.name));renderRows(true);return}
  const sk=e.target.closest('[data-stk]');if(sk){e.stopPropagation();stackMenu(sk,sk.dataset.stk);return}
  const g=e.target.closest('[data-g]');if(g){S.collapsed[g.dataset.g]=!S.collapsed[g.dataset.g];renderRows();return}
  const r=e.target.closest('.crow');if(r){const c=S.containers.find(x=>x.server===r.dataset.s&&x.name===r.dataset.n);if(c)select(c)}
});
$('#q').addEventListener('input',renderRows);$('#fcomp').addEventListener('change',renderRows);
$('#fseg').onclick=e=>{const b=e.target.closest('[data-f]');if(!b)return;S.filter=b.dataset.f;$$('#fseg button').forEach(x=>x.classList.toggle('on',x===b));renderRows()};
$('#rescan').onclick=()=>S.mode==='pm2'?pm2Scan():S.dtab!=='containers'?loadRes(S.dtab):scan(S.fserver||undefined);

