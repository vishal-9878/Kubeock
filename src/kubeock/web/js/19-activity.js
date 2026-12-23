// ---------- activity history: every change made from Kubeock (kept on this computer) ----------
const AHIST={q:'',st:'',items:[]};
const actIcon=e=>({terminal:'term',multirun:'play',workflow:'layers',deploy:'upload',vault:'lock',fwrite:'edit',save:'edit',db_query:'disk',db_restore:'disk',db_import:'disk'}[e.route]||(e.route||'').startsWith('k8s')&&'k8s'||(e.route||'').startsWith('pm2')&&'bolt'||'box');
function actLine(e){const bits=[];
  const add=(k,l)=>{const v=e[k];if(v==null||v===''||(Array.isArray(v)&&!v.length))return;bits.push(`<span class="dim">${l}</span> ${esc(Array.isArray(v)?v.join(', '):String(v))}`)};
  add('action','action');if(e.cmd&&!['multirun','workflow'].includes(e.route))add('cmd','command');add('op','op');add('kind','kind');add('name','name');add('items','items');add('container','in');add('ns','namespace');add('project','project');add('path','path');add('file','file');add('workflow','workflow');add('step','step');add('changed','changed');add('host','host');
  return bits.join(' · ')}
async function openActivity(){
  modal(`<div class="form actm"><h3><span class="bigic" style="width:36px;height:36px;border-radius:11px">${ic('activity',18)}</span> Activity <span class="dim small" style="font-weight:400">every change made from Kubeock on this computer</span></h3>
   <div class="row" style="gap:8px;align-items:center"><div class="search grow"><span>${ic('search',14)}</span><input id="actq" placeholder="Filter: server, container, command, pod…" value="${esc(AHIST.q)}" autocomplete="off"></div>
     <select id="actst" style="width:auto"><option value="">All</option><option value="ok" ${AHIST.st==='ok'?'selected':''}>Succeeded</option><option value="failed" ${AHIST.st==='failed'?'selected':''}>Failed</option></select>
     <button class="btn ghost sm" id="actre">${ic('restart',13)}</button><button class="btn ghost sm" id="actcsv" title="Save as CSV">${ic('download',13)} CSV</button><button class="btn ghost sm" id="actclr">${ic('trash',13)} Clear</button></div>
   <div id="actl" class="actl"><div class="uisk"><i></i><i></i><i></i><i></i><span class="dim small"><span class="spin"></span> loading…</span></div></div>
   <div class="row end" style="margin-top:10px"><span class="dim small grow" id="actf"></span><button class="btn ghost" id="mno">Close</button></div></div>`,'xwide');
  $('#mno').onclick=closeModal;
  let tm;$('#actq').oninput=e=>{AHIST.q=e.target.value;clearTimeout(tm);tm=setTimeout(actLoad,250)};$('#actst').onchange=e=>{AHIST.st=e.target.value;actLoad()};$('#actre').onclick=actLoad;
  $('#actclr').onclick=async()=>{closeModal();if(!await confirmBox('Delete the whole activity history on this computer? This cannot be undone.','Clear history',true))return openActivity();
    try{await api('/api/activity',{op:'clear'});toast('Activity history cleared','ok')}catch(e){toast(esc(e.message),'bad')}openActivity()};
  $('#actcsv').onclick=()=>{const cols=['time','what','status','server','details','error'],cs=v=>'"'+String(v??'').replace(/"/g,'""')+'"';
    const rows=AHIST.items.map(e=>[new Date(e.t*1000).toISOString(),e.what,e.status,Array.isArray(e.servers)?e.servers.join(' '):(e.server||e.cid||''),actLine(e).replace(/<[^>]+>/g,''),e.error||'']);
    const a=document.createElement('a');a.href=URL.createObjectURL(new Blob([[cols,...rows].map(r=>r.map(cs).join(',')).join('\n')],{type:'text/csv'}));a.download='kubeock-activity.csv';a.click();setTimeout(()=>URL.revokeObjectURL(a.href),5000)};
  actLoad()}
async function actLoad(){const el=$('#actl');if(!el)return;let j;
  try{j=await api('/api/activity',{q:AHIST.q,status:AHIST.st,limit:500})}catch(e){el.innerHTML=`<div class="err">${esc(e.message)}</div>`;return}
  if(!$('#actl'))return;AHIST.items=j.items;$('#actf').textContent=j.items.length?`${j.items.length} shown · stored in ${j.file}`:'';
  let day='';
  el.innerHTML=j.items.map(e=>{const d=new Date(e.t*1000),dl=d.toLocaleDateString(undefined,{weekday:'short',day:'numeric',month:'short',year:'numeric'}),hd=dl!==day?(day=dl,`<div class="actday">${esc(dl)}</div>`):'';
    const srv=Array.isArray(e.servers)?e.servers.join(', '):(e.server||'')||(e.cid?kNice(String(e.cid).replace(/^(ctx|ssh):/,'')):'');
    return hd+`<div class="actr ${e.status}"><span class="acti">${ic(actIcon(e),14)}</span><div class="actb"><div><b>${esc(e.what)}</b>${srv?` <span class="actsrv">${esc(srv)}</span>`:''}${e.status==='failed'?' <span class="gst bad">failed</span>':''}</div>
      ${(e.cmd&&['multirun','workflow'].includes(e.route))||e.sql?`<code class="actc">${esc(e.cmd||e.sql)}</code>`:''}<div class="small">${actLine(e)}</div>${e.error?`<div class="small kc-bad">${esc(e.error)}</div>`:''}</div>
      <span class="dim small" title="${esc(d.toLocaleString())}">${d.toLocaleTimeString([], {hour:'2-digit',minute:'2-digit'})}</span></div>`}).join('')
    ||`<div class="empty" style="padding:40px">${AHIST.q||AHIST.st?'Nothing matches':'Nothing yet — restarts, deploys, commands, deletes and terminals you open show up here.'}</div>`}
