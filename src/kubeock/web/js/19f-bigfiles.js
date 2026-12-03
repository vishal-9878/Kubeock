// ---------- big file finder: files over N MB on a server; empty / delete them or open their folder ----------
const BF={server:null,path:'/',min:1024,xdev:true,res:null,sel:new Set(),busy:false};
const BFK={log:['logs','Log'],clog:['box','Container log'],archive:['archive','Archive'],dump:['alert','Dump'],file:['file','File'],docker:['box','Docker'],db:['disk','Database'],system:['lock','System']};
function openBigFiles(server,path){if(BF.server!==server){BF.res=null;BF.sel=new Set()}BF.server=server;if(path)BF.path=path;
  modal(`<div class="form bfm"><h3><span class="bigic" style="width:36px;height:36px;border-radius:11px">${ic('search',18)}</span> Big files · ${esc(server)}</h3>
    <div class="row bfctl" style="gap:8px;align-items:center;flex-wrap:wrap">
      <input id="bfp" class="mono" value="${esc(BF.path)}" placeholder="/" style="flex:1;min-width:160px" spellcheck="false">
      <select id="bfm" style="width:auto">${[[100,'over 100 MB'],[500,'over 500 MB'],[1024,'over 1 GB'],[5120,'over 5 GB']].map(([v,l])=>`<option value="${v}" ${BF.min===v?'selected':''}>${l}</option>`).join('')}</select>
      <label class="toggle" title="Do not go into other mounted disks under this folder"><input type="checkbox" id="bfx" ${BF.xdev?'checked':''}><span></span><div>this disk only</div></label>
      <button class="btn primary" id="bfgo">${ic('search',14)} Find</button></div>
    <div id="bfb" style="margin-top:10px"></div>
    <div class="row" style="gap:8px;margin-top:12px;align-items:center"><span id="bfsum" class="small grow"></span>
      <button class="btn ghost" id="mno">Close</button><button class="btn" id="bfempty" disabled>${ic('eraser',14)} Empty</button><button class="btn danger" id="bfdel" disabled>${ic('trash',14)} Delete</button></div></div>`,'xwide');
  $('#mno').onclick=closeModal;$('#bfgo').onclick=bfFind;$('#bfp').onkeydown=e=>{if(e.key==='Enter')bfFind()};
  $('#bfdel').onclick=()=>bfAct('delete');$('#bfempty').onclick=()=>bfAct('empty');
  if(BF.res)bfDraw();else bfFind()}
async function bfFind(){BF.path=$('#bfp').value.trim()||'/';BF.min=+$('#bfm').value;BF.xdev=$('#bfx').checked;BF.sel=new Set();
  $('#bfb').innerHTML=`<div class="dim" style="padding:30px;text-align:center"><span class="spin"></span> Searching ${esc(BF.path)} for files ${esc($('#bfm').selectedOptions[0].text)}…<div class="small" style="margin-top:6px">can take up to a minute and a half on big disks</div></div>`;
  $('#bfgo').disabled=true;$('#bfsum').innerHTML='';
  try{BF.res=await api('/api/bigfiles',{server:BF.server,op:'find',path:BF.path,min:BF.min,xdev:BF.xdev})}catch(e){BF.res=null;if($('#bfb'))$('#bfb').innerHTML=`<div class="err">${esc(e.message)}</div>`}
  if($('#bfgo'))$('#bfgo').disabled=false;if(BF.res)bfDraw()}
function bfDraw(){const b=$('#bfb');if(!b)return;const r=BF.res,F=r.files,tot=F.reduce((a,f)=>a+f.size,0);
  const dir=p=>p.replace(/\/[^/]*$/,'')||'/';
  b.innerHTML=`${r.df?`<div class="bfdf"><b class="mono">${esc(r.df.mount)}</b><div class="fcbar" style="width:120px"><i style="width:${clamp(r.df.used/r.df.size*100)}%;background:${pgrad(r.df.used/r.df.size*100)}"></i></div><span class="small">${clamp(r.df.used/r.df.size*100)}% used · <b style="color:var(--ok)">${fmtB(r.df.free)} free</b> of ${fmtB(r.df.size)}</span>
      <span class="grow"></span><span class="small dim">${F.length} file${F.length===1?'':'s'} · ${fmtB(tot)}${r.truncated?' · showing the biggest 300':''}</span></div>`:''}
    ${r.elevated?'':`<div class="note warn small" style="margin-bottom:8px">Searched without sudo — folders your user cannot read were skipped.${r.can_sudo?` <button class="btn sm" id="bfsudo">${ic('lock',12)} Unlock sudo and search again</button>`:''}</div>`}
    ${F.length?`<div class="fcwrap" style="margin-top:0"><table class="fct bft"><thead><tr><th><input type="checkbox" id="bfall"></th><th>Size</th><th>File</th><th>Kind</th><th>Owner</th><th>Modified</th><th></th></tr></thead><tbody>
    ${F.map((f,i)=>{const k=BFK[f.kind]||BFK.file,can=f.del||f.empty;
      return `<tr class="${BF.sel.has(i)?'sel':''} ${can?'':'locked'}"><td>${can?`<input type="checkbox" data-bfs="${i}" ${BF.sel.has(i)?'checked':''}>`:`<span title="${esc(f.hint)}">${ic('lock',12)}</span>`}</td>
        <td class="mono"><b>${fmtB(f.size)}</b></td>
        <td class="bfpath" title="${esc(f.path)}"><span class="dim mono">${esc(dir(f.path))}/</span><b class="mono">${esc(f.path.split('/').pop())}</b>${f.hint?`<div class="dim small">${esc(f.hint)}</div>`:''}</td>
        <td><span class="bfk k-${f.kind}">${ic(k[0],11)} ${k[1]}</span></td><td class="small">${esc(f.user)}</td><td class="small dim">${f.t?ago(f.t*1000):''}</td>
        <td class="bfacts"><button class="icon-btn sm" data-bfo="${i}" title="Open folder in Files">${ic('folder',13)}</button>${f.empty?`<button class="icon-btn sm" data-bfe="${i}" title="Empty (size 0, file stays)">${ic('eraser',13)}</button>`:''}${f.del?`<button class="icon-btn sm" data-bfd="${i}" title="Delete">${ic('trash',13)}</button>`:''}</td></tr>`}).join('')}
    </tbody></table></div>`:`<div class="empty ecard"><div class="bigic">${ic('check',22)}</div><b>No files over ${fmtB(r.min*1048576)} in ${esc(r.path)}</b><div class="emsg">Try a smaller size, or untick “this disk only” to look into other mounted disks too.</div></div>`}`;
  bfSum();
  if($('#bfsudo'))$('#bfsudo').onclick=async()=>{if(await askSudo(BF.server))bfFind()};
  b.onchange=e=>{const t=e.target;if(t.id==='bfall'){F.forEach((f,i)=>(f.del||f.empty)&&(t.checked?BF.sel.add(i):BF.sel.delete(i)));return bfDraw()}
    if(t.dataset.bfs!=null){const i=+t.dataset.bfs;t.checked?BF.sel.add(i):BF.sel.delete(i);t.closest('tr').classList.toggle('sel',t.checked);bfSum()}};
  b.onclick=e=>{const o=e.target.closest('[data-bfo]'),em=e.target.closest('[data-bfe]'),d=e.target.closest('[data-bfd]');
    if(o){closeModal();return openFiles(BF.server,dir(F[+o.dataset.bfo].path))}
    if(em)return bfAct('empty',[+em.dataset.bfe]);if(d)return bfAct('delete',[+d.dataset.bfd])}}
function bfSum(){const F=(BF.res||{}).files||[],s=[...BF.sel].map(i=>F[i]).filter(Boolean),size=s.reduce((a,f)=>a+f.size,0);
  $('#bfsum').innerHTML=s.length?`<b>${s.length}</b> chosen · <b>${fmtB(size)}</b>`:'<span class="dim">Tick files to empty or delete several at once</span>';
  $('#bfdel').disabled=!s.length||s.some(f=>!f.del);$('#bfempty').disabled=!s.length||s.some(f=>!f.empty);
  $('#bfdel').title=s.some(f=>!f.del)?'Some chosen files can only be emptied':'';$('#bfempty').title=s.some(f=>!f.empty)?'Archives and dumps can only be deleted':''}
async function bfAct(op,idx){const F=BF.res.files,list=(idx||[...BF.sel]).map(i=>F[i]).filter(f=>f&&(op==='delete'?f.del:f.empty));if(!list.length)return;
  const size=list.reduce((a,f)=>a+f.size,0),srv=BF.server;
  closeModal();
  const ok=await confirmBox(`${op==='delete'?'Delete':'Empty'} <b>${list.length}</b> file${list.length>1?'s':''} (${fmtB(size)}) on <b>${esc(srv)}</b>?
    <ul class="small mono bfconf">${list.slice(0,12).map(f=>`<li>${esc(f.path)} <span class="dim">${fmtB(f.size)}</span></li>`).join('')}${list.length>12?`<li class="dim">…and ${list.length-12} more</li>`:''}</ul>
    <span class="dim small">${op==='delete'?'Files a running program still has open are skipped (deleting them would free nothing until it restarts) — empty those instead.':'Each file stays where it is, with size 0. Programs writing to it keep working.'}<br>This cannot be undone.</span>`,op==='delete'?'Delete':'Empty',op==='delete');
  if(!ok)return openBigFiles(srv);
  openBigFiles(srv);$('#bfb').innerHTML=`<div class="dim" style="padding:30px;text-align:center"><span class="spin"></span> ${op==='delete'?'Deleting':'Emptying'}…</div>`;
  let j;try{j=await api('/api/bigfiles',{server:srv,op,paths:list.map(f=>f.path)})}catch(e){toast(esc(e.message),'bad');return bfDraw()}
  const c=s=>j.results.filter(r=>r.status===s).length,inuse=j.results.filter(r=>r.status==='inuse');
  toast(`${op==='delete'?'Deleted':'Emptied'} <b>${c('ok')}</b> of ${list.length}${j.freed?` · freed <b>${fmtB(j.freed)}</b> on ${esc(j.mount||'disk')}`:''}${inuse.length?` · ${inuse.length} in use, not deleted — empty ${inuse.length>1?'them':'it'} instead`:''}${c('failed')?` · ${c('failed')} failed`:''}${c('skipped')?` · ${c('skipped')} skipped (already gone or not a regular file)`:''}`,
    c('failed')||inuse.length?'bad':'ok',8000);
  if($('#bfb'))bfFind()}
