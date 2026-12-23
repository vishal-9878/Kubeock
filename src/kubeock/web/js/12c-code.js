// ---------- Code: a VS Code-like editor for a folder on a server ----------
// file tree, several files open in tabs, Ctrl+P quick open, Ctrl+Shift+F search in the folder, Ctrl+S save
// (with the same sha check and backup as the file editor), Ctrl+F / Ctrl+H find and replace inside a file.
const CE={server:null,root:null,tabs:[],cur:null,dirs:{},open:new Set(),side:'files',hits:null};
CE.bak=(()=>{try{return localStorage.getItem('kubeock.cebak')!=='0'}catch(_){return true}})();
const ceKey=()=>'kubeock.code.'+CE.server;
function ceDirty(t){return !!(t&&t.cm&&t.cm.getValue()!==t.orig)}
async function openCode(server,root){
  if(CE.server&&CE.server!==server&&$('#codev')&&!await ceCloseAll())return;
  CE.server=server;CE.root=(root||'').replace(/\/+$/,'')||'/';CE.dirs={};CE.open=new Set([CE.root]);CE.hits=null;
  try{localStorage.setItem(ceKey(),CE.root)}catch(_){}
  let v=$('#codev');if(!v){v=document.createElement('div');v.id='codev';document.body.appendChild(v)}
  v.innerHTML=`<div class="cehead"><span class="cetitle">${ic('edit',15)} Code</span><span class="dim small">${esc(server)}</span>
      <input id="ceroot" class="mono" value="${esc(CE.root)}" spellcheck="false" title="Folder (Enter to open another one)">
      <span class="grow"></span>
      <button class="btn ghost sm" id="ceqo" title="Open a file by name">${ic('search',13)} Go to file <kbd>Ctrl P</kbd></button>
      <button class="btn ghost sm" id="cesr" title="Search text in every file of the folder">${ic('search',13)} Search <kbd>Ctrl ⇧ F</kbd></button>
      <button class="btn ghost sm" id="ceterm" title="Terminal on this server">${ic('term',13)} Terminal</button>
      <button class="btn ghost sm" id="cex" title="Close the editor">${ic('x',14)}</button></div>
    <div class="cebody"><div class="ceside"><div class="cesb"><button data-cs="files" class="on">Explorer</button><button data-cs="search">Search</button><button data-cs="git">Git</button></div><div id="cepane"></div></div>
      <div class="cemain"><div id="cetabs" class="cetabs"></div><div id="ceed" class="ceed"></div>
        <div class="cestat"><span id="cest1" class="grow"></span><label class="small" title="Keep a copy of the old file next to it (name.bak.date) when saving"><input type="checkbox" id="cebak" ${CE.bak?'checked':''}> backup on save</label><span id="cest2" class="dim small"></span></div></div></div>`;
  v.classList.remove('hidden');
  $('#cex').onclick=()=>ceCloseAll();$('#ceqo').onclick=ceQuick;$('#cesr').onclick=()=>ceSide('search');
  $('#ceterm').onclick=()=>openTerm(server);
  $('#cebak').onchange=e=>{CE.bak=e.target.checked;try{localStorage.setItem('kubeock.cebak',CE.bak?'1':'0')}catch(_){}};
  $('#ceroot').onkeydown=e=>{if(e.key==='Enter'){const p=e.target.value.trim();if(p)openCode(server,p)}};
  $$('.cesb [data-cs]').forEach(b=>b.onclick=()=>ceSide(b.dataset.cs));
  ceSide('files');ceTabs();ceShow()}
// ---- explorer ----
async function ceLs(p){if(CE.dirs[p])return CE.dirs[p];const j=await api('/api/ls',{server:CE.server,path:p});
  if(j.kind!=='dir')throw new Error(p+' is not a folder');CE.dirs[p]=j.items;return j.items}
function ceSide(s){CE.side=s;$$('.cesb [data-cs]').forEach(b=>b.classList.toggle('on',b.dataset.cs===s));
  if(s==='files')ceTree();else if(s==='git')ceGit();else ceSearchPane()}
// ---- git: branch, changed files, diff (read-only) ----
async function ceGit(){const el=$('#cepane');if(!el)return;el.innerHTML='<div class="dim small" style="padding:10px"><span class="spin"></span> git status…</div>';
  let j;try{j=await api('/api/fgit',{server:CE.server,path:CE.root})}catch(e){el.innerHTML=`<div class="err small" style="padding:10px">${esc(e.message)}</div>`;return}
  if(CE.side!=='git')return;
  if(!j.repo){el.innerHTML='<div class="dim small" style="padding:10px">This folder is not inside a git repository.</div>';return}
  const lab={M:'modified',A:'added',D:'deleted',R:'renamed','??':'new',U:'conflict'};
  el.innerHTML=`<div class="cegit"><div class="row" style="gap:6px;padding:8px"><b>${ic('layers',13)} ${esc(j.branch||'?')}</b><span class="dim small grow">${j.files.length} changed</span><button class="btn ghost sm" id="cegr" title="Refresh">${ic('restart',12)}</button></div>
    ${j.files.map(f=>{const k=f.st.trim()[0]==='?'?'??':f.st.trim()[0];return `<div class="cegf" data-gf="${esc(f.path)}" title="${esc(f.path)} — ${lab[k]||f.st}"><span class="cegs g${esc(k==='??'?'N':k)}">${esc(k==='??'?'U':k)}</span><span class="cen">${esc(f.path.split('/').pop())}</span><span class="dim small mono cegd">${esc(f.path.replace(/\/?[^\/]*$/,''))}</span></div>`}).join('')||'<div class="dim small" style="padding:4px 10px">No changes</div>'}
    <div class="dim small" style="padding:8px 10px">Read-only: commit and push from the terminal.</div></div>`;
  $('#cegr').onclick=ceGit;
  el.onclick=async e=>{const r=e.target.closest('[data-gf]');if(!r)return;const f=r.dataset.gf;
    let d;try{d=await api('/api/fgit',{server:CE.server,path:CE.root,op:'diff',file:f})}catch(er){return toast(esc(er.message),'bad')}
    const full=d.root.replace(/\/$/,'')+'/'+f;
    dlg2(`<h3>${ic('layers',18)} ${esc(f)} <span class="dim small">diff against the last commit</span></h3><pre class="term chrome diff" style="max-height:62vh;overflow:auto">${d.diff?diffHtml(d.diff):'<span class="dim">No text changes (binary or only the mode changed)</span>'}</pre>
      <div class="row end" style="margin-top:8px"><button class="btn ghost" id="d2no">Close</button><button class="btn primary" id="cegopen">${ic('edit',13)} Open file</button></div>`);
    $('#d2no').onclick=closeDlg2;$('#cegopen').onclick=()=>{closeDlg2();ceOpen(full)}}}
async function ceTree(){const el=$('#cepane');if(!el||CE.side!=='files')return;
  if(!CE.dirs[CE.root]){el.innerHTML='<div class="dim small" style="padding:10px"><span class="spin"></span> loading…</div>';
    try{await ceLs(CE.root)}catch(e){el.innerHTML=`<div class="err small" style="padding:10px">${esc(e.message)}</div>`;return}}
  const row=(p,it,d)=>{const full=(p==='/'?'':p)+'/'+it.name,dir=it.type==='dir'||it.type==='link'&&CE.dirs[full],op=CE.open.has(full);
    let h=`<div class="cer${CE.cur===full?' on':''}" data-cep="${esc(full)}" data-cet="${dir?'d':'f'}" style="padding-left:${8+d*14}px" title="${esc(full)}">
      <span class="cech">${dir?(op?'▾':'▸'):''}</span>${ic(dir?'folder':'file',13)}<span class="cen">${esc(it.name)}</span>${CE.tabs.some(t=>t.path===full&&ceDirty(t))?'<i class="cedot"></i>':''}</div>`;
    if(dir&&op)h+=CE.dirs[full]?CE.dirs[full].map(x=>row(full,x,d+1)).join('')||`<div class="dim small" style="padding:2px 0 2px ${30+d*14}px">empty</div>`
      :`<div class="dim small" style="padding:2px 0 2px ${30+d*14}px"><span class="spin" style="width:9px;height:9px"></span></div>`;
    return h};
  el.innerHTML=`<div class="cetree">${(CE.dirs[CE.root]||[]).map(it=>row(CE.root,it,0)).join('')||'<div class="dim small" style="padding:10px">Empty folder</div>'}</div>`;
  el.onclick=async e=>{const r=e.target.closest('[data-cep]');if(!r)return;const p=r.dataset.cep;
    if(r.dataset.cet==='d'){if(CE.open.has(p))CE.open.delete(p);else{CE.open.add(p);if(!CE.dirs[p]){ceTree();try{await ceLs(p)}catch(er){toast(esc(er.message),'bad');CE.open.delete(p)}}}ceTree()}
    else ceOpen(p)}}
// ---- tabs ----
async function ceOpen(path,line){let t=CE.tabs.find(x=>x.path===path);
  if(!t){t={path,name:path.split('/').pop(),cm:null,orig:'',sha:'',loading:true};CE.tabs.push(t);CE.cur=path;ceTabs();ceShow();
    let j;try{j=await api('/api/fread',{server:CE.server,path})}catch(e){CE.tabs=CE.tabs.filter(x=>x!==t);if(CE.cur===path)CE.cur=CE.tabs.length?CE.tabs[CE.tabs.length-1].path:null;ceTabs();ceShow();toast(esc(e.message),'bad');return}
    Object.assign(t,{orig:j.content,sha:j.sha,writable:j.writable,sudo:j.sudo,loading:false,crlf:j.content.includes('\r\n')});
    const box=document.createElement('div');box.className='cecm';t.box=box;$('#ceed').appendChild(box);
    const mode=await cmLoad(cmMode(t.name,path));t.mode=mode;
    if(window.CodeMirror){t.cm=CodeMirror(box,{value:j.content,mode:mode||null,theme:'material-darker',lineNumbers:true,readOnly:j.writable==='no',indentUnit:2,tabSize:4,
        lineSeparator:t.crlf?'\r\n':null});
      t.cm.on('change',()=>{ceTabs();ceStat()});t.cm.on('cursorActivity',()=>ceStat())}
    else{const ta=document.createElement('textarea');ta.value=j.content;ta.readOnly=j.writable==='no';ta.className='mono';box.appendChild(ta);
      t.cm={getValue:()=>ta.value,setValue:v=>{ta.value=v},refresh(){},focus:()=>ta.focus(),getCursor:()=>({line:0,ch:0}),setCursor(){},scrollIntoView(){}};ta.oninput=()=>{ceTabs();ceStat()}}}
  CE.cur=path;ceTabs();ceShow();
  if(line>0&&t.cm&&t.cm.addLineClass){const L=line-1;setTimeout(()=>{t.cm.setCursor({line:L,ch:0});t.cm.scrollIntoView({line:L,ch:0},200);t.cm.focus()},30)}}
function ceTabs(){const el=$('#cetabs');if(!el)return;
  el.innerHTML=CE.tabs.map(t=>`<a class="cetab${t.path===CE.cur?' on':''}" data-ctab="${esc(t.path)}" title="${esc(t.path)}">${ic('file',12)}<span>${esc(t.name)}</span>${ceDirty(t)?'<i class="cedot"></i>':''}<span class="tx" data-cclose="${esc(t.path)}">${ic('x',11)}</span></a>`).join('');
  el.onclick=e=>{const c=e.target.closest('[data-cclose]');if(c){e.stopPropagation();return ceClose(c.dataset.cclose)}const a=e.target.closest('[data-ctab]');if(a){CE.cur=a.dataset.ctab;ceTabs();ceShow()}};
  el.onauxclick=e=>{const a=e.target.closest('[data-ctab]');if(a&&e.button===1){e.preventDefault();ceClose(a.dataset.ctab)}};
  if(CE.side==='files'&&$('#cepane'))$$('#cepane .cer').forEach(r=>r.classList.toggle('on',r.dataset.cep===CE.cur))}
function ceShow(){const ed=$('#ceed');if(!ed)return;const t=CE.tabs.find(x=>x.path===CE.cur);
  CE.tabs.forEach(x=>x.box&&x.box.classList.toggle('on',x===t));
  let e=$('#ceempty');if(!t){if(!e){e=document.createElement('div');e.id='ceempty';e.className='ceempty';ed.appendChild(e)}
    e.innerHTML=`<div>${ic('edit',34)}</div><b>Open a file from the left</b><div class="dim small">Ctrl+P go to file · Ctrl+Shift+F search in the folder · Ctrl+S save · Ctrl+F / Ctrl+H find and replace</div>`;e.classList.remove('hidden')}
  else{if(e)e.classList.add('hidden');if(t.loading){ceStat();return}setTimeout(()=>{t.cm.refresh();t.cm.focus()},10)}
  ceStat()}
function ceStat(){const t=CE.tabs.find(x=>x.path===CE.cur),a=$('#cest1'),b=$('#cest2');if(!a)return;
  if(!t){a.textContent='';b.textContent='';return}
  a.innerHTML=`<span class="mono">${esc(t.path)}</span>${t.loading?' · <span class="spin" style="width:9px;height:9px"></span>':''}${ceDirty(t)?' · <b style="color:var(--warn)">● unsaved</b>':''}${t.writable==='no'?' · <b>read-only</b>':t.writable==='sudo'?` · ${ic('lock',11)} saves with sudo`:''}`;
  const c=t.cm&&t.cm.getCursor?t.cm.getCursor():{line:0,ch:0};b.textContent=`Ln ${c.line+1}, Col ${c.ch+1} · ${t.mode||'plain text'}${t.crlf?' · CRLF':''}`}
async function ceClose(path){const t=CE.tabs.find(x=>x.path===path);if(!t)return true;
  if(ceDirty(t)&&!await confirmBox(`<b>${esc(t.name)}</b> has unsaved changes. Close it and lose them?`,'Close without saving',true))return false;
  t.box&&t.box.remove();CE.tabs=CE.tabs.filter(x=>x!==t);if(CE.cur===path)CE.cur=CE.tabs.length?CE.tabs[CE.tabs.length-1].path:null;ceTabs();ceShow();return true}
async function ceCloseAll(){const d=CE.tabs.filter(ceDirty);
  if(d.length&&!await confirmBox(`${d.length} file${d.length>1?'s have':' has'} unsaved changes (${d.map(t=>'<b>'+esc(t.name)+'</b>').join(', ')}). Close the editor and lose them?`,'Close without saving',true))return false;
  CE.tabs=[];CE.cur=null;CE.server=null;const v=$('#codev');if(v)v.remove();return true}
async function ceSave(t){t=t||CE.tabs.find(x=>x.path===CE.cur);if(!t||!t.cm||t.writable==='no')return;const content=t.cm.getValue();
  if(content===t.orig){toast('No changes to save','info',1500);return}
  try{const j=await api('/api/fwrite',{server:CE.server,path:t.path,content,sha:t.sha,backup:CE.bak});t.orig=content;t.sha=j.sha;
    toast(`Saved <b>${esc(t.name)}</b>${j.sudo?' (with sudo)':''}${j.backup?`<br><span class="small dim">backup: ${esc(j.backup)}</span>`:''}`,'ok');ceTabs();ceStat()}
  catch(e){toast(esc(e.message),'bad',8000)}}
// ---- Ctrl+P: open a file by name (files already listed first, then a search on the server) ----
function ceQuick(){if(!CE.server)return;let w=$('#ceqp');if(w){w.remove();return}
  w=document.createElement('div');w.id='ceqp';w.className='ceqp';$('#codev').appendChild(w);
  w.innerHTML=`<input id="ceqi" placeholder="File name — e.g. nginx.conf, *.yaml" autocomplete="off" spellcheck="false"><div id="ceql" class="ceql"></div>`;
  const q=$('#ceqi'),l=$('#ceql');let seq=0,items=[],sel=0;
  const known=()=>Object.entries(CE.dirs).flatMap(([d,a])=>a.filter(x=>x.type==='file').map(x=>(d==='/'?'':d)+'/'+x.name));
  const draw=()=>{l.innerHTML=items.slice(0,60).map((p,i)=>`<div class="ceqo${i===sel?' on':''}" data-qp="${esc(p)}"><b>${esc(p.split('/').pop())}</b><span class="dim small mono">${esc(p.slice(0,p.lastIndexOf('/'))||'/')}</span></div>`).join('')
    ||`<div class="dim small" style="padding:10px">${q.value.trim()?'searching…':'Type a file name'}</div>`};
  const run=async()=>{const v=q.value.trim().toLowerCase(),my=++seq;sel=0;
    const rec=CE.tabs.map(t=>t.path);items=[...new Set([...rec,...known()])].filter(p=>!v||p.split('/').pop().toLowerCase().includes(v.replace(/\*/g,'')));draw();
    if(v.length<2)return;await new Promise(r=>setTimeout(r,250));if(my!==seq)return;
    try{const j=await api('/api/fsearch',{server:CE.server,path:CE.root,q:v});if(my!==seq)return;
      items=[...new Set([...items,...j.items.filter(x=>x.type==='file').map(x=>x.path)])];draw()}catch(e){if(my===seq&&!items.length)l.innerHTML=`<div class="err small" style="padding:10px">${esc(e.message)}</div>`}};
  q.oninput=run;run();q.focus();
  q.onkeydown=e=>{if(e.key==='Escape')w.remove();if(e.key==='ArrowDown'||e.key==='ArrowUp'){e.preventDefault();sel=Math.max(0,Math.min(items.length-1,sel+(e.key==='ArrowDown'?1:-1)));draw()}
    if(e.key==='Enter'&&items[sel]){w.remove();ceOpen(items[sel])}};
  l.onclick=e=>{const o=e.target.closest('[data-qp]');if(o){w.remove();ceOpen(o.dataset.qp)}};
  setTimeout(()=>{const off=e=>{if(!w.isConnected)return removeEventListener('pointerdown',off,true);if(!w.contains(e.target)&&!e.target.closest('#ceqo')){w.remove();removeEventListener('pointerdown',off,true)}};addEventListener('pointerdown',off,true)})}
// ---- search text in the folder (grep on the server) ----
function ceSearchPane(){const el=$('#cepane');if(!el)return;const o=CE.so||(CE.so={q:'',case:false,regex:false});
  el.innerHTML=`<div class="cesearch"><input id="ceq" placeholder="Search in ${esc(CE.root)}" value="${esc(o.q)}" spellcheck="false">
    <div class="row" style="gap:10px;margin-top:6px"><label class="small"><input type="checkbox" id="cecase" ${o.case?'checked':''}> Aa match case</label><label class="small"><input type="checkbox" id="cere" ${o.regex?'checked':''}> .* regex</label></div>
    <div id="cehits" class="cehits"></div></div>`;
  const q=$('#ceq');q.focus();q.select();
  const go=async()=>{o.q=q.value;o.case=$('#cecase').checked;o.regex=$('#cere').checked;if(!o.q.trim())return;const h=$('#cehits');h.innerHTML='<div class="dim small" style="padding:8px"><span class="spin"></span> searching…</div>';
    try{const j=await api('/api/fgrep',{server:CE.server,path:CE.root,q:o.q,case:o.case,regex:o.regex});CE.hits=j;ceHits()}catch(e){h.innerHTML=`<div class="err small" style="padding:8px">${esc(e.message)}</div>`}};
  q.onkeydown=e=>{if(e.key==='Enter')go()};$('#cecase').onchange=$('#cere').onchange=go;if(CE.hits)ceHits()}
function ceHits(){const h=$('#cehits'),j=CE.hits;if(!h||!j)return;const by={};for(const x of j.hits)(by[x.path]=by[x.path]||[]).push(x);
  h.innerHTML=`<div class="dim small" style="padding:6px 2px">${j.hits.length} result${j.hits.length==1?'':'s'} in ${j.files} file${j.files==1?'':'s'}${j.more?' (first 1000)':''}${j.slow?' · stopped after 50 s':''}</div>`+
    Object.entries(by).map(([p,a])=>`<div class="cehf" title="${esc(p)}">${ic('file',12)} <b>${esc(p.split('/').pop())}</b> <span class="dim small mono">${esc(p.slice(CE.root.length).replace(/\/[^\/]*$/,'')||'/')}</span> <em>${a.length}</em></div>`+
      a.map(x=>`<div class="cehl" data-hp="${esc(p)}" data-hl="${x.line}"><span class="dim">${x.line}</span> ${esc(x.text.trim().slice(0,200))}</div>`).join('')).join('')
    ||'<div class="dim small" style="padding:8px">No match</div>';
  h.onclick=e=>{const l=e.target.closest('[data-hp]');if(l)ceOpen(l.dataset.hp,+l.dataset.hl)}}
// ---- keys while the editor is open ----
document.addEventListener('keydown',e=>{if(!$('#codev')||!(e.ctrlKey||e.metaKey)||e.altKey)return;if(!$('#modal').classList.contains('hidden'))return;const k=e.key.toLowerCase();
  if(k==='p'&&!e.shiftKey){e.preventDefault();e.stopPropagation();ceQuick()}
  else if(k==='f'&&e.shiftKey){e.preventDefault();e.stopPropagation();ceSide('search')}
  else if(k==='s'&&!e.shiftKey){e.preventDefault();ceSave()}},true);
window.addEventListener('beforeunload',e=>{if(CE.tabs.some(ceDirty)){e.preventDefault();e.returnValue=''}});
