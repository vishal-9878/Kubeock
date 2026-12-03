// ---------- logs explorer: search Docker / PM2 / journal / Kubernetes logs on many servers at once ----------
const LX={q:'',regex:false,case:false,since:60,level:'all',src:new Set(['docker','pm2']),srv:null,name:'',cid:'',ns:'',res:null,open:new Set(),live:null,all:[],cl:[],busy:false};
const LXS={docker:['box','Docker'],pm2:['bolt','PM2'],journal:['file','System journal'],k8s:['k8s','Kubernetes']};
const LXT=[[15,'15 min'],[60,'1 hour'],[360,'6 hours'],[1440,'24 hours'],[10080,'7 days']];
const lxStack=l=>/^\s+at\s|^\s*File "|^Traceback|^\s+\.\.\.\s*\d+ more|^Caused by:|^\s+raise\s|^\w+(\.\w+)*(Error|Exception):/.test(l);
async function openLogs(pre){if(pre)Object.assign(LX,pre);
  modal(`<div class="form lxm"><h3><span class="bigic" style="width:36px;height:36px;border-radius:11px">${ic('logs',18)}</span> Logs <span class="dim small" style="font-weight:400">search every server at once</span></h3>
    <div class="row lxbar"><div class="lxq"><span class="lxqi">${ic('search',14)}</span><input id="lxq" placeholder="Search logs… e.g. timeout · 502 · OutOfMemory" value="${esc(LX.q)}" spellcheck="false" autocomplete="off">
        <button class="lxopt ${LX.regex?'on':''}" id="lxre" title="Regular expression">.*</button><button class="lxopt ${LX.case?'on':''}" id="lxcs" title="Match case">Aa</button></div>
      <select id="lxt" style="width:auto">${LXT.map(([v,l])=>`<option value="${v}" ${LX.since===v?'selected':''}>Last ${l}</option>`).join('')}</select>
      <select id="lxl" style="width:auto"><option value="all">All levels</option><option value="warn" ${LX.level==='warn'?'selected':''}>Warnings + errors</option><option value="error" ${LX.level==='error'?'selected':''}>Errors only</option></select>
      <button class="btn primary" id="lxgo">${ic('search',14)} Search</button></div>
    <div class="row lxbar2">${Object.entries(LXS).map(([k,[i,l]])=>`<button class="fccat ${LX.src.has(k)?'on':''}" data-lxs="${k}">${ic(i,12)} ${l}</button>`).join('')}
      <span class="lxsep"></span><button class="btn sm ghost" id="lxsrvb">${ic('server',12)} <span id="lxsrvn">all servers</span> ${ic('chev',11)}</button>
      <span id="lxk8" class="${LX.src.has('k8s')?'':'hidden'} row" style="gap:6px"><select id="lxcid" style="width:auto;max-width:200px"></select><input id="lxns" placeholder="namespace (all)" value="${esc(LX.ns)}" style="width:130px"></span>
      <input id="lxname" placeholder="container / process / pod name" value="${esc(LX.name)}" style="width:200px"></div>
    <div id="lxsrvp" class="lxsrvp hidden"></div>
    <div class="row lxhead"><span id="lxsum" class="small grow dim"></span><label class="toggle" title="Search again every 10 s"><input type="checkbox" id="lxlive" ${LX.live?'checked':''}><span></span><div>live</div></label>
      <button class="btn sm ghost" id="lxexp" disabled>${ic('download',12)} Export</button></div>
    <div id="lxb" class="lxb"></div>
    <div class="row end" style="margin-top:10px"><button class="btn ghost" id="mno">Close</button></div></div>`,'xwide');
  $('#mno').onclick=()=>{lxStop();closeModal()};
  const go=()=>lxRun();$('#lxgo').onclick=go;$('#lxq').onkeydown=e=>{if(e.key==='Enter')go()};$('#lxname').onkeydown=$('#lxns').onkeydown=e=>{if(e.key==='Enter')go()};
  $('#lxre').onclick=()=>{LX.regex=!LX.regex;$('#lxre').classList.toggle('on',LX.regex)};$('#lxcs').onclick=()=>{LX.case=!LX.case;$('#lxcs').classList.toggle('on',LX.case)};
  $$('[data-lxs]').forEach(b=>b.onclick=()=>{const k=b.dataset.lxs;LX.src.has(k)?LX.src.delete(k):LX.src.add(k);b.classList.toggle('on',LX.src.has(k));$('#lxk8').classList.toggle('hidden',!LX.src.has('k8s'))});
  $('#lxsrvb').onclick=()=>$('#lxsrvp').classList.toggle('hidden');
  $('#lxlive').onchange=e=>{if(e.target.checked){LX.live=setInterval(()=>{if(!$('#lxb'))return lxStop();if(!LX.busy)lxRun(true)},10000);lxRun(true)}else lxStop()};
  $('#lxexp').onclick=lxExport;
  $('#lxq').focus();
  await lxRefs();
  if(LX.res)lxDraw();else $('#lxb').innerHTML=`<div class="empty ecard"><div class="bigic">${ic('logs',22)}</div><b>Search logs on all your servers</b><div class="emsg">Type a word (or leave it empty to see the latest lines), pick the sources and press <b>Search</b>. Filtering runs on each server, so only matching lines come back.</div></div>`}
function lxStop(){clearInterval(LX.live);LX.live=null;const c=$('#lxlive');if(c)c.checked=false}
async function lxRefs(){try{const [i,k]=await Promise.all([api('/api/index',{}),api('/api/k8s_clusters').catch(()=>({clusters:[]}))]);
    LX.all=[...new Set((i.servers||[]).map(s=>s.name))].sort(byName);LX.cl=(k.clusters||[]).filter(c=>!c.hidden)}catch(_){}
  if(!LX.srv)LX.srv=new Set(LX.all);
  const p=$('#lxsrvp');if(!p)return;
  p.innerHTML=`<div class="row" style="gap:6px;margin-bottom:6px"><button class="btn sm ghost" data-lxa="1">All</button><button class="btn sm ghost" data-lxa="0">None</button></div>
    <div class="wfsrv">${LX.all.map(x=>`<label><input type="checkbox" data-lxsv="${esc(x)}" ${LX.srv.has(x)?'checked':''}>${esc(x)}</label>`).join('')||'<span class="dim small">No servers</span>'}</div>`;
  const cnt=()=>{const n=LX.all.filter(x=>LX.srv.has(x)).length;$('#lxsrvn').textContent=n===LX.all.length?'all servers':`${n} server${n===1?'':'s'}`};cnt();
  p.onchange=e=>{const s=e.target.dataset.lxsv;if(s!=null){e.target.checked?LX.srv.add(s):LX.srv.delete(s);cnt()}};
  p.onclick=e=>{const a=e.target.closest('[data-lxa]');if(!a)return;LX.srv=new Set(a.dataset.lxa==='1'?LX.all:[]);p.querySelectorAll('[data-lxsv]').forEach(c=>c.checked=a.dataset.lxa==='1');cnt()};
  const cs=$('#lxcid');cs.innerHTML=LX.cl.length?LX.cl.map(c=>`<option value="${esc(c.id)}" ${c.id===LX.cid?'selected':''}>${esc(kShort(c.name))}</option>`).join(''):'<option value="">no clusters</option>'}
async function lxRun(quiet){if(!$('#lxb'))return;
  Object.assign(LX,{q:$('#lxq').value,since:+$('#lxt').value,level:$('#lxl').value,name:$('#lxname').value.trim(),cid:$('#lxcid').value,ns:$('#lxns').value.trim()});
  if(!LX.src.size){$('#lxsum').innerHTML='<span class="err">Pick at least one source</span>';return}
  LX.busy=true;if(!quiet){$('#lxb').innerHTML=`<div class="dim" style="padding:30px;text-align:center"><span class="spin"></span> Searching ${[...LX.src].map(s=>LXS[s][1]).join(', ')} logs…</div>`;$('#lxgo').disabled=true}
  else $('#lxsum').innerHTML=`<span class="spin" style="width:10px;height:10px"></span> refreshing…`;
  try{LX.res=await api('/api/logsearch',{q:LX.q,regex:LX.regex,case:LX.case,since:LX.since,level:LX.level==='all'?'':LX.level,sources:[...LX.src],
      servers:LX.all.filter(x=>LX.srv.has(x)),name:LX.name,cid:LX.src.has('k8s')?LX.cid:'',ns:LX.ns});LX.open=new Set();lxDraw()}
  catch(e){if($('#lxb'))$('#lxb').innerHTML=`<div class="err">${esc(e.message)}</div>`}
  finally{LX.busy=false;if($('#lxgo'))$('#lxgo').disabled=false}}
function lxHi(s){const h=esc(s);if(!LX.q)return h;
  try{const src=LX.regex?LX.q:esc(LX.q).replace(/[.*+?^${}()|[\]\\]/g,'\\$&');return h.replace(new RegExp(src,LX.case?'g':'gi'),m=>m?`<mark>${m}</mark>`:m)}catch(_){return h}}
function lxTime(t){if(!t)return '<span class="dim">—</span>';const d=new Date(t*1000),now=new Date();
  const hm=d.toLocaleTimeString([],{hour:'2-digit',minute:'2-digit',second:'2-digit'});return d.toDateString()===now.toDateString()?hm:d.toLocaleDateString([],{month:'short',day:'numeric'})+' '+hm}
function lxDraw(){const b=$('#lxb'),r=LX.res;if(!b||!r)return;const H=r.hits;
  const by=k=>H.filter(h=>h.lv===k).length,ns=new Set(H.map(h=>h.server)).size;
  $('#lxsum').innerHTML=`<b>${r.total}</b> line${r.total===1?'':'s'}${r.truncated?` (showing the newest ${H.length})`:''} · ${by('error')?`<span class="lxe">${by('error')} errors</span> · `:''}${by('warn')?`<span class="lxw">${by('warn')} warnings</span> · `:''}${ns} source${ns===1?'':'s'} · ${(r.ms/1000).toFixed(1)} s${LX.live?' · <span class="lxlive">● live</span>':''}`;
  $('#lxexp').disabled=!H.length;
  const notes=r.notes.length?`<div class="note warn small" style="margin-bottom:8px">${r.notes.map(esc).join('<br>')}</div>`:'';
  if(!H.length){b.innerHTML=notes+`<div class="empty ecard"><div class="bigic">${ic('check',22)}</div><b>No matching lines</b><div class="emsg">in the last ${esc((LXT.find(x=>x[0]===r.since)||[0,r.since+' min'])[1])}. Try a longer time range, fewer filters, or other sources.</div></div>`;return}
  b.innerHTML=notes+`<div class="lxlist">${H.map((h,i)=>`<div class="lxr ${h.lv} ${lxStack(h.line)?'st':''} ${LX.open.has(i)?'open':''}" data-lxi="${i}">
      <span class="lxt mono">${lxTime(h.t)}</span><span class="lxsrc" title="${esc(LXS[h.src][1])}">${ic(LXS[h.src][0],11)}</span>
      <span class="lxn" title="${esc(h.server)} · ${esc(h.name)}"><b>${esc(h.server)}</b> <span class="dim">${esc(h.name)}</span></span>
      <span class="lxmsg mono">${lxHi(h.line)}</span>
      ${h.src==='docker'||h.src==='pm2'?`<button class="icon-btn sm lxgo" data-lxo="${i}" title="Open ${esc(h.name)}">${ic('arrowr',12)}</button>`:''}</div>`).join('')}</div>`;
  b.onclick=e=>{const o=e.target.closest('[data-lxo]');if(o){const h=H[+o.dataset.lxo];lxStop();closeModal();
      if(h.src==='docker'){setPage('docker');wtOpen(h.server,'docker',true,{c:h.name})}else{setPage('pm2');wtOpen(h.server,'pm2',true,{pu:h.user,pn:h.name})}return}
    const r2=e.target.closest('[data-lxi]');if(!r2||getSelection().toString())return;const i=+r2.dataset.lxi;LX.open.has(i)?LX.open.delete(i):LX.open.add(i);r2.classList.toggle('open')}}
function lxExport(){const H=(LX.res||{}).hits||[];if(!H.length)return;
  const txt=H.slice().reverse().map(h=>`${h.t?new Date(h.t*1000).toISOString():'-'}\t${h.server}\t${h.src}\t${h.name}\t${h.line}`).join('\n');
  const a=document.createElement('a');a.href=URL.createObjectURL(new Blob([txt+'\n'],{type:'text/plain'}));a.download=`kubeock-logs-${new Date().toISOString().slice(0,16).replace(/[:T]/g,'-')}.txt`;a.click();setTimeout(()=>URL.revokeObjectURL(a.href),2000)}
