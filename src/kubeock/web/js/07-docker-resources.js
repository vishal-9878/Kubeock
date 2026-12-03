// ---------- shared helpers ----------
const ERR_RE=/\b(error|err!|fatal|panic|exception|failed|unhandled|refused|denied|ECONN\w*|ETIMEDOUT|EADDRINUSE|TypeError|ReferenceError|SyntaxError)\b/i;
function colorHL(t,g,allErr){const re=g?new RegExp(esc(g).replace(/[.*+?^${}()|[\]\\]/g,'\\$&'),'gi'):null;
  return t.split('\n').map(l=>{let e=esc(l);if(re)e=e.replace(re,m=>`<mark>${m}</mark>`);
    if(allErr||ERR_RE.test(l))return`<span class="e">${e}</span>`;if(/\b(warn|warning|deprecated)\b/i.test(l))return`<span class="w">${e}</span>`;
    return e.replace(/^(\d{4}-\d\d-\d\d[T ][\d:.,]+Z?)/,'<span class="ts">$1</span>')}).join('\n')}
const fmtD=b=>{if(!b)return'–';const u=['B','kB','MB','GB','TB'];let i=0;while(b>=1000&&i<4){b/=1000;i++}return (i?b.toFixed(b<10?1:0):b)+' '+u[i]};
function typeConfirm(title,html,word,okLabel){return new Promise(res=>{
  modal(`<h3>${ic('alert',20)} ${title}</h3>${html}<div class="form"><label>Type <code>${esc(word)}</code> to confirm</label><input id="tcn" autocomplete="off" spellcheck="false"></div>
   <div class="row end" style="margin-top:6px"><button class="btn ghost" id="mno">Cancel</button><button class="btn danger" id="myes" disabled>${ic('trash',14)} ${esc(okLabel)}</button></div>`);
  $('#tcn').oninput=()=>{$('#myes').disabled=$('#tcn').value!==word};$('#tcn').focus();
  $('#tcn').onkeydown=e=>{if(e.key==='Enter'&&!$('#myes').disabled)$('#myes').click()};
  $('#mno').onclick=()=>{closeModal();res(false)};$('#myes').onclick=()=>{closeModal();res(true)}})}
function errModal(title,body){modal(`<h3>${ic('alert',20)} ${title}</h3><pre class="term" style="max-height:55vh;overflow:auto;white-space:pre-wrap">${body}</pre><div class="row end"><button class="btn" id="mno">Close</button></div>`);$('#mno').onclick=closeModal}

// ---------- bulk select (containers) ----------
function renderBulk(){const b=$('#bulkbar');if(!b)return;
  const res=S.view==='list'&&S.mode==='docker'&&S.dtab!=='containers'&&S.rpicked.size>0;
  const on=S.view==='list'&&S.mode==='docker'&&S.dtab==='containers'&&S.picked.size>0;
  if(!on&&!res){b.classList.add('hidden');return}
  if(b.dataset.busy)return;
  b.classList.remove('hidden');
  if(res){const n=S.rpicked.size,w={images:'image',volumes:'volume',networks:'network'}[S.dtab];
    b.innerHTML=`<b>${n} ${w}${n>1?'s':''} selected</b><button class="btn sm danger" data-ba="rdel">${ic('trash',13)} Delete</button><button class="btn ghost sm" data-ba="rclear">${ic('x',13)} Clear</button>`;return}
  b.innerHTML=`<b>${S.picked.size} selected</b><button class="btn sm" data-ba="restart">${ic('restart',13)} Restart</button><button class="btn sm" data-ba="stop">${ic('stop',12)} Stop</button>
    <button class="btn sm" data-ba="start">${ic('play',12)} Start</button><button class="btn sm danger" data-ba="remove">${ic('trash',13)} Remove</button>
    <button class="btn ghost sm" data-ba="clear" title="Clear selection">${ic('x',13)} Clear</button>`}
$('#bulkbar').onclick=e=>{const x=e.target.closest('[data-ba]');if(!x||$('#bulkbar').dataset.busy)return;
  if(x.dataset.ba==='clear'){S.picked.clear();renderRows(true);return}
  if(x.dataset.ba==='rclear'){S.rpicked.clear();renderRows(true);return}
  if(x.dataset.ba==='rdel')return resBulk();bulkDo(x.dataset.ba)};
async function resBulk(){const t=S.dtab,sv=S.fserver,r=S.res[sv+'|'+t];if(!r||!r.items)return;
  const items=r.items.filter(i=>S.rpicked.has(rkey(t,i))&&rcan(t,i)),ids=[...new Set(items.map(i=>rkey(t,i)))];if(!ids.length){S.rpicked.clear();renderRows(true);return}
  const w={images:'image',volumes:'volume',networks:'network'}[t]+(ids.length>1?'s':'');
  const warn=t==='volumes'?'<b>All data inside these volumes is lost forever.</b>':t==='images'?'Images used by stopped containers will be refused by docker until those containers are removed.':'';
  const list=`<div class="uchips" style="max-height:170px;overflow:auto;margin:10px 0">${ids.map(k=>`<span class="uchip" title="${esc(k)}">${esc(k.startsWith('sha256:')?k.slice(7,19):k)}</span>`).join('')}</div>`;
  if(!await typeConfirm(`Delete ${ids.length} ${w}`,`<p>Delete these ${w} on <b>${esc(sv)}</b>? This cannot be undone. ${warn}</p>${list}`,'delete',`Delete ${ids.length}`))return;
  const bb=$('#bulkbar');bb.dataset.busy=1;bb.innerHTML=`<span class="spin"></span> <b>Deleting ${ids.length} ${w}…</b>`;
  try{const j=await api('/api/dres_bulk',{server:sv,kind:t,ids,confirm:'delete'});const bad=j.results.filter(x=>x.rc!==0),good=j.results.length-bad.length;
    j.results.filter(x=>x.rc===0).forEach(x=>S.rpicked.delete(x.id));
    if(!bad.length)toast(`Deleted ${good} ${w}`,'ok');
    else errModal(`${good} deleted, ${bad.length} refused`,bad.map(x=>`<span class="e">✗ ${esc(x.id)}</span>\n${esc(x.output.trim())}`).join('\n\n'))}
  catch(e){toast(esc(e.message),'bad')}
  delete bb.dataset.busy;await loadRes(t);renderBulk()}
async function bulkDo(a){
  const items=[...S.picked].map(k=>S.containers.find(c=>c.server+'/'+c.name===k)).filter(Boolean);
  if(!items.length){S.picked.clear();renderRows(true);return}
  const n=items.length,pl=n>1?'s':'',run=items.filter(c=>c.running).length;
  const list=`<div class="uchips" style="max-height:150px;overflow:auto;margin:10px 0">${items.map(c=>`<span class="uchip ${c.running?'run':''}">${S.fserver?'':esc(c.server)+' › '}${esc(c.name)}</span>`).join('')}</div>`;
  let extra={};
  if(a==='remove'){
    const ok=await new Promise(res=>{
      modal(`<h3>${ic('alert',20)} Remove ${n} container${pl}</h3><p>These containers will be deleted. This cannot be undone. Images and named volumes stay.</p>${list}
       <div class="form">${run?`<label style="display:flex!important;gap:8px;align-items:center"><input type="checkbox" id="rmf" style="width:auto!important"> ${run} of them ${run>1?'are':'is'} <b>running</b>: force (stop + remove)</label>`:''}
       <label style="display:flex!important;gap:8px;align-items:center"><input type="checkbox" id="rmv" style="width:auto!important"> Also delete their anonymous volumes (<code>-v</code>)</label>
       <label>Type <code>delete</code> to confirm</label><input id="rmn" autocomplete="off" spellcheck="false"></div>
       <div class="row end" style="margin-top:6px"><button class="btn ghost" id="mno">Cancel</button><button class="btn danger" id="myes" disabled>${ic('trash',14)} Remove ${n}</button></div>`);
      const chk=()=>{$('#myes').disabled=!($('#rmn').value.trim()==='delete'&&(!run||$('#rmf').checked))};
      $('#rmn').oninput=chk;if($('#rmf'))$('#rmf').onchange=chk;$('#rmn').focus();
      $('#mno').onclick=()=>{closeModal();res(false)};
      $('#myes').onclick=()=>{extra={confirm:'delete',force:!!($('#rmf')&&$('#rmf').checked),volumes:$('#rmv').checked};closeModal();res(true)}});
    if(!ok)return;
  }else if(!await confirmBox(`<b>${a}</b> these ${n} container${pl}?${list}`,a[0].toUpperCase()+a.slice(1)+' '+n,a==='stop'))return;
  const bb=$('#bulkbar');bb.dataset.busy=1;bb.innerHTML=`<span class="spin"></span> <b>${a}: ${n} container${pl}…</b>`;
  try{const j=await api('/api/bulk',{action:a,items:items.map(c=>({server:c.server,name:c.name})),...extra});
    const bad=j.results.filter(r=>r.rc!==0),good=j.results.length-bad.length;
    if(a==='remove')j.results.filter(r=>r.rc===0).forEach(r=>S.picked.delete(r.server+'/'+r.name));
    if(!bad.length)toast(`${a}: ${good} container${good>1?'s':''} done`,'ok');
    else errModal(`${a}: ${good} done, ${bad.length} failed`,bad.map(r=>`<span class="e">✗ ${esc(r.server)} › ${esc(r.name)}</span>\n${esc(r.output.trim())}`).join('\n\n'));
  }catch(e){toast(esc(e.message),'bad')}
  delete bb.dataset.busy;await scan(S.fserver||undefined);renderBulk()}

// ---------- images / volumes / networks tabs ----------
$('#dtabs').onclick=async e=>{const a=e.target.closest('[data-dt]');if(!a||a.dataset.dt===S.dtab)return;if(S.sel&&!await closeDetail())return;setDtab(a.dataset.dt)};
function setDtab(t){S.dtab=t;S.rpicked.clear();$$('#dtabs a').forEach(x=>x.classList.toggle('on',x.dataset.dt===t));
  const c=t==='containers';$('#fseg').classList.toggle('hidden',!c);$('#llive').classList.toggle('hidden',!c);$('#lcomp').classList.toggle('hidden',!c||S.mode==='pm2');
  $('#q').value='';$('#q').placeholder=c?(S.mode==='pm2'?'Filter PM2 processes, users, scripts…':'Filter containers, images, projects…'):`Filter ${t}…`;
  if(!c&&S.fserver&&!S.res[S.fserver+'|'+t])loadRes(t);renderRows()}
function syncDtabs(){const show=S.mode==='docker'&&!!S.fserver;$('#dtabs').classList.toggle('hidden',!show);
  if(!show&&S.dtab!=='containers')setDtab('containers');
  ['images','volumes','networks'].forEach(t=>{const r=S.res[S.fserver+'|'+t];$('#dt-'+t).textContent=r&&r.items?r.items.length:'·'})}
async function loadRes(t,o={}){const sv=S.fserver,k=sv+'|'+t,prev=S.res[k]||{};
  if(prev.sizes&&o.sizes==null)o.sizes=1;
  S.res[k]={...prev,loading:true,error:null};if(S.dtab===t)renderRows(true);
  try{const j=await api('/api/dres',{server:sv,kind:t,...o});S.res[k]={items:j.items,sizes:!!o.sizes};
    if(S.fserver===sv&&S.dtab===t){const ok=new Set(j.items.filter(i=>rcan(t,i)).map(i=>rkey(t,i)));[...S.rpicked].forEach(x=>ok.has(x)||S.rpicked.delete(x))}}catch(e){S.res[k]={...prev,loading:false,error:e.message}}
  if(S.fserver===sv){$('#dt-'+t).textContent=S.res[k].items?S.res[k].items.length:'·';if(S.dtab===t)renderRows(true)}}
function chips(arr,run){return arr.length?`<div class="uchips">${arr.slice(0,4).map(x=>`<span class="uchip" title="${esc(x)}">${esc(x)}</span>`).join('')}${arr.length>4?`<span class="dim small">+${arr.length-4}</span>`:''}</div>`:'<span class="dim small">—</span>'}
function rkey(t,i){return t==='images'?((i.repo!=='<none>'&&i.tag!=='<none>')?i.repo+':'+i.tag:i.id):i.name}
function rcan(t,i){return t==='images'?!i.running:t==='volumes'?!i.used.length:!i.builtin&&!i.used.length}
function rck(t,i){const k=rkey(t,i),ok=rcan(t,i);return `<div><input type="checkbox" class="ck" data-rpick="${esc(k)}" ${S.rpicked.has(k)?'checked':''} ${ok?'':'disabled title="in use — can\'t delete"'}></div>`}
function renderRes(){const t=S.dtab,r=S.res[S.fserver+'|'+t];
  if(!r||(r.loading&&!r.items)){$('#rows').innerHTML=`<div class="grp">${'<div class="sk" style="height:44px;margin:8px;border-radius:10px"></div>'.repeat(5)}</div>`;return}
  if(r.error&&!r.items){$('#rows').innerHTML=`<div class="empty"><div class="bigic">${ic('alert',22)}</div><b>Could not load ${t}</b><div>${esc(r.error)}</div></div>`;return}
  const q=$('#q').value.toLowerCase().trim().split(/\s+/).filter(Boolean),all=r.items;
  const its=all.map((x,i)=>[x,i]).filter(([x])=>q.every(w=>JSON.stringify(x).toLowerCase().includes(w)));
  const spin=r.loading?'<span class="spin"></span>':'';
  let sum='',head='',rows='';
  if(t==='images'){const free=all.filter(i=>!i.used.length),tb=all.reduce((a,i)=>a+i.bytes,0),fb=free.reduce((a,i)=>a+i.bytes,0);
    sum=`<span><b>${all.length}</b> images · ${fmtD(tb)}</span><span><span class="tag free">${free.length} unused</span> ${fmtD(fb)}</span>${spin}<span class="grow"></span><span class="dim small">Delete all unused at once from <a data-disk="1" style="cursor:pointer;color:var(--at)">Disk cleanup</a></span>`;
    head=['Image','Size','Created','Used by containers',''];
    rows=its.map(([i,ix])=>{const nm=i.repo==='<none>'?'<untagged>':i.repo+':'+i.tag;
      return `<div class="rrow ${S.rpicked.has(rkey(t,i))?'picked':''}">${rck(t,i)}<div class="nm"><b title="${esc(nm)}">${esc(nm)}</b><span>${esc(i.id.replace('sha256:','').slice(0,12))}</span></div><span class="mono small">${esc(i.size)}</span><span class="dim small">${esc(i.created)}</span>
       <div>${i.used.length?chips(i.used):'<span class="tag free">unused</span>'}</div>
       <div style="text-align:right"><button class="btn sm danger" data-rm="${esc(i.id)}" data-kind="images" ${r.loading?'disabled':''} ${i.running?'disabled title="a running container uses this image"':''}>${ic('trash',13)} Delete</button></div></div>`}).join('')}
  else if(t==='volumes'){const free=all.filter(i=>!i.used.length);
    sum=`<span><b>${all.length}</b> volumes</span><span><span class="tag free">${free.length} not attached</span></span>${r.sizes?`<span>${fmtD(all.reduce((a,i)=>a+i.bytes,0))} total</span>`:`<button class="btn sm" data-sizes="1" ${r.loading?'disabled':''}>${ic('disk',13)} Show sizes</button>`}${spin}`;
    head=['Volume','Size','Status','Attached to',''];
    rows=its.map(([i,ix])=>`<div class="rrow ${S.rpicked.has(rkey(t,i))?'picked':''}">${rck(t,i)}<div class="nm"><b title="${esc(i.name)}">${esc(i.name.length>40?i.name.slice(0,12)+'…'+i.name.slice(-8):i.name)}</b><span>${esc(i.driver)}</span></div>
       <span class="mono small">${r.sizes?esc(i.size||'–'):'<span class="dim">–</span>'}</span><span>${i.used.length?(i.running?'<span class="tag use">in use</span>':'<span class="tag mut">stopped ctr</span>'):'<span class="tag free">not attached</span>'}</span>
       <div>${chips(i.used)}</div><div style="text-align:right"><button class="btn sm danger" data-rm="${esc(i.name)}" data-kind="volumes" ${r.loading?'disabled':''} ${i.used.length?'disabled title="attached to a container — remove the container first"':''}>${ic('trash',13)} Delete</button></div></div>`).join('')}
  else{sum=`<span><b>${all.length}</b> networks</span><span class="dim small">bridge, host and none are built in and can't be deleted</span>${spin}`;
    head=['Network','Subnet','Status','Containers',''];
    rows=its.map(([i,ix])=>`<div class="rrow ${S.rpicked.has(rkey(t,i))?'picked':''}">${rck(t,i)}<div class="nm"><b>${esc(i.name)}</b><span>${esc(i.driver)} · ${esc(i.scope)}</span></div><span class="mono small">${esc(i.subnet||'–')}</span>
       <span>${i.builtin?'<span class="tag mut">built-in</span>':i.used.length?'<span class="tag use">in use</span>':'<span class="tag free">unused</span>'}</span><div>${chips(i.used)}</div>
       <div style="text-align:right">${i.builtin?'':`<button class="btn sm danger" data-rm="${esc(i.name)}" data-kind="networks" ${r.loading?'disabled':''} ${i.used.length?'disabled title="containers are connected"':''}>${ic('trash',13)} Delete</button>`}</div></div>`).join('')}
  $('#rows').innerHTML=`<div class="grp"><div class="rsum">${sum}</div>${r.error?`<div class="note warn" style="margin:10px 16px">${esc(r.error)}</div>`:''}<div class="rrow h"><div>${(()=>{const ks=its.filter(([i])=>rcan(t,i)).map(([i])=>rkey(t,i));return ks.length?`<input type="checkbox" class="ck" data-rall="1" title="Select all that can be deleted" ${ks.every(k=>S.rpicked.has(k))?'checked':''}>`:''})()}</div>${head.map(h=>`<span>${h}</span>`).join('')}</div>${rows||`<div class="dim" style="padding:24px;text-align:center">Nothing ${q.length?'matches':'here'}</div>`}</div>`}
$('#rows').addEventListener('click',e=>{if(S.mode!=='docker'||S.dtab==='containers')return;
  if(e.target.closest('[data-disk]'))return openDisk(S.fserver);
  if(e.target.closest('[data-sizes]'))return loadRes(S.dtab,{sizes:1});
  const rp=e.target.closest('[data-rpick]');if(rp){e.stopPropagation();if(rp.disabled)return;const k=rp.dataset.rpick;S.rpicked.has(k)?S.rpicked.delete(k):S.rpicked.add(k);renderRows(true);return}
  if(e.target.closest('[data-rall]')){const r=S.res[S.fserver+'|'+S.dtab];if(!r||!r.items)return;const q=$('#q').value.toLowerCase().trim().split(/\s+/).filter(Boolean);
    const ks=r.items.filter(i=>rcan(S.dtab,i)&&q.every(w=>JSON.stringify(i).toLowerCase().includes(w))).map(i=>rkey(S.dtab,i)),all=ks.every(k=>S.rpicked.has(k));
    ks.forEach(k=>all?S.rpicked.delete(k):S.rpicked.add(k));renderRows(true);return}
  const b=e.target.closest('[data-rm]');if(!b||b.disabled)return;const k=b.dataset.kind,r=S.res[S.fserver+'|'+k];if(!r||r.loading||k!==S.dtab)return;
  const it=r.items.find(i=>(k==='images'?i.id:i.name)===b.dataset.rm);if(it)resRm(k,it)});
async function resRm(t,i){const sv=S.fserver;let id,confirm;
  if(t==='images'){id=(i.repo!=='<none>'&&i.tag!=='<none>')?i.repo+':'+i.tag:i.id;
    if(!await confirmBox(`Delete image <code>${esc(i.repo==='<none>'?i.id.slice(7,19):id)}</code> (${esc(i.size)}) from <b>${esc(sv)}</b>?${i.used.length?`<br><br><span class="dim">Stopped container(s) ${i.used.map(esc).join(', ')} still use it, so docker will refuse until they are removed.</span>`:''}`,'Delete image',true))return}
  else if(t==='volumes'){id=confirm=i.name;
    if(!await typeConfirm('Delete volume',`<p>Delete volume <code>${esc(i.name)}</code> on <b>${esc(sv)}</b>? <b>All data inside it is lost forever.</b></p>`,i.name,'Delete volume'))return}
  else{id=i.name;if(!await confirmBox(`Delete network <code>${esc(i.name)}</code> on <b>${esc(sv)}</b>?`,'Delete network',true))return}
  try{const j=await api('/api/dres_rm',{server:sv,kind:t,id,confirm});
    if(j.rc)errModal('Docker refused',esc(j.output||('exit '+j.rc)));else toast(`Deleted ${esc(id.length>40?id.slice(0,40)+'…':id)}`,'ok')}
  catch(e){toast(esc(e.message),'bad')}
  loadRes(t)}

