// ---------- detail drawer ----------
function dirty(){return S.file&&edVal()!==null&&edVal()!==S.orig}
async function closeDetail(){if(!S.sel)return true;
  if(dirty()&&!await confirmBox('You have unsaved compose changes. Discard them?','Discard',true))return false;
  forceCloseDetail();return true}
function forceCloseDetail(){discardTmp();stopLogs();S.sel=null;S.file=null;S.cm=null;S.ta=null;$('#detail').classList.add('hidden');$('#scrim').classList.add('hidden');if(S.view==='list')renderRows()}
$('#scrim').onclick=()=>closeDetail();
async function select(c){
  if(S.sel&&!(S.sel.server===c.server&&S.sel.name===c.name)&&dirty()&&!await confirmBox('You have unsaved compose changes. Discard them?','Discard',true))return;
  discardTmp();stopLogs();S.sel=c;S.file=null;S.cm=null;S.ta=null;S.tab='overview';
  $('#detail').classList.remove('hidden');$('#scrim').classList.remove('hidden');renderRows();renderDetail();
  if(c.running&&!S.stats[c.server+'/'+c.name])fetchStats([c.server]).then(updGauges);
}
function renderDetail(){
  const c=S.sel,dis=c.files.length?'':'disabled title="not a docker compose container"';
  $('#detail').innerHTML=`<div class="dr-head"><div class="dr-ico ${c.running?'run':'stop'}">${ic('box',24)}</div><div class="grow" id="dh" style="min-width:0"></div>
      <button class="icon-btn" id="dclose" title="Close (Esc)">${ic('x',18)}</button></div>
    <div class="dr-actions">
      <button class="act" data-a="restart">${ic('restart',15)}<span>Restart</span></button>
      <button class="act danger" data-a="stop">${ic('stop',13)}<span>Stop</span></button>
      <button class="act" data-a="start">${ic('play',13)}<span>Start</span></button>
      ${/paused/i.test(c.status)?`<button class="act" data-a="unpause">${ic('play',13)}<span>Unpause</span></button>`:`<button class="act" data-a="pause" ${c.running?'':'disabled'} title="Freeze all processes (docker pause)">${ic('stop',13)}<span>Pause</span></button>`}
      <button class="act danger" data-a="kill" ${c.running?'':'disabled'} title="Stop at once with SIGKILL (no graceful shutdown)">${ic('x',13)}<span>Kill</span></button>
      <button class="act danger" id="crm" title="Delete this container">${ic('trash',14)}<span>Remove</span></button>
      <span class="vsep"></span>
      <button class="act accent" data-c="up" ${dis}>${ic('up',15)}<span>Compose up -d</span></button>
      <button class="act" data-c="pull" ${dis}>${ic('download',15)}<span>Pull &amp; up</span></button>
      <button class="act" id="crebuild" ${dis} title="Rebuild / recreate this service: up -d --build --force-recreate ${esc(c.service||'')}">${ic('restart',15)}<span>Rebuild…</span></button>
      <button class="act" data-c="ps" ${dis}>${ic('list',15)}<span>Compose ps</span></button>
      <span class="vsep"></span>
      <button class="act accent" id="cshell" ${c.running?'':'disabled title="container is not running"'}>${ic('term',15)}<span>Shell</span></button>
      <button class="act" id="cfiles" title="Browse files inside this container and download them">${ic('folder',15)}<span>Files</span></button>
    </div>
    <div class="dgauges" id="dg"></div>
    <pre id="out" class="term hidden"></pre>
    <nav class="tabs">${[['overview','info'],['compose','file'],['logs','logs'],['exec','term'],['inspect','code']].map(([t,i])=>`<a data-t="${t}" class="${t===S.tab?'on':''}">${ic(i,14)} ${t[0].toUpperCase()+t.slice(1)}</a>`).join('')}<i class="ink"></i></nav>
    <div id="tabbody"></div>`;
  renderHead();updGauges();
  $('#dclose').onclick=()=>closeDetail();
  $$('#detail [data-a]').forEach(b=>b.onclick=()=>doAction(b,b.dataset.a));
  $$('#detail [data-c]').forEach(b=>b.onclick=()=>doCompose(b,b.dataset.c));
  $('#cshell').onclick=()=>openTerm(c.server,{container:c.name});if(c.files.length)$('#crebuild').onclick=()=>rebuildDlg(c,$('#crebuild'));
  $('#crm').onclick=()=>removeC(c);$('#cfiles').onclick=()=>openFiles(c.server,null,{container:c.name,running:c.running});
  $$('#detail .tabs a').forEach(a=>a.onclick=async()=>{
    if(S.tab==='compose'&&a.dataset.t!=='compose'&&dirty()&&!await confirmBox('Leave the editor? Unsaved changes will be lost.','Leave',true))return;
    if(S.tab==='compose'&&a.dataset.t!=='compose'){discardTmp();S.file=null;S.cm=null;S.ta=null}
    stopLogs();S.tab=a.dataset.t;$$('#detail .tabs a').forEach(x=>x.classList.toggle('on',x===a));moveInk();renderTab()});
  requestAnimationFrame(moveInk);renderTab();
}
function moveInk(){const a=$('#detail .tabs a.on'),ink=$('#detail .ink');if(a&&ink){ink.style.left=a.offsetLeft+'px';ink.style.width=a.offsetWidth+'px'}}
function renderHead(){const c=S.sel,dh=$('#dh');if(!dh)return;const ss=shortStatus(c.status);
  dh.innerHTML=`<h2>${esc(c.name)}</h2><div class="dr-sub"><span class="spill ${c.running?'run':'stop'}"><i></i>${c.running?'RUNNING':'STOPPED'}</span>
    <span>${esc(ss.t)}</span><span>${ic('server',13)} ${esc(c.server)}</span>${c.project?`<span>${ic('box',13)} ${esc(c.project)}</span>`:''}</div>`;
  const ico=$('#detail .dr-ico');if(ico)ico.className='dr-ico '+(c.running?'run':'stop')}
function updGauges(){const c=S.sel,dg=$('#dg');if(!c||!dg)return;if(c.kind==='pm2')return updPGauges();
  const st=S.stats[c.server+'/'+c.name];
  if(!c.running){dg.innerHTML='';dg.style.display='none';return}dg.style.display='';
  const g=(l,v,suf,p)=>`<div class="g"><div class="l">${l}</div><div class="v">${v}<small>${suf}</small></div>${p!=null?`<div class="t"><i style="width:${clamp(p)}%;background:${pgrad(p)}"></i></div>`:''}</div>`;
  dg.innerHTML=st?g('CPU',st.cpu.toFixed(1),'%',st.cpu)+g('Memory',st.memp.toFixed(1),'%',st.memp)+g('Mem used',esc(st.mem.split('/')[0].trim()),'/ '+esc((st.mem.split('/')[1]||'').trim()))+g('Net I/O',esc(st.net.split('/')[0].trim()),'↓ '+esc((st.net.split('/')[1]||'').trim())+' ↑')
    :['CPU','Memory','Mem used','Net I/O'].map(l=>`<div class="g"><div class="l">${l}</div><div class="v"><span class="spin"></span></div></div>`).join('');
}
function out(html){const o=$('#out');o.classList.remove('hidden');o.innerHTML=html;o.scrollTop=o.scrollHeight}
async function doAction(btn,a){const c=S.sel;
  if(a!=='start'&&!await confirmBox(`<b>${a}</b> container <code>${esc(c.name)}</code> on <b>${esc(c.server)}</b>?`,a[0].toUpperCase()+a.slice(1),a==='stop'))return;
  await busy(btn,async()=>{try{const j=await api('/api/action',{server:c.server,name:c.name,action:a});
    out(`<span class="p">$ docker ${a} ${esc(c.name)}</span>\n${esc(j.output)}\n<span class="${j.rc?'e':'ok'}">${j.rc?'✗ failed':'✓ done'}</span>`);
    toast(`${esc(c.name)}: ${a} ${j.rc?'failed':'done'}`,j.rc?'bad':'ok')}catch(e){out(`<span class="e">${esc(e.message)}</span>`);toast(esc(e.message),'bad')}});
  await scan(c.server);delete S.stats[c.server+'/'+c.name];if(S.sel&&S.sel.running)fetchStats([c.server]).then(updGauges);updGauges()}
function removeC(c){
  modal(`<h3>${ic('alert',20)} Remove container</h3>
   <p>Delete <code>${esc(c.name)}</code> on <b>${esc(c.server)}</b>. This cannot be undone. The image and named volumes stay.</p>
   ${c.project?`<p class="dim">This container belongs to compose project <b>${esc(c.project)}</b>. Running <i>Compose up -d</i> later will create it again.</p>`:''}
   <div class="form">
    ${c.running?`<label style="display:flex!important;gap:8px;align-items:center"><input type="checkbox" id="rmf" style="width:auto!important"> It is <b>running</b>: force (stop + remove)</label>`:''}
    <label style="display:flex!important;gap:8px;align-items:center"><input type="checkbox" id="rmv" style="width:auto!important"> Also delete its anonymous volumes (<code>-v</code>)</label>
    <label>Type <code>${esc(c.name)}</code> to confirm</label><input id="rmn" autocomplete="off" spellcheck="false"></div>
   <div id="rmerr" class="err" style="margin-top:8px"></div>
   <div class="row end" style="margin-top:6px"><button class="btn ghost" id="mno">Cancel</button><button class="btn danger" id="myes" disabled>${ic('trash',14)} Remove</button></div>`);
  const ok=()=>{$('#myes').disabled=!($('#rmn').value===c.name&&(!c.running||$('#rmf').checked))};
  $('#rmn').oninput=ok;if($('#rmf'))$('#rmf').onchange=ok;$('#rmn').focus();
  $('#rmn').onkeydown=e=>{if(e.key==='Enter'&&!$('#myes').disabled)$('#myes').click()};
  $('#mno').onclick=closeModal;
  $('#myes').onclick=async()=>{const b=$('#myes');b.disabled=true;b.innerHTML='<span class="spin"></span> Removing…';
    const force=!!($('#rmf')&&$('#rmf').checked),volumes=$('#rmv').checked;
    try{const j=await api('/api/remove',{server:c.server,name:c.name,confirm:$('#rmn').value,force,volumes});
      if(j.rc){$('#rmerr').textContent=j.output||('failed (exit '+j.rc+')');b.disabled=false;b.innerHTML=ic('trash',14)+' Remove';return}
      closeModal();toast(`${esc(c.name)} removed from ${esc(c.server)}`,'ok');
      if(S.sel&&S.sel.server===c.server&&S.sel.name===c.name)closeDetail();await scan(c.server)}
    catch(e){$('#rmerr').textContent=e.message;b.disabled=false;b.innerHTML=ic('trash',14)+' Remove'}};
}
async function doCompose(btn,cmd){const c=S.sel;
  const label={up:'docker compose up -d',pull:'docker compose pull && up -d',ps:'docker compose ps'}[cmd];
  if(cmd!=='ps'&&!await confirmBox(`Run <code>${label}</code> for project <b>${esc(c.project)}</b> on <b>${esc(c.server)}</b>?<br><br><span class="dim">${esc(c.workdir)}<br>Only services whose config or image changed get recreated.</span>`,'Run'))return;
  const head=`<span class="p">$ ${label}</span>  <span class="ts">${esc(c.server)}:${esc(c.workdir)}</span>\n`;
  out(head+'<span class="spin"></span> running…');
  await busy(btn,async()=>{try{const j=await api('/api/compose',{server:c.server,name:c.name,cmd});
      out(head+colorize(j.output||'(no output)')+`\n<span class="${j.rc?'e':'ok'}">${j.rc?'✗ exit '+j.rc:'✓ done'}</span>`);
      if(cmd!=='ps')toast(`${esc(c.project)}: ${label} ${j.rc?'failed':'completed'}`,j.rc?'bad':'ok')}
    catch(e){out(head+`<span class="e">${esc(e.message)}</span>`);toast(esc(e.message),'bad')}});
  if(cmd!=='ps')scan(c.server)}
// up -d with options (fresh container for one service, rebuild its image, …)
const RB=(()=>{try{return JSON.parse(localStorage.getItem('kubeock.rebuild'))||{}}catch(_){return{}}})();
function rebuildDlg(c,btn){const o={service:true,build:true,recreate:true,nodeps:false,nocache:false,...RB},svc=c.service||'';
  const cmdOf=()=>{const s=o.service&&svc?' '+svc:'';return (o.nocache?`docker compose build --no-cache${s} && `:'')+`docker compose up -d${o.build?' --build':''}${o.recreate?' --force-recreate':''}${s&&o.nodeps?' --no-deps':''}${s}`};
  const opt=(k,l,d)=>`<label class="pk" style="margin-top:8px!important"><input type="checkbox" data-o="${k}" ${o[k]?'checked':''}><div><b>${l}</b><div class="small dim">${d}</div></div></label>`;
  modal(`<h3>${ic('restart',20)} Rebuild / recreate</h3>
   <p class="small mut" style="margin:0 0 6px">Project <b>${esc(c.project)}</b> on <b>${esc(c.server)}</b> · <span class="mono">${esc(c.workdir)}</span></p>
   <div class="seg" id="rbs" style="margin:6px 0 4px"><button data-s="1" class="${o.service?'on':''}" ${svc?'':'disabled'}>Only ${esc(svc||'this service')}</button><button data-s="0" class="${o.service?'':'on'}">Whole project</button></div>
   ${opt('build','Build the image','<code>--build</code>: rebuild from the Dockerfile first (no effect for services that only use an image)')}
   ${opt('recreate','Fresh container','<code>--force-recreate</code>: replace the container even if nothing changed')}
   <div id="rbnd">${opt('nodeps','Leave dependencies alone','<code>--no-deps</code>: don\'t start or touch the services this one depends on')}</div>
   ${opt('nocache','Build without cache','<code>build --no-cache</code> first: slower, but every step of the Dockerfile runs again')}
   <pre class="term" id="rbcmd" style="margin-top:12px;white-space:pre-wrap"></pre>
   <div class="row end"><button class="btn ghost" id="mno">Cancel</button><button class="btn primary" id="rbgo">${ic('play',13)} Run</button></div>`);
  const upd=()=>{$('#rbcmd').textContent='$ '+cmdOf();$('#rbnd').style.display=o.service&&svc?'':'none';
    $$('#rbs button').forEach(b=>b.classList.toggle('on',(b.dataset.s==='1')===o.service))};upd();
  $('#rbs').onclick=e=>{const b=e.target.closest('[data-s]');if(!b||b.disabled)return;o.service=b.dataset.s==='1';upd()};
  $$('#mbox [data-o]').forEach(i=>i.onchange=()=>{o[i.dataset.o]=i.checked;upd()});
  $('#mno').onclick=closeModal;
  $('#rbgo').onclick=async()=>{closeModal();Object.assign(RB,o);try{localStorage.setItem('kubeock.rebuild',JSON.stringify(RB))}catch(_){}
    const label=cmdOf(),head=`<span class="p">$ ${esc(label)}</span>  <span class="ts">${esc(c.server)}:${esc(c.workdir)}</span>\n`;
    out(head+'<span class="spin"></span> running… (a build can take a few minutes)');
    await busy(btn,async()=>{try{const j=await api('/api/compose',{server:c.server,name:c.name,cmd:'rebuild',opts:o});
        out(head+colorize(j.output||'(no output)')+`\n<span class="${j.rc?'e':'ok'}">${j.rc?'✗ exit '+j.rc:'✓ done'}</span>`);
        toast(`${esc(o.service&&svc?svc:c.project)}: ${j.rc?'rebuild failed':'rebuilt'}`,j.rc?'bad':'ok')}
      catch(e){out(head+`<span class="e">${esc(e.message)}</span>`);toast(esc(e.message),'bad')}});
    scan(c.server)}}
function colorize(t){return t.split('\n').map(l=>{const e=esc(l);
  if(/\b(error|fatal|panic|exception|failed|refused|denied)\b/i.test(l))return`<span class="e">${e}</span>`;
  if(/\b(warn|warning|deprecated)\b/i.test(l))return`<span class="w">${e}</span>`;
  return e.replace(/^(\d{4}-\d\d-\d\d[T ][\d:.,]+Z?)/,'<span class="ts">$1</span>')}).join('\n')}

function renderTab(){({overview,compose,logs,exec,inspect})[S.tab]($('#tabbody'),S.sel)}
function overview(b,c){
  const ssh=c.workdir?`ssh -t ${c.server} "cd '${c.workdir}' && exec \\$SHELL -l"`:`ssh ${c.server}`;
  const ports=portsOf(c.ports);
  const cp=v=>`<span class="copy" data-copy="${esc(v)}" title="copy">${ic('copy',13)}</span>`;
  b.innerHTML=`<div class="kv">
   <div>Image</div><div><code>${esc(c.image)}</code>${cp(c.image)}</div>
   <div>Status</div><div>${esc(c.status)}</div>
   <div>Ports</div><div class="ports">${ports.length?ports.map(p=>`<span class="port">${p}</span>`).join(''):`<span class="dim">${esc(c.ports||'none')}</span>`}</div>
   ${c.files.length?`<div>Project</div><div><b>${esc(c.project)}</b> <span class="dim">· service</span> ${esc(c.service)}</div>
   <div>Directory</div><div><code>${esc(c.workdir)}</code>${cp(c.workdir)}</div>
   <div>Compose file</div><div>${c.files.map(f=>`<code>${esc(f)}</code>${cp(f)}`).join('<br>')}</div>`
   :`<div>Compose</div><div class="dim">Not started by docker compose (plain docker run / Portainer) — no compose file to edit.</div>`}
   <div>Terminal</div><div><code>${esc(ssh)}</code>${cp(ssh)}</div>
  </div>
  ${c.files.length?`<div class="row"><button class="btn primary" id="goedit">${ic('edit',15)} Edit compose file</button><button class="btn" id="golog">${ic('logs',15)} View logs</button></div>`:''}`;
  b.querySelectorAll('[data-copy]').forEach(x=>x.onclick=()=>{navigator.clipboard?.writeText(x.dataset.copy).then(()=>toast('Copied to clipboard','ok',1500),()=>toast('Copy failed','bad'))});
  $('#goedit')&&($('#goedit').onclick=()=>$('#detail [data-t=compose]').click());
  $('#golog')&&($('#golog').onclick=()=>$('#detail [data-t=logs]').click());
}
// --- compose editor ---
function edVal(){return S.cm?S.cm.getValue():S.ta?S.ta.value:null}
function discardTmp(){if(S.tmp&&S.sel){raw('/api/discard',{server:S.sel.server,tmp:S.tmp}).catch(()=>{});S.tmp=null}}
function compose(b,c){
  if(!c.files.length){b.innerHTML='<div class="note warn">This container was not started with docker compose, so there is no compose file to edit.</div>';return}
  S.file=S.file||c.files[0];
  b.innerHTML=`<div class="row"><select id="fsel" style="max-width:100%;flex:1;font-family:var(--mono);font-size:12px">${c.files.map(f=>`<option ${f===S.file?'selected':''}>${esc(f)}</option>`).join('')}</select>
    <button class="btn" id="freload">${ic('restart',14)} Reload</button><button class="btn primary" id="freview" disabled>${ic('check',14)} Review &amp; save</button></div>
    <div id="fnote" class="dim small"></div>
    <div id="editor"><div class="sk" style="flex:1;min-height:360px"></div></div><div id="review" class="hidden" style="display:flex;flex-direction:column;gap:12px"></div>`;
  $('#fsel').onchange=async e=>{if(dirty()&&!await confirmBox('Discard unsaved changes?','Discard',true)){e.target.value=S.file;return}S.file=e.target.value;loadFile()};
  $('#freload').onclick=async()=>{if(dirty()&&!await confirmBox('Discard unsaved changes and reload from the server?','Reload',true))return;loadFile()};
  $('#freview').onclick=e=>review(e.currentTarget);
  loadFile();
}
async function loadFile(){const c=S.sel;discardTmp();S.cm=null;S.ta=null;
  $('#editor').innerHTML='<div class="sk" style="flex:1;min-height:360px"></div>';$('#review').classList.add('hidden');$('#editor').classList.remove('hidden');
  try{const j=await api('/api/file',{server:c.server,name:c.name,path:S.file});S.orig=j.content;S.sha=j.sha;
    $('#fnote').innerHTML=(j.elevated?`${ic('lock',12)} opened with sudo · `:'')+'<kbd>Ctrl</kbd> <kbd>S</kbd> to review · <kbd>Ctrl</kbd> <kbd>F</kbd> find · a backup is kept on every save';
    $('#editor').innerHTML='';
    if(window.CodeMirror){S.cm=CodeMirror($('#editor'),{value:j.content,mode:'yaml',theme:'material-darker',lineNumbers:true,indentUnit:2,tabSize:2,
      extraKeys:{Tab:cm=>cm.replaceSelection('  '),'Ctrl-S':()=>$('#freview').click(),'Cmd-S':()=>$('#freview').click()}});setTimeout(()=>S.cm&&S.cm.refresh(),20)}
    else{S.ta=document.createElement('textarea');S.ta.spellcheck=false;S.ta.value=j.content;$('#editor').appendChild(S.ta);
      S.ta.onkeydown=e=>{if((e.ctrlKey||e.metaKey)&&e.key==='s'){e.preventDefault();$('#freview').click()}}}
    $('#freview').disabled=false;
  }catch(e){$('#editor').innerHTML=`<div class="note bad" style="flex:1">${esc(e.message)}</div>`}}
function diffHtml(d){return d.split('\n').map(l=>`<span class="${l.startsWith('+++')||l.startsWith('---')||l.startsWith('@@')?'h':l.startsWith('+')?'a':l.startsWith('-')?'d':''}">${esc(l)}</span>`).join('\n')}
async function review(btn){const c=S.sel,content=edVal();discardTmp();
  await busy(btn,async()=>{let j;try{j=await api('/api/validate',{server:c.server,name:c.name,path:S.file,content,orig:S.orig})}
    catch(e){toast(esc(e.message),'bad');return}
    if(!j.diff){toast('No changes to save','info',2000);return}
    S.tmp=j.tmp;
    $('#editor').classList.add('hidden');const r=$('#review');r.classList.remove('hidden');
    r.innerHTML=`<div class="note ${j.valid?'good':'bad'}">${j.valid?`${ic('check',15)} <b>Valid compose file</b> <span class="mut">— checked with docker compose config on ${esc(c.server)}</span>`:`${ic('alert',15)} <b>docker compose says this file is invalid</b>`}</div>
      ${j.output.trim()?`<pre class="term">${colorize(j.output.trim())}</pre>`:''}
      <div class="mut small" style="font-weight:600;letter-spacing:1px">CHANGES</div><pre class="term chrome diff">${diffHtml(j.diff)}</pre>
      ${j.valid?'':'<label class="toggle"><input type="checkbox" id="anyway"><span></span>Save anyway</label>'}
      <div class="row end"><button class="btn ghost" id="back">${ic('back',14)} Back to editor</button><button class="btn primary" id="dosave" ${j.valid?'':'disabled'}>${ic('check',15)} Save to server</button></div>`;
    $('#anyway')&&($('#anyway').onchange=e=>$('#dosave').disabled=!e.target.checked);
    $('#back').onclick=()=>{discardTmp();r.classList.add('hidden');$('#editor').classList.remove('hidden');S.cm&&S.cm.refresh()};
    $('#dosave').onclick=e=>save(e.currentTarget,content);
  })}
async function save(btn,content){const c=S.sel;
  await busy(btn,async()=>{try{const j=await api('/api/save',{server:c.server,name:c.name,path:S.file,tmp:S.tmp,sha:S.sha});
      S.tmp=null;S.orig=content;S.sha=j.sha;toast('Compose file saved','ok');
      $('#review').innerHTML=`<div class="note good">${ic('check',15)} <b>Saved</b> <code>${esc(c.server)}:${esc(S.file)}</code>${j.elevated?' <span class="mut">(with sudo)</span>':''}<br><span class="mut small">Backup: <code>${esc(j.backup)}</code></span></div>
        <div class="note warn">Changes go live only when containers are recreated.</div>
        <div class="row"><button class="btn primary" id="apply">${ic('up',15)} Apply now · compose up -d</button><button class="btn ghost" id="back2">Continue editing</button></div>`;
      $('#apply').onclick=e=>doCompose(e.currentTarget,'up');
      $('#back2').onclick=()=>{$('#review').classList.add('hidden');$('#editor').classList.remove('hidden');S.cm&&S.cm.refresh()};
    }catch(e){toast(esc(e.message),'bad',7000);$('#review').insertAdjacentHTML('afterbegin',`<div class="note bad">${esc(e.message)}</div>`)}})}
// --- logs ---
function stopLogs(){clearInterval(S.logTimer);S.logTimer=null}
function logs(b,c){
  b.innerHTML=`<div class="row"><select id="ltail"><option value="100">Last 100</option><option value="300" selected>Last 300</option><option value="1000">Last 1000</option><option value="5000">Last 5000</option></select>
   <select id="lsince" style="width:auto"><option value="">any time</option><option value="5m">5 min</option><option value="30m">30 min</option><option value="1h">1 hour</option><option value="6h">6 hours</option><option value="24h">24 hours</option></select>
   <label class="small" style="display:flex;gap:5px;align-items:center;margin:0"><input type="checkbox" id="lts"> time</label>
   <div class="search" style="min-width:160px"><span>${ic('search',14)}</span><input id="lgrep" placeholder="Filter lines…"></div>
   <label class="toggle"><input type="checkbox" id="lauto"><span></span>Follow</label><button class="btn" id="lref">${ic('restart',14)}</button><button class="btn ghost" id="ldl" title="Download">${ic('download',14)}</button></div>
   <pre id="logs" class="term chrome" style="flex:1;min-height:340px"><span class="spin"></span></pre>`;
  let text='';
  const show=()=>{const g=$('#lgrep')?.value.toLowerCase(),el=$('#logs');if(!el)return;const atBottom=el.scrollHeight-el.scrollTop-el.clientHeight<60;
    const lines=g?text.split('\n').filter(l=>l.toLowerCase().includes(g)).join('\n'):text;el.innerHTML=colorHL(lines,$('#lgrep').value);
    if(atBottom||!el.dataset.init){el.scrollTop=el.scrollHeight;el.dataset.init=1}};
  const load=async()=>{try{const j=await api('/api/logs',{server:c.server,name:c.name,tail:$('#ltail').value,since:$('#lsince').value,timestamps:$('#lts').checked});text=j.output||'(no logs)';show()}catch(e){text='ERROR: '+e.message;show()}};
  $('#lref').onclick=load;$('#ltail').onchange=load;$('#lsince').onchange=load;$('#lts').onchange=load;$('#lgrep').oninput=show;
  $('#ldl').onclick=()=>{const a=document.createElement('a');a.href=URL.createObjectURL(new Blob([text],{type:'text/plain'}));a.download=`${c.name}-${c.server}.log`;document.body.appendChild(a);a.click();a.remove()};
  $('#lauto').onchange=e=>{stopLogs();if(e.target.checked){S.logTimer=setInterval(load,3000);load()}};
  load();
}
// --- exec ---
function exec(b,c){
  b.innerHTML=`<div class="dim small">Runs a one-off command inside the container (non-interactive). For a full shell use <code>kubeock sh ${esc(c.name)}</code> in a terminal.</div>
   <div class="search"><span class="p mono" style="color:#9d8bff">$</span><input id="xcmd" placeholder="env | sort      ls -la /app      cat /etc/hosts"><button class="btn primary" id="xrun" style="margin:4px -8px 4px 0;padding:6px 12px">${ic('play',12)} Run</button></div>
   <pre id="xout" class="term chrome" style="flex:1;min-height:260px"><span class="ts">output appears here</span></pre>`;
  const hist=[];
  const go=()=>busy($('#xrun'),async()=>{const cmd=$('#xcmd').value.trim();if(!cmd)return;
    try{const j=await api('/api/exec',{server:c.server,name:c.name,cmd});hist.push(`<span class="p">$ ${esc(cmd)}</span>\n${colorize(j.output)}${j.rc?`\n<span class="e">✗ exit ${j.rc}</span>`:''}`)}
    catch(e){hist.push(`<span class="p">$ ${esc(cmd)}</span>\n<span class="e">${esc(e.message)}</span>`)}
    $('#xout').innerHTML=hist.join('\n\n');$('#xout').scrollTop=1e9;$('#xcmd').select()});
  $('#xrun').onclick=go;$('#xcmd').onkeydown=e=>{if(e.key==='Enter')go()};$('#xcmd').focus();
}
// --- inspect ---
async function inspect(b,c){b.innerHTML='<pre id="ins" class="term" style="flex:1"><span class="spin"></span></pre>';
  try{const j=await api('/api/inspect',{server:c.server,name:c.name});if(inspectInfo(b,c,j))return;
    $('#ins').innerHTML=esc(j.output).replace(/(&quot;[^&]*?&quot;)(\s*:)/g,'<span class="p">$1</span>$2').replace(/:\s(&quot;.*?&quot;)/g,': <span class="ok">$1</span>')}
  catch(e){$('#ins').textContent=e.message}}

