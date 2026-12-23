// ---------- file browser ----------
const FB={server:'',path:'',data:null,q:''};
function pathKey(){return FB.c?'kubeock.cpath.'+FB.server+'/'+FB.c:'kubeock.path.'+FB.server}
function lastPath(){try{return localStorage.getItem(pathKey())||(FB.c?'/':'~')}catch(_){return FB.c?'/':'~'}}
function dlUrl(server,path,inline,c,k){return `/dl?server=${encodeURIComponent(server)}&path=${encodeURIComponent(path)}&t=${encodeURIComponent(TOKEN)}${inline?'&inline=1':''}${c?`&c=${encodeURIComponent(c)}&k=${k||'file'}`:''}`}
function openFiles(server,path,o={}){FB.server=server;FB.q='';FB.c=o.container||null;FB.data=null;
  modal(`<h3><span class="bigic" style="width:36px;height:36px;border-radius:11px">${ic(FB.c?'box':'folder',18)}</span> ${FB.c?`Files in container <code>${esc(FB.c)}</code> · ${esc(server)}`:'Files · '+esc(server)}</h3>
   <div class="row" style="gap:8px;margin-top:6px"><button class="btn sm" id="fbup" title="Parent folder">${ic('up',13)}</button><button class="btn sm" id="fbhome" title="Home folder">~</button>
     <input id="fbpath" class="mono" style="flex:1;font-size:12.5px" spellcheck="false" placeholder="/var/www/html  or a file path"><button class="btn primary sm" id="fbgo">Go</button>${FB.c?'':`<button class="btn sm" id="fbstar" title="Bookmark this folder">${ic('star',13)}</button><button class="btn sm" id="fbsftp" title="Two panes: this computer and the server side by side — copy files and folders either way">${ic('send',13)} ⇄ This computer</button><button class="btn sm" id="fbcode" title="Open this folder in the code editor: file tree, tabs, Ctrl+P, search in all files">${ic('edit',13)} Code</button>`}</div>
   ${FB.c?'':'<div id="fbbm" class="fbbm"></div>'}
   <div class="row" style="gap:8px;margin-top:8px"><div class="search" style="flex:1;min-width:0"><span>${ic('search',14)}</span><input id="fbq" placeholder="Filter in this folder… (Enter = find in all sub-folders)"></div><button class="btn sm" id="fbfind" title="Find files by name, or text inside files (grep), in this folder and all sub-folders">${ic('search',13)} Find</button><span id="fbinfo" class="dim small"></span>
     <button class="btn sm" id="fbnew" title="New folder or file here">${ic('plus',13)} New</button>${FB.c?'':`<button class="btn sm" id="fbupl" title="Upload files from this computer into this folder (or drop files / folders anywhere on this window)">${ic('upload',13)} Upload</button><button class="btn sm" id="fbupd" title="Upload a whole folder with its sub-folders">${ic('folder',13)} Folder</button><input type="file" id="fbfile" multiple class="hidden"><input type="file" id="fbdir" webkitdirectory multiple class="hidden">`}</div>
   <div id="fbprog" class="hidden" style="margin-top:10px"></div>
   <div id="fblist" class="fblist"></div>
   <div class="row end" style="margin-top:10px"><button class="btn ghost" id="mno">Close</button></div>`,'xl');
  $('#mno').onclick=closeModal;
  $('#fbgo').onclick=()=>fbLoad($('#fbpath').value);$('#fbpath').onkeydown=e=>{if(e.key==='Enter')fbLoad($('#fbpath').value)};
  if(FB.c){$('#fbhome').textContent='/';$('#fbhome').title='Container root'}
  $('#fbhome').onclick=()=>fbLoad(FB.c?'/':'~');$('#fbup').onclick=()=>{const p=(FB.data&&FB.data.path)||FB.path;fbLoad(p.replace(/\/[^\/]+\/?$/,'')||'/')};
  $('#fbq').oninput=e=>{FB.q=e.target.value.toLowerCase();fbRender()};
  $('#fbq').onkeydown=e=>{if(e.key==='Enter')fbFind(e.target.value.trim())};$('#fbfind').onclick=()=>fbFind($('#fbq').value.trim());$('#fbnew').onclick=fbNew;
  if(!FB.c){$('#fbstar').onclick=fbStar;fbBmDraw();$('#fbsftp').onclick=()=>{const d=FB.data?(FB.data.kind==='dir'?FB.data.path:FB.data.path.replace(/\/[^\/]+$/,'')||'/'):FB.path;closeModal();openSftp(server,d)};$('#fbcode').onclick=()=>{const d=FB.data?(FB.data.kind==='dir'?FB.data.path:FB.data.path.replace(/\/[^\/]+$/,'')||'/'):FB.path;closeModal();openCode(server,d)}}
  if(!FB.c){$('#fbupl').onclick=()=>$('#fbfile').click();$('#fbfile').onchange=e=>{const f=[...e.target.files];e.target.value='';fbUpload(f)};
    $('#fbupd').onclick=()=>$('#fbdir').click();$('#fbdir').onchange=e=>{const f=[...e.target.files];e.target.value='';fbUpload(f)};
    fbDropWire()}
  $('#fblist').onclick=e=>{const a=e.target.closest('[data-fa]');const r=e.target.closest('[data-fn]');if(!r)return;
    const it=FB.data.items[+r.dataset.fn],full=FB.data.kind==='file'?FB.data.path:FB.data.path.replace(/\/$/,'')+'/'+it.name;
    if(a){e.stopPropagation();return fbAct(a.dataset.fa,full,it)}
    if(it.type==='dir'||it.type==='link')fbLoad(full);else fbAct('dl',full,it)};
  fbLoad(path||lastPath());
}
async function fbLoad(p){FB.path=p;$('#fbpath').value=p;$('#fblist').innerHTML='<div class="mut" style="padding:24px;text-align:center"><span class="spin"></span></div>';
  try{FB.data=FB.c?await api('/api/cls',{server:FB.server,name:FB.c,path:p}):await api('/api/ls',{server:FB.server,path:p})}catch(e){$('#fblist').innerHTML=`<div class="note warn" style="margin:10px">${esc(e.message)}</div>`;return}
  if(FB.data.stopped){$('#fbpath').value=FB.data.path;$('#fbinfo').textContent='';
    $('#fblist').innerHTML=`<div class="note warn" style="margin:10px">This container is <b>stopped</b>, so its folders can't be listed. You can still download: type the full path above, then
      <div class="row" style="gap:8px;margin-top:10px"><button class="btn sm primary" id="fbsf">${ic('download',13)} Download file</button><button class="btn sm" id="fbsd">${ic('download',13)} Download folder (.tar)</button></div>
      <div class="row" style="gap:8px;margin-top:8px"><button class="btn sm" id="fbxf">${ic('send',13)} Copy file to a server</button><button class="btn sm" id="fbxd">${ic('send',13)} Copy folder to a server</button></div></div>`;
    const go=k=>{const pth=$('#fbpath').value.trim();if(!pth||pth==='/'&&k==='file'){toast('Type the file path first','info');return}fbAct(k==='dir'?'tar':'dl',pth,{name:pth.split('/').pop()||'root',size:null})};
    $('#fbsf').onclick=()=>go('file');$('#fbsd').onclick=()=>go('dir');
    const gx=k=>{const pth=$('#fbpath').value.trim().replace(/\/+$/,'');if(!pth){toast('Type the path first','info');return}xferOpen(FB.server,pth,{name:pth.split('/').pop(),type:k,size:null},FB.c)};
    $('#fbxf').onclick=()=>gx('file');$('#fbxd').onclick=()=>gx('dir');return}
  if(FB.data.kind==='file'){FB.data.items=FB.data.items.slice(0,1)}
  else try{localStorage.setItem(pathKey(),FB.data.path)}catch(_){}
  $('#fbpath').value=FB.data.path;if(!FB.c)fbBmDraw();fbRender()}
function fbRender(){const d=FB.data;if(!d)return;
  const when=t=>{const s=(Date.now()/1000-t);return s<3600?Math.max(1,Math.round(s/60))+'m ago':s<86400?Math.round(s/3600)+'h ago':s<86400*60?Math.round(s/86400)+'d ago':new Date(t*1000).toLocaleDateString()};
  const rows=d.items.map((it,i)=>[it,i]).filter(([it])=>!FB.q||it.name.toLowerCase().includes(FB.q));
  $('#fbinfo').innerHTML=(d.sudo?`${ic('lock',12)} read with sudo · `:'')+(FB.c?'inside container · ':'')+(d.kind==='dir'?`${d.items.length} items`:'file');
  $('#fblist').innerHTML=(rows.map(([it,i])=>`<div class="fbrow ${it.type}" data-fn="${i}">
     <span class="fbic">${ic(it.type==='dir'?'folder':it.type==='link'?'chev':'file',15)}</span>
     <span class="fbname" title="${esc(it.name)}">${esc(it.name)}</span>
     <span class="dim small mono">${it.type==='dir'?'':fmtB(it.size)}</span><span class="dim small">${when(it.mtime)}</span><span class="dim small mono fbown" title="${esc((it.mode?modeStr(it.mode,it.type)+'  ':'')+it.owner+(it.group?':'+it.group:''))}">${it.mode?`<b class="fbmode">${esc(it.mode)}</b> `:''}${esc(it.owner)}</span>
     <span class="fbacts">${FB.data.kind==='dir'?`<button class="btn sm ghost" data-fa="ren" title="Rename">${ic('tagi',13)}</button><button class="btn sm ghost" data-fa="del" title="Delete" style="color:var(--bad)">${ic('trash',13)}</button>`:''}${it.type==='file'?`<button class="btn sm" data-fa="tail" title="Follow: show new lines as they are written (logs)">${ic('logs',13)}</button>`:''}${!FB.c&&it.type!=='link'?`<button class="btn sm ghost" data-fa="perm" title="Permissions and owner (chmod / chown)">${ic('lock',13)}</button>`:''}${it.type==='file'?`${!FB.c&&it.size<=5*1048576?`<button class="btn sm" data-fa="edit" title="Edit this file">${ic('edit',13)} Edit</button>`:''}${it.size<=50e6?`<button class="btn sm" data-fa="copy" title="Copy file content to clipboard">${ic('copy',13)}</button>`:''}<button class="btn sm" data-fa="view" title="Open in a new browser tab">${ic('file',13)}</button><button class="btn sm primary" data-fa="dl">${ic('download',13)} Download</button><button class="btn sm" data-fa="xfer" title="Copy this file to a server folder${FB.c?' (out of the container)':''}">${ic('send',13)}</button>`:it.type==='dir'?`${FB.c?`<button class="btn sm" data-fa="tar" title="Download this whole folder as a .tar file">${ic('download',13)} .tar</button>`:''}<button class="btn sm" data-fa="xfer" title="Copy this folder to a server folder${FB.c?' (out of the container)':''}">${ic('send',13)} Copy to server</button>`:''}</span></div>`).join('')
   ||'<div class="dim" style="padding:20px;text-align:center">Empty folder</div>')}

// ---------- drop files / folders anywhere on the Files window ----------
function fbDropWire(){const box=$('#mbox');let cnt=0,rowEl=null;
  const isF=e=>e.dataTransfer&&[...e.dataTransfer.types].includes('Files');
  const row=e=>{const r=e.target.closest&&e.target.closest('.fbrow.dir');return r&&r.dataset.fn!=null?r:null};
  const setRow=r=>{if(rowEl&&rowEl!==r)rowEl.classList.remove('fbdropin');rowEl=r;if(r)r.classList.add('fbdropin')};
  const end=()=>{cnt=0;box.classList.remove('fbdrop');setRow(null)};
  box.ondragenter=e=>{if(!isF(e)||!$('#fblist'))return;e.preventDefault();cnt++;box.classList.add('fbdrop')};
  box.ondragover=e=>{if(!isF(e)||!$('#fblist'))return;e.preventDefault();e.dataTransfer.dropEffect='copy';setRow(row(e));
    const t=$('#fbdroptxt');if(t){const r=rowEl&&FB.data.items[+rowEl.dataset.fn];t.textContent='Drop to upload into '+(r?FB.data.path.replace(/\/$/,'')+'/'+r.name:FB.data.path)}};
  box.ondragleave=e=>{if(!isF(e))return;if(--cnt<=0)end()};
  box.ondrop=async e=>{if(!isF(e)||!$('#fblist'))return;e.preventDefault();const r=rowEl&&FB.data.items[+rowEl.dataset.fn],base=FB.data&&FB.data.path;end();
    const items=await dropEntries(e.dataTransfer);if(!items.length)return;
    fbUpload(items,r?base.replace(/\/$/,'')+'/'+r.name:null)};
  box.onclick=null;
  if(!$('#fbdroptxt')){const t=document.createElement('div');t.id='fbdroptxt';t.className='fbdroptxt';box.appendChild(t)}}
async function dropEntries(dt){   // files and whole folders (with sub-folders) from a drop: [{file, rel}]
  const out=[],ents=[...(dt.items||[])].map(i=>i.webkitGetAsEntry&&i.webkitGetAsEntry()).filter(Boolean);
  if(!ents.length)return [...(dt.files||[])].map(f=>({file:f,rel:f.name}));
  const fileOf=en=>new Promise((res,rej)=>en.file(res,rej));
  const readAll=dir=>new Promise(res=>{const r=dir.createReader(),acc=[];const next=()=>r.readEntries(b=>{if(!b.length)return res(acc);acc.push(...b);next()},()=>res(acc));next()});
  const walk=async(en,pre)=>{if(out.length>20000)return;
    if(en.isFile){try{out.push({file:await fileOf(en),rel:pre+en.name})}catch(_){}}
    else if(en.isDirectory){const kids=await readAll(en);if(!kids.length)out.push({dir:true,rel:pre+en.name});for(const k of kids)await walk(k,pre+en.name+'/')}};
  for(const en of ents)await walk(en,'');
  return out}
// ---------- upload files into the open folder ----------
function upOne(ticket,f,overwrite,onp,name){return new Promise((res,rej)=>{const x=new XMLHttpRequest();
  x.open('POST',`/upload?ticket=${encodeURIComponent(ticket)}&name=${encodeURIComponent(name||f.name)}&overwrite=${overwrite?1:0}`);
  x.setRequestHeader('X-Kubeock',TOKEN);x.setRequestHeader('Content-Type','application/octet-stream');
  x.upload.onprogress=e=>{if(e.lengthComputable)onp(e.loaded/e.total)};
  x.onload=()=>{try{const j=JSON.parse(x.responseText);j.ok?res(j):rej(new Error(j.need_sudo?'sudo password needed':j.error))}catch(_){rej(new Error('HTTP '+x.status))}};
  x.onerror=()=>rej(new Error('connection to Kubeock lost'));x.send(f)})}
async function fbUpload(items,dirArg){
  items=(items||[]).map(x=>x instanceof File?{file:x,rel:x.webkitRelativePath||x.name}:x).filter(x=>x&&x.rel);
  if(!items.length)return;const dir=dirArg||(FB.data&&FB.data.kind==='dir'&&FB.data.path);if(!dir){toast('Open a folder first','info');return}
  if(FB.up){toast('An upload is already running','info');return}
  const server=FB.server,prot=(S.fleet.find(x=>x.name===server)||{}).protected,cs=()=>prot?{confirm_server:server}:{};
  const groups=new Map(),dirs=new Set();
  for(const it of items){const i=it.rel.lastIndexOf('/'),sub=i<0?'':it.rel.slice(0,i);
    const parts=it.rel.split('/');for(let k=1;k<(it.dir?parts.length+1:parts.length);k++)dirs.add(parts.slice(0,k).join('/'));
    if(!it.dir){if(!groups.has(sub))groups.set(sub,[]);groups.get(sub).push({file:it.file,name:it.rel.slice(i+1)})}}
  const topFiles=(groups.get('')||[]).map(f=>f.name),tops=[...new Set([...dirs].map(d=>d.split('/')[0]))];
  let chk;try{chk=await api('/api/upcheck',{server,dir,names:[...topFiles,...tops].slice(0,500)})}catch(e){if(!e.message.startsWith('Cancelled'))toast(esc(e.message),'bad');return}
  const base=chk.path,blockedDirs=chk.exists.filter(n=>tops.includes(n)),blockedFiles=chk.dirs.filter(n=>topFiles.includes(n));
  if(blockedDirs.length||blockedFiles.length)toast(`Skipped ${[...blockedDirs,...blockedFiles].map(esc).join(', ')} — a ${blockedDirs.length?'file':'folder'} with that name is already there`,'bad',7000);
  const skipTop=n=>blockedDirs.includes(n.split('/')[0]);
  const exFiles=chk.exists.filter(n=>topFiles.includes(n)),merge=chk.dirs.filter(n=>tops.includes(n)&&!blockedDirs.includes(n));
  let policy='over';
  if(exFiles.length||merge.length){
    const a=await choose2(`${ic('alert',20)} Some of this is already there`,
      `<p>In <code>${esc(base)}</code>:</p><pre class="term" style="max-height:30vh;overflow:auto">${[...merge.map(n=>n+'/   (folder: files inside are merged)'),...exFiles].map(esc).join('\n')}</pre><p class="small mut">Replacing keeps each file's owner and permissions.</p>`,
      [['skip','Keep existing files'],['over','Replace','danger']]);
    if(!a)return;policy=a}
  const mk=[...dirs].filter(d=>!skipTop(d));
  try{if(mk.length)await api('/api/upcheck',{server,dir:base,mkdirs:mk,...cs()})}catch(e){toast(esc(e.message),'bad');return}
  const todo=[];for(const [sub,fs] of groups){if(sub&&skipTop(sub))continue;for(const f of fs){if(!sub&&blockedFiles.includes(f.name))continue;todo.push({...f,sub})}}
  if(!todo.length){toast(mk.length?`Created ${mk.length} folder${mk.length==1?'':'s'}`:'Nothing to upload','info');fbLoad(FB.data.path);return}
  FB.up=true;const P=$('#fbprog');P.classList.remove('hidden');
  const total=todo.reduce((a,t)=>a+t.file.size,0);let doneB=0,ok=0,skip=0;const bad=[];
  P.innerHTML=`<div class="note"><div class="row" style="margin-bottom:6px;gap:8px"><b>${ic('upload',14)} Uploading to <code>${esc(base)}</code></b><span class="grow"></span><span class="dim small mono" id="upcnt"></span></div>
    <div class="mbar"><i id="upbar" style="width:0%"></i></div><div class="dim small mono" id="upcur" style="margin-top:6px;white-space:nowrap;overflow:hidden;text-overflow:ellipsis"></div><div id="upbad"></div></div>`;
  const ui=(cur)=>{const b=$('#upbar');if(b)b.style.width=(total?doneB/total*100:100).toFixed(1)+'%';const c=$('#upcnt');if(c)c.textContent=`${ok+skip+bad.length} / ${todo.length} files · ${fmtB(doneB)} / ${fmtB(total)}`;const u=$('#upcur');if(u&&cur!=null)u.textContent=cur};
  const tickets={};
  for(const [sub,fs] of [...new Set(todo.map(t=>t.sub))].map(sb=>[sb,todo.filter(t=>t.sub===sb)])){
    const d=sub?base.replace(/\/$/,'')+'/'+sub:base;let tk,ex=[],exd=[];
    try{for(let k=0;k<fs.length;k+=500){const c=await api('/api/upcheck',{server,dir:d,names:fs.slice(k,k+500).map(f=>f.name),...cs()});tk=c.ticket;ex.push(...c.exists);exd.push(...c.dirs)}}
    catch(e){for(const f of fs){bad.push((sub?sub+'/':'')+f.name+': '+e.message);doneB+=f.file.size}ui();continue}
    for(const f of fs){const rel=(sub?sub+'/':'')+f.name;
      if(exd.includes(f.name)){bad.push(rel+': a folder with this name is already there');doneB+=f.file.size;ui();continue}
      if(ex.includes(f.name)&&policy==='skip'){skip++;doneB+=f.file.size;ui();continue}
      const b0=doneB;
      try{await upOne(tk,f.file,ex.includes(f.name),p=>{doneB=b0+f.file.size*p;ui(rel)},f.name);ok++}
      catch(e){bad.push(rel+': '+e.message)}doneB=b0+f.file.size;ui(rel)}}
  FB.up=false;const bar=$('#upbar');if(bar)bar.style.background=bad.length?'var(--warn)':'var(--ok)';
  ui(bad.length?'':`done${skip?` · ${skip} kept as they were`:''}`);
  if(bad.length){const el=$('#upbad');if(el)el.innerHTML=`<pre class="term" style="max-height:20vh;overflow:auto;margin-top:8px;color:var(--bad)">${bad.slice(0,200).map(esc).join('\n')}</pre>`;toast(`${ok} uploaded, ${bad.length} failed`,'bad',8000)}
  else toast(`${ok} file${ok==1?'':'s'} uploaded to <b>${esc(base)}</b>${skip?` (${skip} kept)`:''}`,'ok');
  if($('#fblist')&&FB.server===server){if(FB.data)fbLoad(FB.data.path);setTimeout(()=>{if(!FB.up&&$('#fbprog')&&!bad.length)$('#fbprog').classList.add('hidden')},3000)}}
function modeStr(m,t){m=String(m).slice(-3);return (t==='dir'?'d':'-')+[...m].map(d=>{d=+d;return (d&4?'r':'-')+(d&2?'w':'-')+(d&1?'x':'-')}).join('')}
function fbPerm(full,it){const orig=String(it.mode||'644').padStart(3,'0').slice(-3),dir=it.type==='dir';
  const who=[['Owner',it.owner||'owner'],['Group',it.group||'group'],['Others','everyone else']],bits=[[4,'Read'],[2,'Write'],[1,dir?'Open':'Run']];
  dlg2(`<h3>${ic('lock',20)} Permissions · <span class="mono" style="font-size:15px">${esc(it.name)}</span></h3>
   <p class="small dim mono" style="margin:-4px 0 10px;word-break:break-all">${esc(full)}</p>
   <table class="ptab"><thead><tr><th></th>${bits.map(b=>`<th>${b[1]}</th>`).join('')}</tr></thead><tbody>
    ${who.map((w,i)=>`<tr><td><b>${w[0]}</b> <span class="dim small mono">${esc(w[1])}</span></td>${bits.map(b=>`<td><input type="checkbox" data-pb="${i}:${b[0]}"></td>`).join('')}</tr>`).join('')}</tbody></table>
   <div class="row" style="gap:8px;align-items:center;margin-top:10px;flex-wrap:wrap"><label class="small" style="margin:0">Number</label><input id="pr_oct" class="mono" maxlength="4" style="width:70px;flex:none" value="${orig}">
     <span class="mono dim small" id="pr_str"></span><span class="grow"></span>
     ${[['644','files'],['755',dir?'folders':'scripts'],['600','private'],['700','private, runnable'],['664','group can write'],['775','group can write']].map(([m,t])=>`<button class="btn ghost sm" data-pm="${m}" title="${t}">${m}</button>`).join('')}</div>
   <div class="form"><div class="two" style="grid-template-columns:1fr 1fr;margin-top:8px"><div><label>Owner</label><input id="pr_own" class="mono" value="${esc(it.owner||'')}" spellcheck="false"></div><div><label>Group</label><input id="pr_grp" class="mono" value="${esc(it.group||'')}" spellcheck="false"></div></div></div>
   ${dir?`<label style="display:flex;gap:8px;align-items:center;cursor:pointer;margin-top:8px"><input type="checkbox" id="pr_rec"> Also everything inside this folder (recursive)</label>
     <label style="display:flex;gap:8px;align-items:center;cursor:pointer;margin-top:6px"><input type="checkbox" id="pr_web"> <span>Web server style: all folders inside <b>755</b>, all files <b>644</b> <span class="dim small">(instead of the number above)</span></span></label>`:''}
   <p class="small dim" style="margin:10px 0 0">${ic('lock',11)} Uses sudo only if the change is refused without it.</p>
   <div id="pr_err" class="err" style="margin-top:6px"></div>
   <div class="row end" style="margin-top:8px"><button class="btn ghost" id="d2no">Cancel</button><button class="btn primary" id="d2yes">${ic('check',14)} Apply</button></div>`);
  const cbs=$$('#mbox2 [data-pb]'),oct=$('#pr_oct');
  const fromBoxes=()=>{const v=[0,0,0];cbs.forEach(c=>{if(c.checked){const [i,b]=c.dataset.pb.split(':');v[+i]+= +b}});oct.value=v.join('');$('#pr_str').textContent=modeStr(oct.value,it.type)};
  const toBoxes=()=>{const m=oct.value.trim();if(!/^[0-7]{3,4}$/.test(m)){$('#pr_str').textContent='?';return}const d=m.slice(-3);cbs.forEach(c=>{const [i,b]=c.dataset.pb.split(':');c.checked=!!(+d[+i]&+b)});$('#pr_str').textContent=modeStr(m,it.type)};
  cbs.forEach(c=>c.onchange=fromBoxes);oct.oninput=toBoxes;toBoxes();
  $$('#mbox2 [data-pm]').forEach(b=>b.onclick=()=>{oct.value=b.dataset.pm;toBoxes()});
  if($('#pr_web'))$('#pr_web').onchange=e=>{oct.disabled=e.target.checked;cbs.forEach(c=>c.disabled=e.target.checked)};
  $('#d2no').onclick=closeDlg2;
  $('#d2yes').onclick=async()=>{const m=oct.value.trim(),own=$('#pr_own').value.trim(),grp=$('#pr_grp').value.trim(),rec=!!($('#pr_rec')&&$('#pr_rec').checked),web=!!($('#pr_web')&&$('#pr_web').checked);
    const body={server:FB.server,path:full,recursive:rec,web};
    if(!web&&(m!==orig||rec))body.mode=m;if(own!==(it.owner||'')||grp!==(it.group||'')){body.owner=own;body.group=grp}
    if(!body.mode&&!body.owner&&!web){closeDlg2();return}
    const b=$('#d2yes');b.disabled=true;$('#pr_err').textContent='';
    try{const j=await api('/api/chmod',body);closeDlg2();toast(`Done: <code>${esc(j.done)}</code>`,'ok',5000);if(FB.data)fbLoad(FB.data.path)}
    catch(e){if($('#pr_err')){$('#pr_err').textContent=e.message;b.disabled=false}}}}
async function fbAct(a,full,it){
  if(a==='perm')return fbPerm(full,it);
  if(a==='ren')return fbRename(full,it);
  if(a==='del')return fbDelete(full,it);
  if(a==='tail')return fbTail(FB.server,full,FB.c);
  if(a==='edit')return fbEdit(full,it);
  if(a==='xfer')return xferOpen(FB.server,full,it,FB.c);
  if(a==='dl'||a==='tar'){const x=document.createElement('a');x.href=dlUrl(FB.server,full,false,FB.c,a==='tar'?'dir':'file');x.download=it.name+(a==='tar'?'.tar':'');document.body.appendChild(x);x.click();x.remove();
    toast(`Downloading <b>${esc(it.name)}${a==='tar'?'.tar':''}</b>${it.size!=null&&a==='dl'?` (${fmtB(it.size)})`:''}`,'ok');return}
  if(a==='view'){window.open(dlUrl(FB.server,full,true,FB.c),'_blank');return}
  if(a==='copy'){try{const r=await fetch(dlUrl(FB.server,full,true,FB.c));if(!r.ok)throw new Error(await r.text());const t=await r.text();
      await navigator.clipboard.writeText(t);toast(`Copied <b>${esc(it.name)}</b> — ${t.split('\n').length.toLocaleString()} lines`,'ok')}
    catch(e){toast('Copy failed: '+esc(e.message),'bad')}}}


// ---------- find by name / text inside files (grep), in all sub-folders: servers, containers and pods ----------
function fbFind(q){const base=FB.data?(FB.data.kind==='dir'?FB.data.path:FB.data.path.replace(/\/[^\/]+$/,'')||'/'):FB.path,server=FB.server,c=FB.c;
  findDlg({where:c?`container ${c}`:server,base,q,
    run:(api_,b)=>api(api_==='find'?'/api/fsearch':'/api/fgrep',{server,...(c?{name:c}:{}),...b}),
    openDir:p=>{closeDlg2();fbLoad(p)},
    openFile:(p,line)=>{closeDlg2();if(c)window.open(dlUrl(server,p,true,c),'_blank');else fbEdit(p,{name:p.split('/').pop(),type:'file'},line)},
    follow:p=>fbTail(server,p,c)})}
const FINDO={mode:'name',case:false,regex:false,all:false};
function findDlg(o){let busy=0;
  dlg2(`<h3>${ic('search',20)} Find in <code>${esc(o.base)}</code> <span class="dim small">${esc(o.where)}</span></h3>
   <div class="row" style="gap:8px;align-items:center;flex-wrap:wrap"><div class="seg" id="fdmode"><button data-m="name">File name</button><button data-m="text">Text inside files</button></div>
     <div class="search" style="flex:1;min-width:200px"><span>${ic('search',14)}</span><input id="fdq" autocomplete="off" spellcheck="false"></div><button class="btn primary sm" id="fdgo">Find</button></div>
   <div class="row small" id="fdopts" style="gap:14px;margin-top:8px;flex-wrap:wrap">
     <label style="display:flex;gap:6px;align-items:center;margin:0;cursor:pointer"><input type="checkbox" id="fdcase"> Match case</label>
     <label style="display:flex;gap:6px;align-items:center;margin:0;cursor:pointer"><input type="checkbox" id="fdre"> Regular expression</label>
     <label style="display:flex;gap:6px;align-items:center;margin:0;cursor:pointer" title=".git, node_modules, vendor and .cache are skipped unless this is on"><input type="checkbox" id="fdall"> Also .git / node_modules / vendor</label></div>
   <div id="fdinfo" class="dim small" style="margin-top:8px"></div><div id="fdres" class="fdres"></div>
   <div class="row end" style="margin-top:8px"><button class="btn ghost" id="d2no">Close</button></div>`);
  $('#mbox2').className='box xl';
  const q=$('#fdq');q.value=o.q||'';$('#fdcase').checked=FINDO.case;$('#fdre').checked=FINDO.regex;$('#fdall').checked=FINDO.all;
  const mode=m=>{FINDO.mode=m;$$('#fdmode button').forEach(b=>b.classList.toggle('on',b.dataset.m===m));$('#fdopts').style.display=m==='text'?'':'none';
    q.placeholder=m==='text'?'Text to find inside files, e.g. DB_HOST':'Name or pattern, e.g. .env  or  *.log'};
  mode(FINDO.mode);$$('#fdmode button').forEach(b=>b.onclick=()=>{mode(b.dataset.m);q.focus();if(q.value.trim())go()});
  const rel=p=>p.startsWith(o.base.replace(/\/$/,'')+'/')?p.slice(o.base.replace(/\/$/,'').length+1):p;
  const go=async()=>{const v=q.value.trim();if(!v){q.focus();return}const id=++busy,text=FINDO.mode==='text';
    FINDO.case=$('#fdcase').checked;FINDO.regex=$('#fdre').checked;FINDO.all=$('#fdall').checked;
    $('#fdinfo').innerHTML=`<span class="spin"></span> Searching${text?' inside files':''}… (stops after 50 s)`;$('#fdres').innerHTML='';
    let r;try{r=await o.run(text?'grep':'find',{path:o.base,q:text?q.value:v,...(text?{case:FINDO.case?1:0,regex:FINDO.regex?1:0,all:FINDO.all?1:0}:{})})}
    catch(e){if(id===busy&&$('#fdinfo'))$('#fdinfo').innerHTML=`<span style="color:var(--bad)">${esc(e.message)}</span>`;return}
    if(id!==busy||!$('#fdres'))return;
    const tail=(r.sudo?` · ${ic('lock',11)} with sudo`:'')+(r.more?' · showing the first results only, type something more exact':'')+(r.slow?' · stopped after 50 s, search a smaller folder for the rest':'');
    if(!text){$('#fdinfo').innerHTML=`${r.items.length}${r.more?'+':''} found${tail}`;
      $('#fdres').innerHTML=r.items.map((it,i)=>`<div class="fdrow" data-fi="${i}"><span class="fbic">${ic(it.type==='dir'?'folder':'file',14)}</span><span class="mono grow" style="word-break:break-all">${esc(rel(it.path))}</span>
        ${it.size!=null&&it.type!=='dir'?`<span class="dim small mono">${fmtB(it.size)}</span>`:''}<span class="fbacts">${it.type==='dir'?`<button class="btn sm" data-fx="dir">${ic('folder',13)} Open</button>`:`<button class="btn sm ghost" data-fx="fol" title="Follow">${ic('logs',13)}</button><button class="btn sm ghost" data-fx="in" title="Open its folder">${ic('folder',13)}</button><button class="btn sm" data-fx="file">${ic('file',13)} Open</button>`}</span></div>`).join('')||'<div class="dim" style="padding:20px;text-align:center">Nothing found</div>';
      $('#fdres').onclick=e=>{const row=e.target.closest('[data-fi]');if(!row)return;const it=r.items[+row.dataset.fi],b=e.target.closest('[data-fx]'),k=b?b.dataset.fx:it.type==='dir'?'dir':'file';
        if(k==='dir')o.openDir(it.path);else if(k==='in')o.openDir(it.path.replace(/\/[^\/]+$/,'')||'/');else if(k==='fol')o.follow(it.path);else o.openFile(it.path)};return}
    const by=new Map();r.hits.forEach(h=>{if(!by.has(h.path))by.set(h.path,[]);by.get(h.path).push(h)});
    $('#fdinfo').innerHTML=`${r.hits.length}${r.more?'+':''} matching line${r.hits.length==1?'':'s'} in ${by.size} file${by.size==1?'':'s'}${tail}`;
    let re=null;try{re=new RegExp(FINDO.regex?q.value:q.value.replace(/[.*+?^${}()|[\]\\]/g,'\\$&'),FINDO.case?'g':'gi')}catch(_){}
    const mark=t=>{if(!re)return esc(t);let out='',k=0;t.replace(re,(m,...a)=>{const at=a[a.length-2];if(!m)return m;out+=esc(t.slice(k,at))+`<mark>${esc(m)}</mark>`;k=at+m.length;return m});return out+esc(t.slice(k))};
    let n=0;const flat=[];
    $('#fdres').innerHTML=[...by].map(([p,hs])=>`<div class="fdfile" data-fp="${esc(p)}"><span class="fbic">${ic('file',14)}</span><b class="mono grow" style="word-break:break-all">${esc(rel(p))}</b><span class="dim small">${hs.length}${hs.length>=20?'+':''}</span>
       <span class="fbacts"><button class="btn sm ghost" data-fx="fol" title="Follow">${ic('logs',13)}</button><button class="btn sm ghost" data-fx="in" title="Open its folder">${ic('folder',13)}</button></span></div>`+
      hs.map(h=>{flat.push(h);return `<div class="fdhit" data-hi="${n++}"><span class="dim mono small">${h.line}</span><span class="mono">${mark(h.text.trim().slice(0,300))}</span></div>`}).join('')).join('')
      ||'<div class="dim" style="padding:20px;text-align:center">Nothing found</div>';
    $('#fdres').onclick=e=>{const h=e.target.closest('[data-hi]');if(h){const x=flat[+h.dataset.hi];return o.openFile(x.path,x.line)}
      const f=e.target.closest('[data-fp]');if(!f)return;const p=f.dataset.fp,b=e.target.closest('[data-fx]');
      if(b&&b.dataset.fx==='fol')return o.follow(p);if(b&&b.dataset.fx==='in')return o.openDir(p.replace(/\/[^\/]+$/,'')||'/');o.openFile(p)}};
  q.onkeydown=e=>{if(e.key==='Enter')go();if(e.key==='Escape')closeDlg2()};$('#fdgo').onclick=go;$('#d2no').onclick=closeDlg2;
  ['fdcase','fdre','fdall'].forEach(x=>$('#'+x).onchange=()=>{if(q.value.trim())go()});
  setTimeout(()=>q.focus(),30);if(q.value.trim())go()}
// ---------- new / rename / delete ----------
function fbAsk(title,label,val,okTxt){return new Promise(res=>{
  dlg2(`<h3>${title}</h3><div class="form"><label>${label}</label><input id="d2in" class="mono" autocomplete="off" spellcheck="false" value="${esc(val||'')}"></div><div id="d2err" class="err"></div>
   <div class="row end" style="margin-top:6px"><button class="btn ghost" id="d2no">Cancel</button><button class="btn primary" id="d2yes">${okTxt}</button></div>`);
  const i=$('#d2in'),go=()=>{const v=i.value.trim();if(!v||v.includes('/')){$('#d2err').textContent='A name, without /';return}closeDlg2();res(v)};
  i.onkeydown=e=>{if(e.key==='Enter')go();if(e.key==='Escape'){closeDlg2();res(null)}};$('#d2yes').onclick=go;$('#d2no').onclick=()=>{closeDlg2();res(null)};
  setTimeout(()=>{i.focus();const k=i.value.lastIndexOf('.');i.setSelectionRange(0,k>0?k:i.value.length)},30)})}
function fbCs(){const prot=(S.fleet.find(x=>x.name===FB.server)||{}).protected;return prot?{confirm_server:FB.server}:{}}
function fbT(){return {server:FB.server,...(FB.c?{name:FB.c}:{})}}
function fbReload(){if(FB.data)fbLoad(FB.data.path)}
async function fbNew(){const dir=FB.data&&FB.data.kind==='dir'&&FB.data.path;if(!dir){toast('Open a folder first','info');return}
  const k=await choose2(`${ic('plus',20)} New in <code>${esc(dir)}</code>`,'',[['file','File'],['mkdir','Folder','primary']]);if(!k)return;
  const n=await fbAsk(`${ic(k==='mkdir'?'folder':'file',20)} New ${k==='mkdir'?'folder':'file'}`,`Name (in ${esc(dir)})`,'','Create');if(!n)return;
  try{await api('/api/fop',{...fbT(),op:k==='mkdir'?'mkdir':'touch',path:dir,new:n});toast(`Created <code>${esc(n)}</code>`,'ok');
    await fbLoad(dir);if(k==='file'&&!FB.c)fbEdit(dir.replace(/\/$/,'')+'/'+n,{name:n,size:0,type:'file'})}
  catch(e){if(!e.message.startsWith('Cancelled'))toast(esc(e.message),'bad')}}
async function fbRename(full,it){const n=await fbAsk(`${ic('edit',20)} Rename`,`New name for <code>${esc(it.name)}</code>`,it.name,'Rename');if(!n||n===it.name)return;
  try{await api('/api/fop',{...fbT(),op:'rename',path:full,new:n});toast(`Renamed to <code>${esc(n)}</code>`,'ok');fbReload()}
  catch(e){if(!e.message.startsWith('Cancelled'))toast(esc(e.message),'bad')}}
function fbDelete(full,it){const dir=it.type==='dir';
  dlg2(`<h3 style="color:var(--bad)">${ic('trash',20)} Delete ${dir?'folder':'file'}?</h3>
   <p class="mono small" style="word-break:break-all">${esc(full)}</p>
   <p>${dir?'<b>Everything inside this folder</b> is deleted too. ':''}This cannot be undone${it.size&&!dir?` (${fmtB(it.size)})`:''}.</p>
   ${dir?`<div class="form"><label>Type the folder name <code>${esc(it.name)}</code> to delete it</label><input id="d2in" autocomplete="off" spellcheck="false"></div>`:''}
   <div class="row end" style="margin-top:6px"><button class="btn ghost" id="d2no">Cancel</button><button class="btn danger" id="d2yes" ${dir?'disabled':''}>${ic('trash',14)} Delete</button></div>`);
  if(dir){$('#d2in').oninput=()=>{$('#d2yes').disabled=$('#d2in').value.trim()!==it.name};setTimeout(()=>$('#d2in').focus(),30)}
  $('#d2no').onclick=closeDlg2;
  $('#d2yes').onclick=async()=>{closeDlg2();try{await api('/api/fop',{...fbT(),op:'delete',path:full});toast(`Deleted <code>${esc(it.name)}</code>`,'ok');fbReload()}
    catch(e){if(!e.message.startsWith('Cancelled'))toast(esc(e.message),'bad')}}}
// ---------- bookmarks (per server, on this computer) ----------
const bmKey=()=>'kubeock.fbm.'+FB.server;
function bmGet(){try{return JSON.parse(localStorage.getItem(bmKey()))||[]}catch(_){return []}}
function bmSet(a){try{localStorage.setItem(bmKey(),JSON.stringify(a.slice(0,30)))}catch(_){}}
function fbStar(){const p=FB.data&&FB.data.kind==='dir'&&FB.data.path;if(!p){toast('Open a folder first','info');return}
  const a=bmGet();const i=a.indexOf(p);if(i>=0)a.splice(i,1);else a.push(p);bmSet(a);fbBmDraw();toast(i>=0?'Bookmark removed':`Bookmarked <code>${esc(p)}</code>`,'ok')}
function fbBmDraw(){const el=$('#fbbm');if(!el)return;const a=bmGet(),cur=FB.data&&FB.data.kind==='dir'&&FB.data.path;
  const st=$('#fbstar');if(st){st.classList.toggle('on',!!cur&&a.includes(cur));st.title=cur&&a.includes(cur)?'Remove this bookmark':'Bookmark this folder'}
  el.innerHTML=a.map(p=>`<span class="fbbmc${p===cur?' on':''}" data-bm="${esc(p)}" title="${esc(p)}">${ic('star',11)} ${esc(p.split('/').filter(Boolean).slice(-2).join('/')||'/')}<b data-bmx title="Remove">×</b></span>`).join('');
  el.style.display=a.length?'':'none';
  el.onclick=e=>{const c=e.target.closest('[data-bm]');if(!c)return;if(e.target.closest('[data-bmx]')){bmSet(bmGet().filter(x=>x!==c.dataset.bm));fbBmDraw();return}fbLoad(c.dataset.bm)}}
// ---------- follow a file (tail -f) ----------
let TAILN=0;
function fbTail(server,path,c){return followDlg(server,path,off=>api('/api/ftail',{server,path,offset:off,...(c?{name:c}:{})}))}
function followDlg(server,path,fetch1){const id=++TAILN,T={off:null,pause:false,lines:[],hl:''};
  dlg2(`<h3>${ic('play',18)} Follow · <span class="mono" style="font-size:14px">${esc(path.split('/').pop())}</span> <span class="dim small">${esc(server)}</span></h3>
   <p class="small dim mono" style="margin:-4px 0 8px;word-break:break-all">${esc(path)}</p>
   <div class="row" style="gap:8px;align-items:center"><div class="search" style="flex:1"><span>${ic('search',14)}</span><input id="ftq" placeholder="Highlight a word (e.g. error)"></div>
     <label class="small" style="display:flex;gap:6px;align-items:center;margin:0;cursor:pointer"><input type="checkbox" id="ftonly"> Only matching lines</label>
     <button class="btn sm" id="ftpause">${ic('stop',13)} Pause</button><span id="ftst" class="dim small"></span></div>
   <pre class="term ftail" id="ftail-${id}"></pre>
   <div class="row end" style="margin-top:8px"><button class="btn ghost" id="d2no">Close</button></div>`);
  $('#mbox2').className='box xl';
  const box=$('#ftail-'+id),st=$('#ftst');
  const draw=()=>{const q=$('#ftq').value.trim().toLowerCase(),only=$('#ftonly').checked,atEnd=box.scrollHeight-box.scrollTop-box.clientHeight<40;
    const ls=only&&q?T.lines.filter(l=>l.toLowerCase().includes(q)):T.lines;
    const re=q?new RegExp(q.replace(/[.*+?^${}()|[\]\\]/g,'\\$&'),'gi'):null;
    box.innerHTML=ls.slice(-3000).map(l=>{const e=esc(l);return re?e.replace(new RegExp(esc(q).replace(/[.*+?^${}()|[\]\\]/g,'\\$&'),'gi'),m=>`<mark>${m}</mark>`):e}).join('\n');
    if(atEnd||T.first)box.scrollTop=box.scrollHeight;T.first=false};
  $('#ftq').oninput=draw;$('#ftonly').onchange=draw;
  $('#ftpause').onclick=()=>{T.pause=!T.pause;$('#ftpause').innerHTML=T.pause?`${ic('play',13)} Resume`:`${ic('stop',13)} Pause`};
  $('#d2no').onclick=closeDlg2;let part='';
  (async()=>{for(;;){if(!document.getElementById('ftail-'+id))return;
    if(!T.pause){try{const r=await fetch1(T.off);if(!document.getElementById('ftail-'+id))return;
        if(r.first){T.lines=[];part='';T.first=true;if(r.reset)T.lines.push('--- file was truncated / rotated; showing it from the end ---')}
        let t=part+r.text;if(r.first&&T.off===null&&r.size>r.text.length){const k=t.indexOf('\n');if(k>=0)t=t.slice(k+1)}
        const ls=t.split('\n');part=ls.pop();if(ls.length){T.lines.push(...ls);if(T.lines.length>5000)T.lines=T.lines.slice(-5000)}
        T.off=r.next;st.textContent=`${fmtB(r.size)} · live`;if(ls.length||r.first)draw()}
      catch(e){st.textContent=e.message.slice(0,80)}}
    await new Promise(r=>setTimeout(r,2000))}})()}
