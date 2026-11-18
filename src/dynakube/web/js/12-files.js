// ---------- file browser ----------
const FB={server:'',path:'',data:null,q:''};
function pathKey(){return FB.c?'dynakube.cpath.'+FB.server+'/'+FB.c:'dynakube.path.'+FB.server}
function lastPath(){try{return localStorage.getItem(pathKey())||(FB.c?'/':'~')}catch(_){return FB.c?'/':'~'}}
function dlUrl(server,path,inline,c,k){return `/dl?server=${encodeURIComponent(server)}&path=${encodeURIComponent(path)}&t=${encodeURIComponent(TOKEN)}${inline?'&inline=1':''}${c?`&c=${encodeURIComponent(c)}&k=${k||'file'}`:''}`}
function openFiles(server,path,o={}){FB.server=server;FB.q='';FB.c=o.container||null;FB.data=null;
  modal(`<h3><span class="bigic" style="width:36px;height:36px;border-radius:11px">${ic(FB.c?'box':'folder',18)}</span> ${FB.c?`Files in container <code>${esc(FB.c)}</code> · ${esc(server)}`:'Files · '+esc(server)}</h3>
   <div class="row" style="gap:8px;margin-top:6px"><button class="btn sm" id="fbup" title="Parent folder">${ic('up',13)}</button><button class="btn sm" id="fbhome" title="Home folder">~</button>
     <input id="fbpath" class="mono" style="flex:1;font-size:12.5px" spellcheck="false" placeholder="/var/www/html  or a file path"><button class="btn primary sm" id="fbgo">Go</button></div>
   <div class="row" style="gap:8px;margin-top:8px"><div class="search" style="flex:1;min-width:0"><span>${ic('search',14)}</span><input id="fbq" placeholder="Filter in this folder…"></div><span id="fbinfo" class="dim small"></span>
     ${FB.c?'':`<button class="btn sm" id="fbupl" title="Upload files from this computer into this folder (or drop files / folders anywhere on this window)">${ic('upload',13)} Upload</button><button class="btn sm" id="fbupd" title="Upload a whole folder with its sub-folders">${ic('folder',13)} Folder</button><input type="file" id="fbfile" multiple class="hidden"><input type="file" id="fbdir" webkitdirectory multiple class="hidden">`}</div>
   <div id="fbprog" class="hidden" style="margin-top:10px"></div>
   <div id="fblist" class="fblist"></div>
   <div class="row end" style="margin-top:10px"><button class="btn ghost" id="mno">Close</button></div>`,'xl');
  $('#mno').onclick=closeModal;
  $('#fbgo').onclick=()=>fbLoad($('#fbpath').value);$('#fbpath').onkeydown=e=>{if(e.key==='Enter')fbLoad($('#fbpath').value)};
  if(FB.c){$('#fbhome').textContent='/';$('#fbhome').title='Container root'}
  $('#fbhome').onclick=()=>fbLoad(FB.c?'/':'~');$('#fbup').onclick=()=>{const p=(FB.data&&FB.data.path)||FB.path;fbLoad(p.replace(/\/[^\/]+\/?$/,'')||'/')};
  $('#fbq').oninput=e=>{FB.q=e.target.value.toLowerCase();fbRender()};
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
  $('#fbpath').value=FB.data.path;fbRender()}
function fbRender(){const d=FB.data;if(!d)return;
  const when=t=>{const s=(Date.now()/1000-t);return s<3600?Math.max(1,Math.round(s/60))+'m ago':s<86400?Math.round(s/3600)+'h ago':s<86400*60?Math.round(s/86400)+'d ago':new Date(t*1000).toLocaleDateString()};
  const rows=d.items.map((it,i)=>[it,i]).filter(([it])=>!FB.q||it.name.toLowerCase().includes(FB.q));
  $('#fbinfo').innerHTML=(d.sudo?`${ic('lock',12)} read with sudo · `:'')+(FB.c?'inside container · ':'')+(d.kind==='dir'?`${d.items.length} items`:'file');
  $('#fblist').innerHTML=rows.map(([it,i])=>`<div class="fbrow ${it.type}" data-fn="${i}">
     <span class="fbic">${ic(it.type==='dir'?'folder':it.type==='link'?'chev':'file',15)}</span>
     <span class="fbname" title="${esc(it.name)}">${esc(it.name)}</span>
     <span class="dim small mono">${it.type==='dir'?'':fmtB(it.size)}</span><span class="dim small">${when(it.mtime)}</span><span class="dim small mono fbown" title="${esc((it.mode?modeStr(it.mode,it.type)+'  ':'')+it.owner+(it.group?':'+it.group:''))}">${it.mode?`<b class="fbmode">${esc(it.mode)}</b> `:''}${esc(it.owner)}</span>
     <span class="fbacts">${!FB.c&&it.type!=='link'?`<button class="btn sm ghost" data-fa="perm" title="Permissions and owner (chmod / chown)">${ic('lock',13)}</button>`:''}${it.type==='file'?`${!FB.c&&it.size<=5*1048576?`<button class="btn sm" data-fa="edit" title="Edit this file">${ic('edit',13)} Edit</button>`:''}${it.size<=50e6?`<button class="btn sm" data-fa="copy" title="Copy file content to clipboard">${ic('copy',13)} Copy</button>`:''}<button class="btn sm" data-fa="view" title="Open in a new browser tab">${ic('file',13)}</button><button class="btn sm primary" data-fa="dl">${ic('download',13)} Download</button><button class="btn sm" data-fa="xfer" title="Copy this file to a server folder${FB.c?' (out of the container)':''}">${ic('send',13)}</button>`:it.type==='dir'?`${FB.c?`<button class="btn sm" data-fa="tar" title="Download this whole folder as a .tar file">${ic('download',13)} .tar</button>`:''}<button class="btn sm" data-fa="xfer" title="Copy this folder to a server folder${FB.c?' (out of the container)':''}">${ic('send',13)} Copy to server</button>`:''}</span></div>`).join('')
   ||'<div class="dim" style="padding:20px;text-align:center">Empty folder</div>'}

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
  x.setRequestHeader('X-DynaKube',TOKEN);x.setRequestHeader('Content-Type','application/octet-stream');
  x.upload.onprogress=e=>{if(e.lengthComputable)onp(e.loaded/e.total)};
  x.onload=()=>{try{const j=JSON.parse(x.responseText);j.ok?res(j):rej(new Error(j.need_sudo?'sudo password needed':j.error))}catch(_){rej(new Error('HTTP '+x.status))}};
  x.onerror=()=>rej(new Error('connection to DynaKube lost'));x.send(f)})}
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
  if(a==='edit')return fbEdit(full,it);
  if(a==='xfer')return xferOpen(FB.server,full,it,FB.c);
  if(a==='dl'||a==='tar'){const x=document.createElement('a');x.href=dlUrl(FB.server,full,false,FB.c,a==='tar'?'dir':'file');x.download=it.name+(a==='tar'?'.tar':'');document.body.appendChild(x);x.click();x.remove();
    toast(`Downloading <b>${esc(it.name)}${a==='tar'?'.tar':''}</b>${it.size!=null&&a==='dl'?` (${fmtB(it.size)})`:''}`,'ok');return}
  if(a==='view'){window.open(dlUrl(FB.server,full,true,FB.c),'_blank');return}
  if(a==='copy'){try{const r=await fetch(dlUrl(FB.server,full,true,FB.c));if(!r.ok)throw new Error(await r.text());const t=await r.text();
      await navigator.clipboard.writeText(t);toast(`Copied <b>${esc(it.name)}</b> — ${t.split('\n').length.toLocaleString()} lines`,'ok')}
    catch(e){toast('Copy failed: '+esc(e.message),'bad')}}}

