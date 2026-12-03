// ---------- edit a file on the server ----------
const CM_BASE='https://cdnjs.cloudflare.com/ajax/libs/codemirror/5.65.16/';
const CM_EXT={yml:'yaml',yaml:'yaml',json:'javascript',js:'javascript',mjs:'javascript',cjs:'javascript',ts:'javascript',
  sh:'shell',bash:'shell',zsh:'shell',env:'shell',py:'python',conf:'nginx',xml:'xml',svg:'xml',html:'xml',css:'css',sql:'sql',
  ini:'properties',cfg:'properties',properties:'properties',toml:'toml',md:'markdown',service:'properties',timer:'properties'};
const CM_DEPS={dockerfile:['addon/mode/simple.min.js']};
const cmLoaded={yaml:true};
function cmMode(name,path){const n=name.toLowerCase();
  if(n==='dockerfile'||n.startsWith('dockerfile.')||n.endsWith('.dockerfile'))return'dockerfile';
  if(/^\.(bashrc|bash_profile|profile|zshrc|bash_logout|bash_aliases)$/.test(n)||n.startsWith('.env')||n==='crontab')return'shell';
  if(/\/nginx\//.test(path)||/\/(sites-available|sites-enabled|conf\.d)\//.test(path))return'nginx';
  if(n==='.gitconfig'||n==='.gitmodules')return'properties';
  return CM_EXT[n.includes('.')?n.split('.').pop():'']||null}
// find / replace bar in every code editor (compose, file editor, Kubernetes YAML): Ctrl+F, Ctrl+H, Enter / Shift+Enter, F3, Esc
function cmFind(cm){
  let bar=null,ms=[],cur=-1,marks=[],curMark=null,tm=0,rep=false;
  const clear=()=>{marks.forEach(m=>m.clear());marks=[];if(curMark){curMark.clear();curMark=null}};
  const rx=()=>{const q=bar.querySelector('.cfq').value;if(!q)return null;const cs=bar.querySelector('.cfc').classList.contains('on'),re=bar.querySelector('.cfr').classList.contains('on');
    try{return new RegExp(re?q:q.replace(/[.*+?^${}()|[\]\\]/g,'\\$&'),'g'+(cs?'':'i')+'m')}catch(_){return false}};
  const count=()=>{const el=bar.querySelector('.cfn');const r=rx();
    el.textContent=r===false?'bad regex':!bar.querySelector('.cfq').value?'':ms.length?`${cur+1} of ${ms.length}${ms.length>=5000?'+':''}`:'no results';
    el.classList.toggle('bad',r===false||(!!bar.querySelector('.cfq').value&&!ms.length))};
  const run=(scroll=true)=>{clear();ms=[];const r=rx();
    if(r){const t=cm.getValue();let m;while((m=r.exec(t))&&ms.length<5000){if(!m[0].length){r.lastIndex++;continue}ms.push([m.index,m.index+m[0].length])}}
    const pos=ms.map(([a,b])=>({from:cm.posFromIndex(a),to:cm.posFromIndex(b)}));ms=pos;
    if(ms.length<=2000)cm.operation(()=>ms.forEach(p=>marks.push(cm.markText(p.from,p.to,{className:'cm-fm'}))));
    if(!ms.length){cur=-1;return count()}
    const at=cm.indexFromPos(cm.getCursor('from'));cur=ms.findIndex(p=>cm.indexFromPos(p.from)>=at);go(cur<0?0:cur,false,scroll)};
  const go=(i,sel=true,scroll=true)=>{if(!ms.length)return count();cur=(i+ms.length)%ms.length;const p=ms[cur];if(curMark)curMark.clear();
    curMark=cm.markText(p.from,p.to,{className:'cm-fc'});if(sel)cm.setSelection(p.from,p.to);if(scroll)cm.scrollIntoView({from:p.from,to:p.to},90);count()};
  const step=d=>{if(!bar)return open(false);if(!ms.length)run();else go(cur+d)};
  const replOne=()=>{if(cm.getOption('readOnly')||!ms.length)return;const r=rx();if(!r)return;const p=ms[cur],txt=cm.getRange(p.from,p.to);
    const nr=new RegExp(r.source,r.flags.replace('g',''));const at=cm.indexFromPos(p.from);
    cm.replaceRange(txt.replace(nr,bar.querySelector('.cfw').value),p.from,p.to,'+find');run();if(ms.length){const n=ms.findIndex(q=>cm.indexFromPos(q.from)>=at);go(n<0?0:n)}};
  const replAll=()=>{if(cm.getOption('readOnly')||!ms.length)return;const r=rx();if(!r)return;const w=bar.querySelector('.cfw').value,nr=new RegExp(r.source,r.flags.replace('g',''));const n=ms.length;
    cm.operation(()=>{for(let i=ms.length-1;i>=0;i--){const p=ms[i];cm.replaceRange(cm.getRange(p.from,p.to).replace(nr,w),p.from,p.to,'+find')}});run();
    toast(`Replaced ${n} match${n===1?'':'es'}`,'ok',1800)};
  function close(){if(!bar)return;clear();bar.remove();bar=null;ms=[];cm.focus()}
  function open(withRep){const ro=cm.getOption('readOnly'),fresh=!bar;rep=withRep&&!ro;
    if(!bar){bar=document.createElement('div');bar.className='cmfind';
      bar.innerHTML=`<div class="cfrow"><span class="cft" title="Replace (Ctrl+H)">${ic('chev',12)}</span><input class="cfq" placeholder="Find" spellcheck="false">
        <button class="cfb cfc" title="Match case">Aa</button><button class="cfb cfr" title="Regular expression">.*</button><span class="cfn"></span>
        <button class="cfb cfp" title="Previous (Shift+Enter)">↑</button><button class="cfb cfx" title="Next (Enter)">↓</button><button class="cfb cfz" title="Close (Esc)">${ic('x',12)}</button></div>
        <div class="cfrow cfrep"><span class="cft0"></span><input class="cfw" placeholder="Replace" spellcheck="false"><button class="cfb cf1" title="Replace this one (Enter)">Replace</button><button class="cfb cfa" title="Replace all (Ctrl+Alt+Enter)">All</button></div>`;
      cm.getWrapperElement().appendChild(bar);
      const q=bar.querySelector('.cfq'),w=bar.querySelector('.cfw');
      q.oninput=()=>{clearTimeout(tm);tm=setTimeout(()=>run(),ms.length>2000?200:60)};
      q.onkeydown=e=>{if(e.key==='Enter'){e.preventDefault();step(e.shiftKey?-1:1)}else if(e.key==='Escape'){e.preventDefault();close()}
        else if((e.ctrlKey||e.metaKey)&&(e.key==='f'||e.key==='h')){e.preventDefault();open(e.key==='h')}};
      w.onkeydown=e=>{if(e.key==='Enter'){e.preventDefault();(e.ctrlKey&&e.altKey?replAll:replOne)()}else if(e.key==='Escape'){e.preventDefault();close()}
        else if((e.ctrlKey||e.metaKey)&&e.key==='f'){e.preventDefault();open(false)}};
      bar.querySelector('.cfx').onclick=()=>step(1);bar.querySelector('.cfp').onclick=()=>step(-1);bar.querySelector('.cfz').onclick=close;
      bar.querySelectorAll('.cfc,.cfr').forEach(b=>b.onclick=()=>{b.classList.toggle('on');run();q.focus()});
      bar.querySelector('.cft').onclick=()=>open(!bar.classList.contains('rep'));
      bar.querySelector('.cf1').onclick=replOne;bar.querySelector('.cfa').onclick=replAll}
    bar.classList.toggle('rep',rep);bar.querySelector('.cft').style.visibility=ro?'hidden':'';
    const q=bar.querySelector('.cfq'),sel=cm.getSelection();if(fresh&&sel&&!sel.includes('\n')&&sel.length<200)q.value=sel;   // only when opening: keeps a regex typed earlier
    run();if(rep&&q.value)bar.querySelector('.cfw').focus();else{q.focus();q.select()}}
  cm.on('changes',(_,ch)=>{if(bar&&!ch.every(c=>c.origin==='+find')){clearTimeout(tm);tm=setTimeout(()=>{if(bar){const c=cur;run(false);if(c>=0&&ms.length)go(Math.min(c,ms.length-1),false,false)}},150)}});
  cm.addKeyMap({'Ctrl-F':()=>open(false),'Cmd-F':()=>open(false),'Ctrl-H':()=>open(true),'Cmd-Alt-F':()=>open(true),
    'F3':()=>step(1),'Shift-F3':()=>step(-1),'Ctrl-G':()=>step(1),'Cmd-G':()=>step(1),'Shift-Ctrl-G':()=>step(-1),'Shift-Cmd-G':()=>step(-1),
    'Esc':c=>{if(bar)close();else return CodeMirror.Pass}})}
function cmSelSame(cm){let marks=[],t=null;   // other places with the same text as the selection get a soft highlight
  const clear=()=>{marks.forEach(m=>m.clear());marks=[]};
  const run=()=>{clear();if(cm.listSelections().length!==1)return;const q=cm.getSelection();
    if(q.length<2||q.length>200||q.includes('\n')||!q.trim())return;
    const from=cm.getCursor('from'),lc=cm.lineCount();let n=0;
    cm.operation(()=>{for(let l=0;l<lc&&n<500;l++){const tx=cm.getLine(l);let i=tx.indexOf(q);
      while(i>=0&&n<500){if(!(l===from.line&&i===from.ch))marks.push(cm.markText({line:l,ch:i},{line:l,ch:i+q.length},{className:'cm-selsame'}));n++;i=tx.indexOf(q,i+q.length)}}})};
  cm.on('cursorActivity',()=>{clearTimeout(t);t=setTimeout(run,120)})}
if(window.CodeMirror){CodeMirror.defineInitHook(cmFind);CodeMirror.defineInitHook(cmSelSame)}
function cmLoad(mode){if(!mode||!window.CodeMirror)return Promise.resolve(null);if(cmLoaded[mode])return Promise.resolve(mode);
  const add=src=>new Promise((res,rej)=>{const e=document.createElement('script');e.src=CM_BASE+src;e.onload=res;e.onerror=rej;document.head.appendChild(e)});
  return (CM_DEPS[mode]||[]).reduce((p,d)=>p.then(()=>add(d)),Promise.resolve()).then(()=>add(`mode/${mode}/${mode}.min.js`))
    .then(()=>{cmLoaded[mode]=true;return mode}).catch(()=>null)}
function edDirty(){return !!(FB.ed&&FB.ed.cm&&FB.ed.cm.getValue()!==FB.ed.orig)}
async function edLeave(){return !edDirty()||await new Promise(res=>{
  const bar=document.createElement('div');bar.className='note warn';bar.style.margin='10px 0';
  bar.innerHTML=`You have <b>unsaved changes</b>. Leave and lose them?<span style="float:right;display:flex;gap:6px"><button class="btn ghost sm" id="lvno">Keep editing</button><button class="btn danger sm" id="lvyes">Discard</button></span>`;
  const host=$('#edwrap');if(!host){res(true);return}host.before(bar);$('#lvno').focus();
  $('#lvno').onclick=()=>{bar.remove();res(false)};$('#lvyes').onclick=()=>{bar.remove();res(true)}})}
function fbEdit(full,it,line){const dir=full.replace(/\/[^\/]*$/,'')||'/';
  FB.ed={path:full,name:it.name,dir,cm:null,orig:'',sha:'',writable:'no',line:line||0};
  modal(`<h3><span class="bigic" style="width:36px;height:36px;border-radius:11px">${ic('edit',18)}</span> <span style="min-width:0;overflow:hidden;text-overflow:ellipsis;white-space:nowrap">Edit <code>${esc(full)}</code></span> <span class="dim" style="font-weight:500">· ${esc(FB.server)}</span></h3>
   <div class="row" style="gap:8px;margin-top:4px;flex-wrap:wrap"><button class="btn sm" id="edback">${ic('back',13)} Files</button>
     <span id="ednote" class="dim small grow"></span>
     <label class="toggle" title="Before saving, copy the current file to ${esc(it.name)}.bak.<date> next to it"><input type="checkbox" id="edbak" checked><span></span>Keep backup</label>
     <button class="btn sm hidden" id="edval" title="Check the text in the editor with docker compose config (nothing is saved)">${ic('check',12)} Validate</button>
     <button class="btn sm hidden" id="edapply" title="Run docker compose up -d with this file (asks first)">${ic('play',12)} Apply compose</button>
     <button class="btn sm" id="edreload" title="Load the file again from the server">${ic('restart',13)} Reload</button>
     <button class="btn sm primary" id="edreview" disabled>${ic('check',13)} Review &amp; save</button></div>
   <div id="edwrap" style="margin-top:10px"><div class="sk" style="height:62vh;border-radius:12px"></div></div>
   <div id="edrev" class="hidden" style="margin-top:10px"></div>
   <div class="row end" style="margin-top:10px"><button class="btn ghost" id="mno">Close</button></div>`,'xl');
  $('#mno').onclick=async()=>{if(await edLeave()){FB.ed=null;closeModal()}};
  $('#edback').onclick=async()=>{if(await edLeave()){FB.ed=null;openFiles(FB.server,dir)}};
  $('#edreload').onclick=async()=>{if(await edLeave())edLoad()};
  $('#edreview').onclick=()=>edReview();
  $('#edapply').onclick=async()=>{if(edDirty()){toast('Save your changes first, then apply them','info');return}composePanel()};
  $('#edval').onclick=e=>busy(e.currentTarget,async()=>{const r=await edValidate();if(!r)return;
    if(r.valid)toast(`${ic('check',13)} The compose file is valid${edDirty()?' (not saved yet)':''}`,'ok');else edShowErr(r.output)});
  edLoad()}
function isCompose(name,content){return /(^|[-_.])compose[^\/]*\.ya?ml$/i.test(name)||(/\.ya?ml$/i.test(name)&&/^services:\s*$/m.test(content||''))}
async function composePanel(){const E=FB.ed;if(!E)return;const server=FB.server;
  const r=$('#edrev');$('#edwrap').classList.add('hidden');r.classList.remove('hidden');
  r.innerHTML=`<div class="mut" style="padding:20px 0;text-align:center"><span class="spin"></span> Looking for the compose project of this file…</div>`;
  let t;try{t=await api('/api/fcompose',{server,path:E.path,op:'info'})}catch(e){r.innerHTML=`<div class="note bad">${esc(e.message)}</div>`;return}
  if(FB.ed!==E)return;
  r.innerHTML=`<div class="note ${t.project?'good':'warn'}">${t.project?`This file belongs to compose project <b>${esc(t.project)}</b> (${t.containers.length} container${t.containers.length==1?'':'s'}: ${t.containers.map(esc).join(', ')}).
      ${t.files.length>1?`It was started with ${t.files.length} files; all of them are used.`:''}`:`No container was started from this file yet, so <b>up -d</b> starts a new project in <code>${esc(t.workdir)}</code>.`}</div>
    <div class="mut small" style="margin:8px 0 4px">Command</div><pre class="term chrome" style="white-space:pre-wrap">${esc(t.cmd)} up -d</pre>
    <div id="cpout"></div>
    <div class="row end" style="margin-top:8px;gap:8px;flex-wrap:wrap"><button class="btn ghost" id="cpback">${ic('back',14)} Back to editor</button>
      <button class="btn" id="cpcheck">${ic('check',14)} Check file</button>
      <button class="btn" id="cppull" title="Pull newer images, then up -d">${ic('download',14)} Pull &amp; apply</button>
      <button class="btn primary" id="cpup">${ic('play',13)} Apply (up -d)</button></div>`;
  const out=(ok,title,txt)=>{$('#cpout').innerHTML=`<div class="note ${ok?'good':'bad'}" style="margin-top:8px">${title}</div>${txt?`<pre class="term chrome" style="max-height:40vh;overflow:auto;white-space:pre-wrap">${esc(txt)}</pre>`:''}`};
  $('#cpback').onclick=()=>{r.classList.add('hidden');$('#edwrap').classList.remove('hidden');E.cm.refresh();E.cm.focus()};
  $('#cpcheck').onclick=e=>busy(e.currentTarget,async()=>{try{const j=await api('/api/fcompose',{server,path:E.path,op:'check'});
      out(j.valid,j.valid?`${ic('check',14)} The compose file is valid.`:`${ic('alert',14)} The compose file has errors:`,j.valid?'':j.output)}catch(er){out(false,esc(er.message))}});
  const go=op=>async e=>{
    if(!await confirm2(`Run <b>docker compose ${op==='pull'?'pull + ':''}up -d</b> on <b>${esc(server)}</b>?<br><span class="mut small">${op==='pull'?'Newer images are pulled first. ':''}Containers whose settings or image changed are recreated; the others keep running. The file is checked first and nothing runs if it has errors.</span>`,op==='pull'?'Pull & apply':'Apply'))return;
    await busy(e.currentTarget,async()=>{try{const j=await api('/api/fcompose',{server,path:E.path,op});
      out(j.rc===0,j.rc===0?`${ic('check',14)} Applied. Current state:`:`${ic('alert',14)} docker compose failed (exit ${j.rc}):`,j.output);
      if(j.rc===0){toast(`Applied <b>${esc(E.name)}</b> on <b>${esc(server)}</b>`,'ok');if(S.view==='list'&&S.fserver===server)scan(server)}}
    catch(er){out(false,esc(er.message))}})};
  $('#cpup').onclick=go('up');$('#cppull').onclick=go('pull')}
async function edLoad(){const E=FB.ed;if(!E)return;$('#edrev').classList.add('hidden');const w=$('#edwrap');w.classList.remove('hidden');
  w.innerHTML='<div class="sk" style="height:62vh;border-radius:12px"></div>';$('#edreview').disabled=true;
  let j;try{j=await api('/api/fread',{server:FB.server,path:E.path})}catch(e){w.innerHTML=`<div class="note bad">${esc(e.message)}</div>`;return}
  if(FB.ed!==E)return;
  E.orig=j.content;E.sha=j.sha;E.writable=j.writable;E.path=j.path||E.path;E.compose=isCompose(E.name,j.content);$('#edapply').classList.toggle('hidden',!E.compose);$('#edval').classList.toggle('hidden',!E.compose);
  const mode=await cmLoad(cmMode(E.name,E.path));
  const ro=j.writable==='no';
  const note=()=>{$('#ednote').innerHTML=[edDirty()&&'<b style="color:var(--warn)">● unsaved changes</b>',j.sudo&&`${ic('lock',12)} read with sudo`,
    ro?'<b>read-only</b>: you have no permission to save this file':j.writable==='sudo'&&'saves with sudo',
    '<kbd>Ctrl</kbd> <kbd>F</kbd> find',!ro&&'<kbd>Ctrl</kbd> <kbd>S</kbd> to review'].filter(Boolean).join(' · ')};
  w.innerHTML='';
  if(window.CodeMirror){E.cm=CodeMirror(w,{value:j.content,mode:mode||null,theme:'material-darker',lineNumbers:true,readOnly:ro,indentUnit:2,tabSize:4,
      lineSeparator:j.content.includes('\r\n')?'\r\n':null,extraKeys:{'Ctrl-S':()=>edReview(),'Cmd-S':()=>edReview()}});
    E.cm.on('change',()=>{$('#edreview').disabled=ro||!edDirty();note()});setTimeout(()=>{E.cm&&E.cm.refresh();E.cm&&E.cm.focus()},30)
    if(E.line>0){const L=E.line-1;setTimeout(()=>{if(!E.cm)return;E.cm.setCursor({line:L,ch:0});E.cm.addLineClass(L,'background','cm-goto');E.cm.scrollIntoView({line:L,ch:0},200)},60)}}
  else{const ta=document.createElement('textarea');ta.spellcheck=false;ta.value=j.content;ta.readOnly=ro;ta.style.cssText='width:100%;height:62vh;font:12.5px/1.6 var(--mono)';w.appendChild(ta);
    E.cm={getValue:()=>ta.value,refresh(){},focus:()=>ta.focus()};ta.oninput=()=>{$('#edreview').disabled=ro||!edDirty();note()};
    ta.onkeydown=e=>{if((e.ctrlKey||e.metaKey)&&e.key==='s'){e.preventDefault();edReview()}}}
  note()}
// compose files: check the editor's text before it is saved
async function edValidate(){const E=FB.ed;if(!E||!E.cm)return null;try{return await api('/api/fcompose',{server:FB.server,path:E.path,op:'check',content:E.cm.getValue()})}catch(er){toast(esc(er.message),'bad');return null}}
function edShowErr(txt){const old=$('#edcperr');if(old)old.remove();const n=document.createElement('div');n.id='edcperr';n.className='note bad';n.style.margin='8px 0';
  n.innerHTML=`${ic('alert',14)} <b>docker compose finds errors in this file:</b><pre class="term chrome" style="white-space:pre-wrap;margin:6px 0 0;max-height:160px;overflow:auto">${esc(txt||'')}</pre>`;const w=$('#edwrap');if(w)w.before(n);setTimeout(()=>n.isConnected&&n.remove(),30000)}
async function edReview(){const E=FB.ed;if(!E||!E.cm||E.writable==='no')return;const content=E.cm.getValue();
  if(content===E.orig){toast('No changes to save','info',2000);return}
  let j;try{j=await api('/api/fdiff',{orig:E.orig,content,name:E.name})}catch(e){toast(esc(e.message),'bad');return}
  const r=$('#edrev');$('#edwrap').classList.add('hidden');r.classList.remove('hidden');const bak=$('#edbak').checked;
  r.innerHTML=`<div class="mut small" style="font-weight:600;letter-spacing:1px">CHANGES</div><pre class="term chrome diff">${diffHtml(j.diff)}</pre>
    <div class="note ${bak?'good':'warn'}" style="margin-top:8px">${bak?`A backup of the current file is saved next to it as <code>${esc(E.name)}.bak.&lt;date&gt;</code>.`:'<b>No backup</b> will be made (the "Keep backup" switch is off).'}${E.writable==='sudo'?' The file is saved with sudo; its owner and permissions stay the same.':' Its owner and permissions stay the same.'}</div>
    ${E.compose?'<div id="edcpv" class="note" style="margin-top:8px"><span class="spin" style="width:10px;height:10px"></span> checking the compose file…</div>':''}
    <div class="row end" style="margin-top:8px"><button class="btn ghost" id="edback2">${ic('back',14)} Back to editor</button><button class="btn primary" id="edsave">${ic('check',15)} Save to server</button></div>`;
  if(E.compose)edValidate().then(v=>{const n=$('#edcpv');if(!n)return;if(!v){n.remove();return}
    n.className='note '+(v.valid?'good':'bad');n.innerHTML=v.valid?`${ic('check',14)} Valid compose file — safe to save and apply.`
      :`${ic('alert',14)} <b>docker compose finds errors</b> — you can still save, but <i>Apply</i> will refuse to run:<pre class="term chrome" style="white-space:pre-wrap;margin:6px 0 0;max-height:160px;overflow:auto">${esc(v.output)}</pre>`;
    if(!v.valid)$('#edsave').classList.replace('primary','danger')});
  $('#edback2').onclick=()=>{r.classList.add('hidden');$('#edwrap').classList.remove('hidden');E.cm.refresh();E.cm.focus()};
  $('#edsave').onclick=e=>edSave(e.currentTarget,content)}
async function edSave(btn,content){const E=FB.ed;if(!E)return;
  await busy(btn,async()=>{try{const j=await api('/api/fwrite',{server:FB.server,path:E.path,content,sha:E.sha,backup:$('#edbak').checked});
      E.orig=content;E.sha=j.sha;toast(`Saved <b>${esc(E.name)}</b>`,'ok');$('#edreview').disabled=true;$('#ednote').innerHTML='';
      $('#edrev').innerHTML=`<div class="note good">${ic('check',15)} <b>Saved</b> <code>${esc(FB.server)}:${esc(E.path)}</code>${j.sudo?' <span class="mut">(with sudo)</span>':''}
        ${j.backup?`<br><span class="mut small">Backup: <code>${esc(j.backup)}</code></span>`:''}</div>
        <div class="row" style="margin-top:8px;gap:8px">${E.compose?`<button class="btn primary" id="edapply2">${ic('play',13)} Apply with docker compose</button>`:''}<button class="btn ${E.compose?'':'primary'}" id="edmore">${ic('edit',14)} Continue editing</button><button class="btn ghost" id="edfiles">${ic('back',14)} Back to files</button></div>`;
      if(E.compose)$('#edapply2').onclick=()=>composePanel();
      $('#edmore').onclick=()=>{$('#edrev').classList.add('hidden');$('#edwrap').classList.remove('hidden');$('#edreview').disabled=true;E.cm.refresh();E.cm.focus();$('#ednote').innerHTML=''};
      $('#edfiles').onclick=()=>{FB.ed=null;openFiles(FB.server,E.dir)}}
    catch(e){$('#edrev').insertAdjacentHTML('afterbegin',`<div class="note bad" style="margin-bottom:8px">${esc(e.message)}</div>`)}})}
// live stats
async function fetchStats(servers){
  await Promise.all(servers.map(async s=>{try{const j=await raw('/api/stats',{server:s});if(j.ok)for(const[n,v] of Object.entries(j.stats))S.stats[s+'/'+n]=v}catch(e){}}));
}
function liveServers(){return S.fserver?[S.fserver]:[...new Set(S.containers.map(c=>c.server))]}
async function scanQuiet(server){   // live mode: pick up containers that started, stopped or restarted, without the spinner
  try{const j=await api('/api/scan',{server});if(!S.liveTimer||S.fserver!==server)return;mergeFleet(j.servers);S.containers=j.containers;
    const ks=new Set(S.containers.map(c=>c.server+'/'+c.name));[...S.picked].forEach(k=>ks.has(k)||S.picked.delete(k));renderLHead();
    if(S.sel&&S.sel.kind!=='pm2'){const c=S.containers.find(c=>c.server===S.sel.server&&c.name===S.sel.name);if(c){S.sel=c;renderHead()}}}catch(_){}}
async function liveTick(){if(S.mode==='pm2')return pm2Scan(true);S.liveN=(S.liveN||0)+1;
  await Promise.all([fetchStats(liveServers()),S.fserver&&S.liveN%2===0?scanQuiet(S.fserver):null]);if(S.view==='list'&&S.liveTimer){renderRows(true);updGauges()}}
function startLive(){stopLive();S.liveTimer=setInterval(liveTick,5000);renderRows();liveTick()}
function stopLive(){clearInterval(S.liveTimer);S.liveTimer=null}
$('#flive').checked=(()=>{try{return localStorage.getItem('kubeock.live')!=='0'}catch(_){return true}})();
$('#flive').onchange=e=>{try{localStorage.setItem('kubeock.live',e.target.checked?'1':'0')}catch(_){}if(e.target.checked){startLive();toast('Live stats on — refreshing every 5s','info',2500)}else{stopLive();renderRows()}};

