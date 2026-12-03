// ---------- systemd services ----------
const SV={timer:null};
function openSvc(server){Object.assign(SV,{server,f:'run',q:'',sel:null,mode:'status',items:null});clearInterval(SV.timer);
  modal(`<h3><span class="bigic" style="width:36px;height:36px;border-radius:11px">${ic('cpu',18)}</span> Services · ${esc(server)}</h3>
   <div class="row" style="gap:8px;margin-top:6px;flex-wrap:wrap"><div class="search" style="flex:1;min-width:180px"><span>${ic('search',14)}</span><input id="svq" placeholder="Filter services… nginx, mysql, php-fpm"></div>
    <div class="seg" id="svf"><button data-f="run" class="on">Running <span id="sv-run">·</span></button><button data-f="failed">Failed <span id="sv-failed">·</span></button><button data-f="all">All <span id="sv-all">·</span></button></div>
    <button class="btn sm" id="svref" title="Refresh">${ic('restart',13)}</button></div>
   <div id="svlist" class="fblist" style="max-height:40vh"></div><div id="svpane"></div>
   <div class="row end" style="margin-top:10px"><button class="btn ghost" id="mno">Close</button></div>`,'xl');
  $('#mno').onclick=()=>{clearInterval(SV.timer);closeModal()};$('#svref').onclick=svLoad;
  $('#svq').oninput=e=>{SV.q=e.target.value.toLowerCase();svRender()};$('#svq').focus();
  $('#svf').onclick=e=>{const b=e.target.closest('[data-f]');if(!b)return;SV.f=b.dataset.f;$$('#svf button').forEach(x=>x.classList.toggle('on',x===b));svRender()};
  $('#svlist').onclick=e=>{const r=e.target.closest('[data-u]');if(!r)return;const a=e.target.closest('[data-sa]');
    if(a){e.stopPropagation();a.dataset.sa==='logs'?svShow(r.dataset.u,'logs'):svAct(r.dataset.u,a.dataset.sa,a)}else svShow(r.dataset.u,'status')};
  svLoad()}
const svRun=i=>i.active==='active'||i.active==='activating'||i.active==='reloading';
async function svLoad(){const el=$('#svlist');if(!el)return;if(!SV.items)el.innerHTML='<div class="mut" style="padding:24px;text-align:center"><span class="spin"></span></div>';
  try{SV.items=(await api('/api/svc',{server:SV.server})).items}catch(e){if($('#svlist'))$('#svlist').innerHTML=`<div class="note warn" style="margin:10px">${esc(e.message)}</div>`;return}
  const f=SV.items.filter(i=>i.active==='failed').length;
  if($('#sv-run')){$('#sv-run').textContent=SV.items.filter(svRun).length;$('#sv-failed').textContent=f;$('#sv-failed').style.color=f?'var(--bad)':'';$('#sv-all').textContent=SV.items.length}
  svRender()}
function svRender(){const el=$('#svlist');if(!el||!SV.items)return;
  const its=SV.items.filter(i=>(SV.f==='all'||(SV.f==='failed'?i.active==='failed':svRun(i)))&&(!SV.q||(i.unit+' '+i.desc).toLowerCase().includes(SV.q)))
    .sort((a,b)=>(a.active==='failed'?0:1)-(b.active==='failed'?0:1)||a.unit.localeCompare(b.unit));
  el.innerHTML=its.map(i=>`<div class="svrow ${SV.sel===i.unit?'on':''}" data-u="${esc(i.unit)}"><span class="d ${esc(i.active)}" title="${esc(i.active)} (${esc(i.sub)})"></span>
     <b title="${esc(i.unit)}">${esc(i.unit.replace(/\.service$/,''))}</b><span class="ds" title="${esc(i.desc)}">${esc(i.desc)}</span>
     <span><span class="tag ${i.enabled==='enabled'?'use':'mut'}" title="starts at boot?">${esc(i.enabled||'–')}</span></span>
     <span class="svacts"><button class="btn sm" data-sa="restart">${ic('restart',12)} Restart</button>${svRun(i)?`<button class="btn sm" data-sa="stop">${ic('stop',11)}</button>`:`<button class="btn sm" data-sa="start">${ic('play',11)}</button>`}<button class="btn sm" data-sa="logs">${ic('logs',12)} Logs</button></span></div>`).join('')
    ||`<div class="dim" style="padding:20px;text-align:center">${SV.f==='failed'&&!SV.q?'No failed services 👍':'No services match'}</div>`}
function svShow(u,mode){SV.sel=u;SV.mode=mode;clearInterval(SV.timer);svRender();
  $('#svpane').innerHTML=`<div class="row" style="margin-top:12px;gap:8px;flex-wrap:wrap"><b class="mono">${esc(u)}</b><div class="seg" id="svm"><button data-m="status" class="${mode==='status'?'on':''}">Status</button><button data-m="logs" class="${mode==='logs'?'on':''}">Logs</button></div>
    <span class="grow"></span><select id="svtail" class="${mode==='logs'?'':'hidden'}"><option value="100">Last 100</option><option value="300" selected>Last 300</option><option value="1000">Last 1000</option></select>
    <div class="search ${mode==='logs'?'':'hidden'}" style="min-width:150px"><span>${ic('search',14)}</span><input id="svgrep" placeholder="Filter lines…"></div>
    <label class="toggle ${mode==='logs'?'':'hidden'}"><input type="checkbox" id="svfol"><span></span>Follow</label><button class="btn sm" id="svpref">${ic('restart',13)}</button></div>
   <pre id="svout" class="term chrome" style="max-height:36vh;min-height:160px;overflow:auto;margin-top:8px"><span class="spin"></span></pre>`;
  let txt='';const show=()=>{const o=$('#svout');if(!o)return;const g=($('#svgrep')||{}).value||'';const atB=o.scrollHeight-o.scrollTop-o.clientHeight<60;
    o.innerHTML=colorHL(g?txt.split('\n').filter(l=>l.toLowerCase().includes(g.toLowerCase())).join('\n'):txt,g);if(mode==='logs'&&(atB||!o.dataset.init)){o.scrollTop=o.scrollHeight;o.dataset.init=1}};
  const load=async()=>{if(!$('#svout')){clearInterval(SV.timer);return}
    try{const j=await api('/api/svc_action',{server:SV.server,unit:u,action:mode,tail:($('#svtail')||{}).value});txt=j.output||'(empty)'}catch(e){txt='ERROR: '+e.message}show()};
  $('#svm').onclick=e=>{const b=e.target.closest('[data-m]');if(b&&b.dataset.m!==mode)svShow(u,b.dataset.m)};
  $('#svpref').onclick=load;if($('#svtail'))$('#svtail').onchange=load;if($('#svgrep'))$('#svgrep').oninput=show;
  $('#svfol').onchange=e=>{clearInterval(SV.timer);if(e.target.checked){SV.timer=setInterval(load,3000);load()}};
  load();setTimeout(()=>$('#svpane').scrollIntoView({block:'nearest',behavior:'smooth'}),50)}
async function svAct(u,a,btn){
  if(a!=='start'&&!await new Promise(res=>{const prev=$('#mbox').innerHTML;   // inline confirm inside the services window
      const bar=document.createElement('div');bar.className='note warn';bar.style.margin='10px 0';
      bar.innerHTML=`<b>${a}</b> <code>${esc(u)}</code> on <b>${esc(SV.server)}</b>? ${a==='stop'?'It stays stopped until started again.':'It will be briefly unavailable.'}
        <span style="float:right;display:flex;gap:6px"><button class="btn ghost sm" id="svno">Cancel</button><button class="btn sm ${a==='stop'?'danger':'primary'}" id="svyes">${a[0].toUpperCase()+a.slice(1)}</button></span>`;
      $('#svlist').before(bar);$('#svyes').focus();
      $('#svno').onclick=()=>{bar.remove();res(false)};$('#svyes').onclick=()=>{bar.remove();res(true)}}))return;
  if(btn){btn.disabled=true;btn.innerHTML='<span class="spin"></span>'}
  try{const j=await api('/api/svc_action',{server:SV.server,unit:u,action:a});
    toast(`${esc(u)}: ${a} ${j.rc?'failed':'done'} — ${esc((j.output.match(/now: (\S+)/)||[])[1]||'')}`,j.rc?'bad':'ok');
    if(j.rc&&$('#svlist')){SV.sel=u;svShow(u,'status');setTimeout(()=>{const o=$('#svout');if(o)o.insertAdjacentHTML('afterbegin',`<span class="e">$ systemctl ${a} ${esc(u)}\n${esc(j.output)}</span>\n\n`)},900)}}
  catch(e){toast(esc(e.message),'bad')}
  await svLoad();if(SV.sel===u&&!$('#svout'))svShow(u,'status')}

// ---------- PM2: watch many processes' logs together ----------
const PL={timer:null};
function pmAllLogs(){const procs=pm2Procs();if(!procs.length){toast('No PM2 processes here','info');return}
  clearInterval(PL.timer);PL.procs=procs;PL.data={};
  const def=procs.filter(p=>p.status==='errored'||(p.restarts||0)>0);PL.pick=new Set((def.length?def:procs).slice(0,12).map(pKey));
  modal(`<h3><span class="bigic" style="width:36px;height:36px;border-radius:11px">${ic('logs',18)}</span> PM2 logs · ${esc(S.fserver)}</h3>
   <div class="rwrap"><div class="rleft" style="max-height:62vh;overflow:auto"><div class="row" style="gap:10px;margin-bottom:6px"><b class="small">Processes</b><span class="grow"></span><a id="plall" class="small" style="cursor:pointer;color:var(--at)">All</a><a id="plnone" class="small" style="cursor:pointer;color:var(--at)">None</a></div><div id="plist"></div></div>
   <div style="min-width:0;display:flex;flex-direction:column;gap:8px"><div class="row" style="gap:8px;flex-wrap:wrap">
     <div class="seg" id="plstream"><button data-s="all" class="on">Both</button><button data-s="stdout">Out</button><button data-s="stderr">Error</button></div>
     <label class="toggle" title="show only lines that look like errors"><input type="checkbox" id="plerr"><span></span>Errors only</label>
     <div class="search" style="flex:1;min-width:140px"><span>${ic('search',14)}</span><input id="plgrep" placeholder="Search in logs…"></div>
     <select id="pltail"><option value="50">Last 50</option><option value="200" selected>Last 200</option><option value="1000">Last 1000</option></select>
     <label class="toggle"><input type="checkbox" id="plfol" checked><span></span>Follow</label><button class="btn sm" id="plref">${ic('restart',13)}</button></div>
    <pre id="plout" class="term chrome" style="height:56vh;overflow:auto;margin:0"><span class="spin"></span></pre></div></div>
   <div class="row end" style="margin-top:10px"><span class="dim small grow" id="plinfo"></span><button class="btn ghost" id="mno">Close</button></div>`,'xl');
  const renderList=()=>{$('#plist').innerHTML=PL.procs.map(p=>`<label style="display:flex;gap:8px;align-items:center;padding:5px 2px;cursor:pointer;font-size:12.5px">
     <input type="checkbox" class="ck" data-pl="${esc(pKey(p))}" ${PL.pick.has(pKey(p))?'checked':''}><span class="pulse st-${pRun(p)?'ok':'error'}" style="margin:0"></span>
     <span style="min-width:0;overflow:hidden;text-overflow:ellipsis;white-space:nowrap">${esc(p.name)} <span class="dim">#${p.id} · ${esc(p.user)}</span></span>${p.restarts?`<span class="hb ${p.restarts>20?'bad':''}">↺${p.restarts}</span>`:''}</label>`).join('')};
  let stream='all';
  const show=()=>{const o=$('#plout');if(!o)return;const g=$('#plgrep').value,gl=g.toLowerCase(),eo=$('#plerr').checked,atB=o.scrollHeight-o.scrollTop-o.clientHeight<60;
    const sel=PL.procs.filter(p=>PL.pick.has(pKey(p)));
    if(!sel.length){o.innerHTML='<span class="dim">Tick processes on the left.</span>';return}
    let hits=0;
    o.innerHTML=sel.map(p=>{const d=PL.data[pKey(p)];let body;
      if(!d)body='<span class="spin"></span>';else if(d.error)body=`<span class="e">${esc(d.error)}</span>`;
      else{const parts=d.logs.filter(l=>stream==='all'||l.name===stream);
        body=parts.map(l=>{let ls=l.text.replace(/\n$/,'').split('\n').filter(Boolean);
          if(eo)ls=ls.filter(x=>ERR_RE.test(x));if(gl)ls=ls.filter(x=>x.toLowerCase().includes(gl));hits+=ls.length;
          return ls.length?`<span class="ts">${l.name==='stderr'?'· error log':'· out log'}</span>\n${colorHL(ls.join('\n'),g,l.name==='stderr')}`:''}).filter(Boolean).join('\n')||'<span class="dim">(nothing'+(eo||gl?' matching':'')+')</span>'}
      return `<span class="p">━━ ${esc(p.name)} #${p.id} · ${esc(p.user)} ━━</span>\n${body}`}).join('\n\n');
    $('#plinfo').textContent=(eo||gl)?`${hits} matching line${hits===1?'':'s'}`:`${sel.length} process${sel.length>1?'es':''} · refreshes every 4s while Follow is on`;
    if(atB||!o.dataset.init){o.scrollTop=o.scrollHeight;o.dataset.init=1}};
  const load=async()=>{if(!$('#plout')){clearInterval(PL.timer);return}
    const sel=PL.procs.filter(p=>PL.pick.has(pKey(p)));
    await Promise.all(sel.map(async p=>{try{const j=await api('/api/pm2_logs',{...pArgs(p),tail:$('#pltail').value});PL.data[pKey(p)]={logs:j.logs||[]}}catch(e){PL.data[pKey(p)]={error:e.message}}}));show()};
  const follow=()=>{clearInterval(PL.timer);if($('#plfol').checked)PL.timer=setInterval(load,4000)};
  renderList();
  $('#plist').onchange=e=>{const k=e.target.dataset.pl;if(!k)return;e.target.checked?PL.pick.add(k):PL.pick.delete(k);
    if(PL.pick.size>20){PL.pick.delete(k);e.target.checked=false;toast('Up to 20 processes at once','info');return}show();if(e.target.checked&&!PL.data[k])load()};
  $('#plall').onclick=()=>{PL.pick=new Set(PL.procs.slice(0,20).map(pKey));renderList();load()};$('#plnone').onclick=()=>{PL.pick.clear();renderList();show()};
  $('#plstream').onclick=e=>{const x=e.target.closest('[data-s]');if(!x)return;stream=x.dataset.s;$$('#plstream button').forEach(y=>y.classList.toggle('on',y===x));show()};
  $('#plerr').onchange=show;$('#plgrep').oninput=show;$('#pltail').onchange=load;$('#plref').onclick=load;$('#plfol').onchange=follow;
  $('#mno').onclick=()=>{clearInterval(PL.timer);closeModal()};
  load();follow()}
$('#pmlogs').innerHTML=ic('logs',15)+' All logs';$('#pmlogs').onclick=()=>pmAllLogs();
$('#topsvc').innerHTML=ic('cpu',15)+' Services';$('#topsvc').onclick=()=>S.fserver&&openSvc(S.fserver);
$('#topdb').innerHTML=ic('disk',15)+' Databases';$('#topdb').onclick=()=>S.fserver&&openDb(S.fserver);

