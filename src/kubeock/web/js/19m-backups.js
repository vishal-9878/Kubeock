// ---------- backup manager ----------
const BK={jobs:[],runs:[]};
const BKK={db:['disk','Database'],volume:['box','Docker volume'],files:['folder','Folder']};
const BKE={postgres:'PostgreSQL',mysql:'MySQL / MariaDB',mongo:'MongoDB'};
async function openBackups(){
  modal(`<div class="form bkm"><h3><span class="bigic" style="width:36px;height:36px;border-radius:11px">${ic('archive',18)}</span> Backups <span class="dim small" style="font-weight:400">databases, Docker volumes and folders — saved on the server, checked, old ones removed</span></h3>
    <div id="bkb"><div class="uisk"><i></i><i></i><i></i><i></i><span class="dim small"><span class="spin"></span> loading…</span></div></div>
    <div class="row" style="gap:8px;margin-top:12px"><span class="grow"></span><button class="btn ghost" id="mno">Close</button><button class="btn primary" id="bknew">${ic('plus',14)} New backup</button></div></div>`,'xwide');
  $('#mno').onclick=closeModal;$('#bknew').onclick=()=>bkEdit(null);bkList()}
async function bkList(){let j;try{j=await api('/api/backups',{op:'list'})}catch(e){$('#bkb')&&($('#bkb').innerHTML=`<div class="err">${esc(e.message)}</div>`);return}
  BK.jobs=j.jobs;BK.runs=j.runs;const el=$('#bkb');if(!el)return;
  if(!BK.jobs.length){el.innerHTML=`<div class="empty ecard"><div class="bigic">${ic('archive',22)}</div><b>No backups yet</b><div class="emsg">Back up a PostgreSQL / MySQL / MongoDB container, a Docker volume or a folder — now or on a schedule. Files are kept on the same server (copy them elsewhere for real safety) and only the newest few are kept.</div></div>`;return}
  el.innerHTML=`<div class="wfcards">${BK.jobs.map(b=>{const l=b.last,run=BK.runs.find(r=>r.job===b.id&&r.status==='running');
    const what=b.kind==='db'?`${BKE[b.engine]} · ${b.container}${b.db?' / '+b.db:' (all databases)'}`:b.kind==='volume'?`volume ${b.volume}`:b.path;
    return `<div class="wfc"><div class="wfch"><b>${ic(BKK[b.kind][0],13)} ${esc(b.name)}</b>${run?'<span class="gst warn">running…</span>':l?`<span class="gst ${l.ok?'ok':'bad'}" title="${esc(l.error||'')}">${l.ok?'last ok · '+fmtB(l.size):'last failed'}</span>`:''}</div>
      <div class="small">${esc(what)}</div><div class="dim small mono">${esc(b.server)}:${esc(b.dest)} · keep ${b.keep}</div>
      ${b.schedule&&b.schedule.on?`<div class="wfsch">${ic('clock',12)} ${esc(wfSchedText(b.schedule))}${b.next?` · <span class="dim">next ${esc(wfIn(b.next))}</span>`:''}</div>`:''}
      ${l?`<div class="dim small">${esc(ago(l.t*1000))}${l.trigger==='schedule'?' (scheduled)':''}</div>`:''}
      <div class="row" style="gap:6px;margin-top:auto"><button class="btn primary sm" data-bkrun="${b.id}" ${run?'disabled':''}>${ic('play',12)} Back up now</button><button class="btn ghost sm" data-bkf="${b.id}">${ic('list',12)} Files</button><span class="grow"></span>
        <button class="icon-btn sm" data-bked="${b.id}" title="Edit">${ic('edit',14)}</button><button class="icon-btn sm" data-bkdel="${b.id}" title="Delete the job (backup files stay)">${ic('trash',14)}</button></div></div>`}).join('')}</div>`;
  el.onclick=async e=>{const t=e.target.closest('button');if(!t)return;const b=BK.jobs.find(x=>x.id===(t.dataset.bkrun||t.dataset.bkf||t.dataset.bked||t.dataset.bkdel));
    if(t.dataset.bkrun){t.disabled=true;try{const j=await api('/api/backups',{op:'run',id:b.id});bkWatch(j.run,b)}catch(er){toast(esc(er.message),'bad')}bkList();return}
    if(t.dataset.bkf)return bkFiles(b);if(t.dataset.bked)return bkEdit(b);
    if(t.dataset.bkdel){if(!sure2(t,'Delete this backup job? Its files stay on the server.'))return;try{await api('/api/backups',{op:'delete',id:b.id});toast('Backup job deleted','ok')}catch(er){toast(esc(er.message),'bad')}bkList()}}}
async function bkWatch(rid,b){toast(`Backing up <b>${esc(b.name)}</b>…`,'info',2500);
  for(let i=0;i<7200;i++){await new Promise(r=>setTimeout(r,1000));let r;try{r=(await api('/api/backups',{op:'status',run:rid})).run}catch(_){return}
    if(r.status==='running')continue;
    toast(r.status==='ok'?(r.what==='restore'?`Restored <b>${esc(b.name)}</b>`:`Backup <b>${esc(b.name)}</b> done · ${fmtB(r.size)}${r.pruned&&r.pruned.length?` · ${r.pruned.length} old removed`:''}`)
      :`${r.what==='restore'?'Restore':'Backup'} <b>${esc(b.name)}</b> failed: ${esc((r.output||'').split('\n').filter(l=>!/^@@/.test(l)).slice(-2).join(' ')||'see the server')}`,r.status==='ok'?'ok':'bad',9000);
    if($('#bkb'))bkList();return}}
async function bkFiles(b){const el=$('#bkb');el.innerHTML=`<div class="dim" style="padding:20px"><span class="spin"></span> listing backups of ${esc(b.name)}…</div>`;
  let F;try{F=(await api('/api/backups',{op:'files',id:b.id})).files}catch(e){el.innerHTML=`<div class="err">${esc(e.message)}</div>`;return}
  el.innerHTML=`<div class="row" style="gap:8px;align-items:center;margin-bottom:10px"><button class="btn sm ghost" id="bkback">${ic('back',13)} All backups</button><b>${esc(b.name)}</b><span class="dim small mono">${esc(b.server)}:${esc(b.dest)}</span><span class="grow"></span>
      <button class="btn sm ghost" id="bkopen">${ic('folder',12)} Open folder</button></div>
    ${F.length?`<div class="fcwrap" style="margin-top:0"><table class="fct"><thead><tr><th>Backup</th><th>Size</th><th>Made</th><th></th></tr></thead><tbody>
      ${F.map((f,i)=>`<tr><td class="mono small">${esc(f.path.split('/').pop())}</td><td class="mono">${fmtB(f.size)}</td><td class="small">${esc(new Date(f.t*1000).toLocaleString())} <span class="dim">· ${esc(ago(f.t*1000))}</span></td>
        <td style="text-align:right"><button class="btn sm" data-bkr="${i}">${ic('restart',12)} Restore</button></td></tr>`).join('')}</tbody></table></div>`
      :'<div class="dim" style="padding:20px">No backup files yet.</div>'}`;
  $('#bkback').onclick=bkList;$('#bkopen').onclick=()=>{closeModal();openFiles(b.server,b.dest)};
  el.onclick=async e=>{const t=e.target.closest('[data-bkr]');if(!t)return;const f=F[+t.dataset.bkr];
    closeModal();const ok=await confirmBox(`Restore <b>${esc(b.name)}</b> on <b>${esc(b.server)}</b> from<br><code>${esc(f.path.split('/').pop())}</code> (${esc(new Date(f.t*1000).toLocaleString())})?<br><br>
      <b style="color:var(--bad)">${b.kind==='db'?`This writes the backup into ${esc(b.container)}${b.db?' / '+esc(b.db):''} — current data can be overwritten${b.engine==='mongo'?' (collections are dropped first)':''}.`:`Files in ${esc(b.kind==='volume'?'volume '+b.volume:b.path)} are overwritten by the backup's copies.`}</b><br><span class="dim">Make a fresh backup first if you are not sure.</span>`,'Restore',true);
    openBackups();if(!ok)return;
    try{const j=await api('/api/backups',{op:'restore',id:b.id,file:f.path});bkWatch(j.run,b)}catch(er){toast(esc(er.message),'bad')}}}
async function bkEdit(b){const srv=((D.idx||{}).servers||[]).map(s=>s.name).sort(byName);
  b=b?JSON.parse(JSON.stringify(b)):{name:'',server:srv[0]||'',kind:'db',engine:'postgres',container:'',db:'',user:'',volume:'',path:'',dest:'/var/backups/kubeock',keep:7,schedule:{}};
  b.schedule=Object.assign({on:false,kind:'daily',time:'02:00',days:[0,1,2,3,4,5,6],minutes:1440},b.schedule||{});let det=null;
  const detect=async()=>{det=null;draw();try{det=await api('/api/backups',{op:'detect',server:b.server})}catch(e){det={dbs:[],volumes:[],containers:[],error:e.message}}
    if(b.kind==='db'&&!b.container&&det.dbs[0]){b.container=det.dbs[0].container;b.engine=det.dbs[0].engine}if(b.kind==='volume'&&!b.volume&&det.volumes[0])b.volume=det.volumes[0];draw()};
  const sync=()=>{const v=id=>{const x=$('#bk_'+id);return x?x.value.trim():undefined};
    ['name','server','engine','container','db','user','volume','path','dest'].forEach(k=>{const x=v(k);if(x!==undefined)b[k]=x});b.keep=+v('keep')||7;
    const c=b.schedule;c.on=$('#wfson').checked;c.kind=$('#wfsk').value;c.time=$('#wfst').value||'02:00';c.minutes=Math.round((+$('#wfsm').value||1)*(+$('#wfsu').value));c.days=$$('[data-wday].on').map(x=>+x.dataset.wday)};
  const draw=()=>{const o=(v,l,cur)=>`<option value="${esc(v)}" ${v===cur?'selected':''}>${esc(l)}</option>`;
    $('#mbox').innerHTML=`<div class="form bkm"><h3>${ic('archive',18)} ${b.id?'Edit backup':'New backup'}</h3>
      <div class="row" style="gap:8px;flex-wrap:wrap"><input id="bk_name" placeholder="Name, e.g. shop-db" value="${esc(b.name)}" style="flex:1;min-width:160px">
        <select id="bk_server" style="width:auto">${srv.map(s=>o(s,s,b.server)).join('')}</select></div>
      <div class="row" style="gap:6px;margin-top:10px">${Object.entries(BKK).map(([k,[i,l]])=>`<button class="fccat ${b.kind===k?'on':''}" data-bkk="${k}">${ic(i,12)} ${l}</button>`).join('')}</div>
      <div class="bkwhat">${!det?'<div class="dim small"><span class="spin" style="width:10px;height:10px"></span> looking for databases and volumes…</div>':det.error?`<div class="err small">${esc(det.error)}</div>`:''}
      ${b.kind==='db'?`<div class="row" style="gap:8px;flex-wrap:wrap"><select id="bk_engine" style="width:auto">${Object.entries(BKE).map(([k,l])=>o(k,l,b.engine)).join('')}</select>
          <input id="bk_container" list="bkdl" placeholder="container" value="${esc(b.container)}" style="flex:1;min-width:140px"><datalist id="bkdl">${(det&&det.containers||[]).map(c=>`<option value="${esc(c)}">`).join('')}</datalist>
          <input id="bk_db" placeholder="database (empty = all)" value="${esc(b.db)}" style="width:170px"><input id="bk_user" placeholder="user (optional)" value="${esc(b.user)}" style="width:140px"></div>
        ${det&&det.dbs.length?`<div class="dim small" style="margin-top:4px">Found: ${det.dbs.map(x=>`<a class="bkpick" data-bkc="${esc(x.container)}" data-bke="${x.engine}">${esc(x.container)} (${esc(BKE[x.engine])})</a>`).join(' · ')}</div>`:''}
        <div class="dim small" style="margin-top:4px">The password comes from the container's own environment (POSTGRES / MYSQL_ROOT_PASSWORD / MONGO_INITDB_ROOT_*) — nothing is stored in Kubeock.</div>`
       :b.kind==='volume'?`<select id="bk_volume" style="width:auto;min-width:220px">${(det&&det.volumes||[]).concat(b.volume&&!(det&&det.volumes.includes(b.volume))?[b.volume]:[]).map(v=>o(v,v,b.volume)).join('')||'<option value="">no volumes</option>'}</select>`
       :`<input id="bk_path" class="mono" placeholder="/srv/app/uploads" value="${esc(b.path)}" style="width:100%">`}</div>
      <div class="row" style="gap:10px;flex-wrap:wrap;margin-top:10px;align-items:center"><label class="small">save in <input id="bk_dest" class="mono" value="${esc(b.dest)}" style="width:220px!important"></label>
        <label class="small">keep the newest <input id="bk_keep" type="number" min="1" max="365" value="${b.keep}" style="width:64px!important"></label></div>
      ${wfSchedForm(b.schedule)}
      <div id="bkerr" class="err"></div>
      <div class="row end" style="gap:8px;margin-top:8px"><button class="btn ghost" id="bkcancel">Back</button><button class="btn primary" id="bksave">${ic('check',14)} Save</button></div></div>`;
    $('#bkcancel').onclick=openBackups;
    $('#bk_server').onchange=()=>{sync();b.container='';b.volume='';detect()};
    $$('[data-bkk]').forEach(x=>x.onclick=()=>{sync();b.kind=x.dataset.bkk;if(b.kind==='volume'&&!b.volume&&det&&det.volumes[0])b.volume=det.volumes[0];draw()});
    $$('[data-bkc]').forEach(x=>x.onclick=()=>{sync();b.container=x.dataset.bkc;b.engine=x.dataset.bke;if(!b.name)b.name=x.dataset.bkc;draw()});
    $('#wfson').onchange=$('#wfsk').onchange=()=>{sync();draw()};
    $$('[data-wday]').forEach(x=>x.onclick=()=>{x.classList.toggle('on');if(!$$('[data-wday].on').length)x.classList.add('on')});
    $('#bksave').onclick=async()=>{sync();try{const j=await api('/api/backups',{op:'save',...b});toast(`Backup <b>${esc(j.job.name)}</b> saved${j.job.schedule.on?' · runs '+esc(wfSchedText(j.job.schedule)):''}`,'ok');openBackups()}catch(e){$('#bkerr').textContent=e.message}}};
  modal('<div></div>','xwide');draw();detect()}
