// ---------- disk cleanup on many servers at once: pick the servers, scan them, see what can be freed, clean the chosen ones ----------
const FCC=[['docker_builder','Build cache','Docker build cache',0],['clogs_big','Big container logs','container log files over 100 MB (emptied)',0],
  ['journal','Journal > 200 MB','systemd journal shrunk to 200 MB',0],['rotated','Rotated logs','old rotated logs in /var/log (*.gz, *.1, *.old)',0],
  ['clogs_old','Old container logs','container log lines from before the chosen day (newer lines are kept)',0],['docker_images','Unused images','ALL Docker images not used by a container (pulled again when needed)',1],['docker_containers','Stopped containers','ALL stopped containers (compose can recreate them)',1]];
const FCS={clogs_old:'Old logs',docker_builder:'Build cache',clogs_big:'Big logs',journal:'Journal',rotated:'Rotated',docker_images:'Images',docker_containers:'Stopped'};
const FC={res:[],cats:new Set(FCC.filter(c=>!c[3]&&c[0]!=='clogs_old').map(c=>c[0])),sel:new Set(),open:new Set(),t:0};
const fcPicked=()=>{try{const v=JSON.parse(localStorage.getItem('kubeock.fcsel')||'null');return Array.isArray(v)?v:null}catch(_){return null}};
function fcPickSet(v){try{localStorage.setItem('kubeock.fcsel',JSON.stringify(v))}catch(_){}}
const fcFree=r=>r.est?[...FC.cats].reduce((a,k)=>a+(r.est[k]||0),0):0;
async function openFleetClean(){
  modal(`<div class="form fcm"><h3><span class="bigic" style="width:36px;height:36px;border-radius:11px">${ic('disk',18)}</span> Disk cleanup <span class="dim small" style="font-weight:400">the servers you choose</span></h3>
    <div id="fcb"></div>
    <div class="row" style="gap:8px;margin-top:12px;align-items:center"><span id="fcsum" class="small grow"></span><button class="btn ghost" id="fcch">${ic('edit',14)} Servers</button><button class="btn ghost" id="fcre">${ic('restart',14)} Scan again</button><button class="btn ghost" id="mno">Close</button><button class="btn primary" id="fcgo" disabled>${ic('trash',14)} Clean up</button></div></div>`,'xwide');
  $('#mno').onclick=closeModal;$('#fcre').onclick=()=>fcScan();$('#fcch').onclick=fcPick;
  const P=fcPicked();
  if(P&&P.length&&FC.res.length&&Date.now()-FC.t<5*60e3&&FC.res.map(r=>r.server).join()===P.join())fcDraw();else fcPick()}
// step 1: which servers (remembered). Quick picks: a group, the dashboard's watched servers, all, none
async function fcPick(){const b=$('#fcb');if(!b)return;
  $('#fcre').style.display='none';$('#fcch').style.display='none';$('#fcsum').innerHTML='';
  b.innerHTML=`<div class="uisk"><i></i><i></i><i></i><i></i><span class="dim small"><span class="spin"></span> loading servers…</span></div>`;
  const L={};try{await Promise.all(['docker','pm2'].map(pg=>api('/api/layout_get',{page:pg}).then(r=>L[pg]=r.layout)))}catch(e){b.innerHTML=`<div class="err">${esc(e.message)}</div>`;return}
  if(!$('#fcb'))return;
  const secs=[];for(const pg of ['docker','pm2']){const l=L[pg]||{groups:[],ungrouped:[]};
    for(const g of (l.groups||[]).filter(g=>!g.parent)){const s=gAll(l,g);if(s.length)secs.push({k:pg+':'+g.name,name:g.name,pg,color:g.color,s:[...new Set(s)].sort(byName)})}
    if((l.ungrouped||[]).length)secs.push({k:pg+':',name:(l.groups||[]).length?'Not in a group':(pg==='pm2'?'PM2 servers':'Docker servers'),pg,s:[...l.ungrouped].sort(byName)})}
  const all=[...new Set(secs.flatMap(x=>x.s))],P=fcPicked(),sel=new Set((P||[]).filter(n=>all.includes(n)));
  const host=Object.fromEntries(((typeof D!=='undefined'&&D.idx&&D.idx.servers)||[]).map(s=>[s.name,String(s.host||'').split('@').pop()]));
  const watch=(typeof dWatch==='function'?dWatch():[]).filter(n=>all.includes(n)),two=new Set(secs.map(x=>x.pg)).size>1;
  const draw=()=>{const q=($('#fcq')||{}).value||'';
    b.innerHTML=`<div class="fcqp"><span class="dim small">Quick pick:</span>${watch.length?`<button class="fccat" data-fqp="w">${ic('activity',12)} Watched <b>${watch.length}</b></button>`:''}
        ${secs.filter(x=>x.name!=='Not in a group'&&!/ servers$/.test(x.name)).map(x=>`<button class="fccat ${x.s.every(n=>sel.has(n))?'on':''}" data-fqp="${esc(x.k)}"><span class="godot" style="background:${x.color?TAGC[x.color]:avColor(x.name)}"></span>${esc(x.name)} <b>${x.s.length}</b></button>`).join('')}
        <span class="grow"></span><a data-fqp="all">All</a><a data-fqp="none">None</a></div>
      <div class="search" style="margin:10px 0 0"><span>${ic('search',14)}</span><input id="fcq" placeholder="Filter servers…" autocomplete="off" value="${esc(q)}"></div>
      <div class="fcpl">${secs.map(x=>{const vis=x.s.filter(n=>!q||(n+' '+(host[n]||'')).toLowerCase().includes(q.toLowerCase()));if(!vis.length)return'';
        return `<div class="fcph"><label><input type="checkbox" data-fsec="${esc(x.k)}" ${x.s.every(n=>sel.has(n))?'checked':''}> <b>${esc(x.name)}</b></label>${two?`<span class="dim small">${x.pg==='pm2'?'PM2':'Docker'}</span>`:''}<span class="dim small">${x.s.filter(n=>sel.has(n)).length} / ${x.s.length}</span></div>
          <div class="fcpg">${vis.map(n=>`<label class="fcpi ${sel.has(n)?'on':''}"><input type="checkbox" data-fsrv="${esc(n)}" ${sel.has(n)?'checked':''}><b>${esc(n)}</b>${host[n]&&host[n]!==n?`<small class="dim mono">${esc(host[n])}</small>`:''}</label>`).join('')}</div>`}).join('')||'<div class="dim" style="padding:20px">No servers on the Docker / PM2 pages yet.</div>'}</div>`;
    const f=$('#fcq');f.oninput=()=>{const p=f.selectionStart;draw();const g=$('#fcq');g.focus();g.setSelectionRange(p,p)};
    $('#fcsum').innerHTML=sel.size?`<b>${sel.size}</b> of ${all.length} server${all.length==1?'':'s'} chosen`:'<span class="dim">Choose the servers to check</span>';
    const go=$('#fcgo');go.innerHTML=`${ic('search',14)} Scan ${sel.size||''} server${sel.size==1?'':'s'}`;go.disabled=!sel.size;
    go.onclick=()=>{const v=all.filter(n=>sel.has(n));fcPickSet(v);go.onclick=fcRun;go.innerHTML=`${ic('trash',14)} Clean up`;fcScan()}};
  b.onclick=e=>{const a=e.target.closest('[data-fqp]');if(!a)return;const k=a.dataset.fqp;
    if(k==='all')all.forEach(n=>sel.add(n));else if(k==='none')sel.clear();else if(k==='w')watch.forEach(n=>sel.add(n));
    else{const x=secs.find(x=>x.k===k),on=x.s.every(n=>sel.has(n));x.s.forEach(n=>on?sel.delete(n):sel.add(n))}draw()};
  b.onchange=e=>{const t=e.target;if(t.dataset.fsrv)t.checked?sel.add(t.dataset.fsrv):sel.delete(t.dataset.fsrv);
    else if(t.dataset.fsec)secs.find(x=>x.k===t.dataset.fsec).s.forEach(n=>t.checked?sel.add(n):sel.delete(n));else return;draw()};
  draw()}
async function fcScan(only){const b=$('#fcb');if(!b)return;
  const P=fcPicked()||[];if(!only&&!P.length)return fcPick();
  $('#fcre').style.display='';$('#fcch').style.display='';$('#fcch').innerHTML=`${ic('edit',14)} Servers (${P.length})`;$('#fcgo').onclick=fcRun;$('#fcgo').innerHTML=`${ic('trash',14)} Clean up`;
  if(!only){b.onclick=b.onchange=null;b.innerHTML=`<div class="dim" style="padding:30px;text-align:center"><span class="spin"></span> Checking disks, logs and Docker on ${P.length} server${P.length==1?'':'s'}…<div class="small" style="margin-top:6px">usually 5–20 s</div></div>`;$('#fcgo').disabled=true}
  try{const j=await api('/api/cleanup_fleet',{op:'scan',servers:only?[only]:P});
    if(only)FC.res=FC.res.map(r=>r.server===only?j.results[0]:r);
    else{FC.res=j.results;FC.t=Date.now();FC.sel=new Set(j.results.filter(r=>fcFree(r)>50e6).map(r=>r.server))}
    if(FC.cats.has('clogs_old'))return fcOld();
    fcDraw()}catch(e){b.innerHTML=`<div class="err">${esc(e.message)}</div>`}}
async function fcOld(){const date=oldDate(oldGet()),srv=FC.res.filter(r=>r.est).map(r=>r.server);FC.oldd=date;if(!srv.length)return fcDraw();const tok=FC.oldTok=(FC.oldTok||0)+1;
  FC.res.forEach(r=>{if(r.est){r.est.clogs_old=0;r.oldp=1;r.olderr=''}});fcDraw();
  try{const j=await api('/api/cleanup_fleet',{op:'oldlogs',servers:srv,before:date});if(tok!==FC.oldTok)return;
    for(const x of j.results){const r=FC.res.find(r=>r.server===x.server);if(r&&r.est){r.est.clogs_old=x.bytes||0;r.olderr=x.error||''}}}
  catch(e){if(tok!==FC.oldTok)return;toast(esc(e.message),'bad')}
  FC.res.forEach(r=>r.oldp=0);if($('#fcb')&&!document.querySelector('.fcpl'))fcDraw()}
function fcDraw(){const b=$('#fcb');if(!b)return;
  const go=$('#fcgo');go.onclick=fcRun;go.innerHTML=`${ic('trash',14)} Clean up`;$('#fcre').style.display='';$('#fcch').style.display='';$('#fcch').innerHTML=`${ic('edit',14)} Servers (${(fcPicked()||[]).length})`;
  const ok=FC.res.filter(r=>r.est).sort((a,b)=>((b.root||{}).used/(b.root||{}).size||0)-((a.root||{}).used/(a.root||{}).size||0)),bad=FC.res.filter(r=>!r.est);
  const tot=k=>ok.filter(r=>FC.sel.has(r.server)).reduce((a,r)=>a+(r.est[k]||0),0);
  const cell=(r,k)=>{if(k==='clogs_old'&&r.oldp)return `<td class="mono"><span class="spin" style="width:10px;height:10px"></span></td>`;if(k==='clogs_old'&&r.olderr)return `<td class="dim small" title="${esc(r.olderr)}">${ic('alert',12)}</td>`;const v=r.est[k]||0;return `<td class="mono ${FC.cats.has(k)?'':'off'} ${v?'':'dim'}">${v?fmtB(v):'—'}</td>`};
  b.innerHTML=`<div class="fccats">${FCC.map(([k,l,t,risky])=>`<button class="fccat ${FC.cats.has(k)?'on':''} ${risky?'risky':''}" data-fcc="${k}" title="${esc(t)}">${risky?ic('alert',12):ic(FC.cats.has(k)?'check':'plus',12)} ${l} <b>${fmtB(tot(k))}</b></button>`).join('')}</div>
    ${FC.cats.has('clogs_old')?`<div class="fcold"><span class="small"><b>Old container logs:</b> delete lines older than</span>${oldPicker(oldGet())}<span class="dim small">keeps everything from <b>${esc(dayFmt(oldDate(oldGet())))}</b> on</span></div>`:''}
    ${[...FC.cats].some(k=>FCC.find(c=>c[0]===k)[3])?`<div class="note warn small" style="margin:8px 0 0">${ic('alert',13)} Risky options are on: unused images have to be pulled again, stopped containers are deleted.</div>`:''}
    <div class="fcwrap"><table class="fct"><thead><tr><th><input type="checkbox" id="fcall" ${ok.length&&ok.every(r=>FC.sel.has(r.server))?'checked':''}></th><th>Server</th><th>Disk /</th>${FCC.map(c=>`<th class="${FC.cats.has(c[0])?'':'off'}" title="${esc(c[2])}">${FCS[c[0]]}</th>`).join('')}<th>Will free</th></tr></thead><tbody>
    ${ok.map(r=>{const f=r.root||{},p=f.size?f.used/f.size*100:0,w=fcFree(r);
      return `<tr class="${FC.sel.has(r.server)?'sel':''}"><td><input type="checkbox" data-fcs="${esc(r.server)}" ${FC.sel.has(r.server)?'checked':''}></td>
        <td><b>${esc(r.server)}</b> <button class="icon-btn sm fcbig" data-fcbig="${esc(r.server)}" title="Find big files on ${esc(r.server)}">${ic('search',12)}</button>${r.elevated===false?` <span class="gst warn" title="Ran without sudo — numbers may be low">no sudo</span>`:''}</td>
        <td><div class="fcbar"><i style="width:${clamp(p)}%;background:${pgrad(p)}"></i></div><span class="small ${p>=90?'bad':p>=80?'warn':''}">${clamp(p)}%</span>${f.free!=null?` <span class="dim small">· ${fmtB(f.free)} free</span>`:''}</td>
        ${FCC.map(c=>cell(r,c[0])).join('')}<td class="mono"><b>${w?fmtB(w):'—'}</b></td></tr>`}).join('')}
    ${bad.map(r=>`<tr class="err"><td></td><td><b>${esc(r.server)}</b></td><td colspan="${FCC.length+2}"><span class="dim">${esc(r.error||'not checked')}</span> ${r.need_sudo?`<button class="btn sm" data-fcu="${esc(r.server)}">${ic('lock',12)} Unlock</button>`:`<button class="btn sm ghost" data-fcr="${esc(r.server)}">Retry</button>`}</td></tr>`).join('')}
    </tbody></table></div>
    ${!FC.res.length?'<div class="dim" style="padding:20px">No servers.</div>':''}`;
  oldWire(b,()=>fcOld());
  const n=ok.filter(r=>FC.sel.has(r.server)&&fcFree(r)>0),sum=n.reduce((a,r)=>a+fcFree(r),0);
  $('#fcsum').innerHTML=FC.cats.size?(n.length?`Will free about <b>${fmtB(sum)}</b> on <b>${n.length}</b> server${n.length>1?'s':''}`:'<span class="dim">Nothing to free on the chosen servers</span>'):'<span class="dim">Pick what to clean up above</span>';
  $('#fcgo').disabled=!n.length||!FC.cats.size;
  b.onclick=async e=>{const bg=e.target.closest('[data-fcbig]');if(bg)return openBigFiles(bg.dataset.fcbig);const c=e.target.closest('[data-fcc]'),u=e.target.closest('[data-fcu]'),rt=e.target.closest('[data-fcr]');
    if(c){const k=c.dataset.fcc;FC.cats.has(k)?FC.cats.delete(k):FC.cats.add(k);if(k==='clogs_old'&&FC.cats.has(k)&&(FC.oldd!==oldDate(oldGet())||FC.res.some(r=>r.est&&r.est.clogs_old==null)))return fcOld();return fcDraw()}
    if(u){u.disabled=true;try{await api('/api/disk',{server:u.dataset.fcu,part:'fast'})}catch(er){toast(esc(er.message),'bad');return fcDraw()}return fcScan(u.dataset.fcu)}
    if(rt){rt.disabled=true;return fcScan(rt.dataset.fcr)}};
  b.onchange=e=>{const t=e.target;if(t.id==='fcall'){ok.forEach(r=>t.checked?FC.sel.add(r.server):FC.sel.delete(r.server));return fcDraw()}
    if(t.dataset.fcs){t.checked?FC.sel.add(t.dataset.fcs):FC.sel.delete(t.dataset.fcs);fcDraw()}}}
async function fcRun(){const cats=FCC.filter(c=>FC.cats.has(c[0])),risky=cats.some(c=>c[3]);
  const jobs=FC.res.filter(r=>r.est&&FC.sel.has(r.server)).map(r=>({server:r.server,actions:cats.map(c=>c[0]).filter(k=>r.est[k]>0)})).filter(j=>j.actions.length);
  if(!jobs.length)return;const sum=jobs.reduce((a,j)=>a+j.actions.reduce((x,k)=>x+(FC.res.find(r=>r.server===j.server).est[k]||0),0),0);
  closeModal();
  const ok=await confirmBox(`Clean up <b>${jobs.length}</b> server${jobs.length>1?'s':''} (about <b>${fmtB(sum)}</b>)?
    <ul class="small" style="text-align:left;margin:8px 0 0 18px">${cats.map(c=>`<li>${c[3]?'<b style="color:var(--bad)">':''}${c[0]==='clogs_old'?`container log lines written before <b>${esc(dayFmt(oldDate(oldGet())))}</b> (newer lines are kept)`:esc(c[2])}${c[3]?'</b>':''}</li>`).join('')}</ul>
    <div class="small dim" style="margin-top:6px">${jobs.map(j=>esc(j.server)).join(', ')}</div><br><span class="dim">This cannot be undone.</span>`,'Clean up',risky);
  if(!ok)return openFleetClean();
  FC.t=Date.now();openFleetClean();$('#fcch').style.display='none';$('#fcgo').onclick=fcRun;$('#fcgo').innerHTML=`${ic('trash',14)} Clean up`;$('#fcb').innerHTML=`<div class="dim" style="padding:30px;text-align:center"><span class="spin"></span> Cleaning up ${jobs.length} server${jobs.length>1?'s':''}…</div>`;$('#fcgo').disabled=true;$('#fcre').disabled=true;
  let j;try{j=await api('/api/cleanup_fleet',{op:'run',jobs,before:oldDate(oldGet())})}catch(e){if($('#fcb'))$('#fcb').innerHTML=`<div class="err">${esc(e.message)}</div>`;if($('#fcre'))$('#fcre').disabled=false;return}
  const bad=j.results.filter(r=>!r.ok).length;
  toast(`Disk cleanup: freed <b>${fmtB(j.freed)}</b> on ${j.results.length} server${j.results.length>1?'s':''}${bad?` · ${bad} with errors`:''}`,bad?'bad':'ok',7000);
  FC.t=0;if(!$('#fcb'))return;$('#fcre').disabled=false;$('#fcsum').innerHTML=`Freed <b>${fmtB(j.freed)}</b> in total`;
  const draw=()=>{$('#fcb').innerHTML=`<div class="fcres">${j.results.map((r,i)=>`<div class="fcr ${r.ok?'ok':'bad'}"><div class="fcrh" data-fco="${i}">${ic(r.ok?'check':'alert',14)} <b>${esc(r.server)}</b><span class="grow"></span><span class="mono">${fmtB(r.freed)} freed</span><span class="dim small">${FC.open.has(i)?'hide':'details'}</span></div>
    ${FC.open.has(i)||!r.ok?`<pre class="wfout">${esc(r.output)}</pre>`:''}</div>`).join('')}</div>`;
    $('#fcb').onclick=e=>{const h=e.target.closest('[data-fco]');if(!h)return;const i=+h.dataset.fco;FC.open.has(i)?FC.open.delete(i):FC.open.add(i);draw()};$('#fcb').onchange=null};
  FC.open=new Set();draw()}
