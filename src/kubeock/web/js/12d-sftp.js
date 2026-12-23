// ---------- two panes: this computer <-> a server (copy files and folders either way) ----------
const SF={server:null,l:{path:'~',items:[],sel:new Set()},r:{path:'~',items:[],sel:new Set()},t:null};
function openSftp(server,rpath){SF.server=server;SF.r.path=rpath||'~';SF.l.sel.clear();SF.r.sel.clear();
  try{SF.l.path=localStorage.getItem('kubeock.lpath')||'~'}catch(_){SF.l.path='~'}
  modal(`<h3><span class="bigic" style="width:36px;height:36px;border-radius:11px">${ic('send',18)}</span> This computer ⇄ ${esc(server)}</h3>
    <div class="sfgrid">${['l','r'].map(s=>`<div class="sfpane" data-sp="${s}"><div class="sfh"><b>${s==='l'?`${ic('disk',13)} This computer`:`${ic('server',13)} ${esc(server)}`}</b></div>
      <div class="row" style="gap:6px"><button class="btn sm" data-sup="${s}" title="Parent folder">${ic('up',13)}</button><input class="mono sfpath" data-spath="${s}" spellcheck="false"><button class="btn sm" data-sre="${s}" title="Reload">${ic('restart',13)}</button></div>
      <div class="sflist" data-slist="${s}"></div></div>`).join(`<div class="sfmid"><button class="btn primary sm" id="sfup" title="Copy what is selected on this computer into the server folder">Upload ${ic('arrowr',13)}</button><button class="btn sm" id="sfdown" title="Copy what is selected on the server into this computer's folder">${ic('back',13)} Download</button></div>`)}</div>
    <div class="dim small" style="margin-top:6px">Click to select (Ctrl+click: several), double-click a folder to open it, or drag items to the other side. Folders are copied with everything inside. This computer: only your home folder. Server: as your SSH user (no sudo).</div>
    <div id="sfjobs" class="sfjobs"></div>
    <div class="row end" style="margin-top:10px"><button class="btn ghost" id="mno">Close</button></div>`,'xl');
  $('#mno').onclick=()=>{clearInterval(SF.t);closeModal()};
  const box=$('#mbox');
  box.onclick=e=>{const up=e.target.closest('[data-sup]');if(up){const s=up.dataset.sup,P=SF[s];sfLoad(s,P.path.replace(/\/[^\/]+\/?$/,'')||'/');return}
    const re=e.target.closest('[data-sre]');if(re)return sfLoad(re.dataset.sre,SF[re.dataset.sre].path);
    const row=e.target.closest('[data-si]');if(row){const s=row.closest('[data-slist]').dataset.slist,P=SF[s],n=P.items[+row.dataset.si].name;
      if(!(e.ctrlKey||e.metaKey))P.sel=new Set(P.sel.has(n)&&P.sel.size===1?[]:[n]);else P.sel.has(n)?P.sel.delete(n):P.sel.add(n);sfDraw(s)}};
  box.ondblclick=e=>{const row=e.target.closest('[data-si]');if(!row)return;const s=row.closest('[data-slist]').dataset.slist,P=SF[s],it=P.items[+row.dataset.si];
    if(it.type==='dir'||it.type==='link')sfLoad(s,P.path.replace(/\/$/,'')+'/'+it.name)};
  $$('[data-spath]').forEach(i=>i.onkeydown=e=>{if(e.key==='Enter')sfLoad(i.dataset.spath,i.value.trim())});
  $('#sfup').onclick=()=>sfCopy('l');$('#sfdown').onclick=()=>sfCopy('r');
  box.ondragstart=e=>{const row=e.target.closest('[data-si]');if(!row)return;const s=row.closest('[data-slist]').dataset.slist,P=SF[s],n=P.items[+row.dataset.si].name;
    if(!P.sel.has(n)){P.sel=new Set([n]);sfDraw(s)}e.dataTransfer.setData('text/x-kbsf',s);e.dataTransfer.effectAllowed='copy'};
  $$('.sfpane').forEach(p=>{p.ondragover=e=>{if(e.dataTransfer.types.includes('text/x-kbsf')){e.preventDefault();p.classList.add('drop')}};p.ondragleave=()=>p.classList.remove('drop');
    p.ondrop=e=>{p.classList.remove('drop');const from=e.dataTransfer.getData('text/x-kbsf');if(from&&from!==p.dataset.sp){e.preventDefault();sfCopy(from)}}});
  sfLoad('l',SF.l.path);sfLoad('r',SF.r.path);sfJobs()}
async function sfLoad(s,path){const P=SF[s],el=document.querySelector(`[data-slist="${s}"]`);if(!el)return;el.innerHTML='<div class="dim small" style="padding:12px"><span class="spin"></span> loading…</div>';
  try{const j=s==='l'?await api('/api/lls',{path}):await api('/api/ls',{server:SF.server,path});
    if(s==='r'&&j.kind!=='dir')throw new Error(path+' is not a folder');
    P.path=j.path;P.items=j.items;P.sel.clear();if(s==='l')try{localStorage.setItem('kubeock.lpath',j.path)}catch(_){}
  }catch(e){el.innerHTML=`<div class="err small" style="padding:12px">${esc(e.message)}</div>`;document.querySelector(`[data-spath="${s}"]`).value=path;return}
  sfDraw(s)}
function sfDraw(s){const P=SF[s],el=document.querySelector(`[data-slist="${s}"]`);if(!el)return;{const pi=document.querySelector(`[data-spath="${s}"]`);pi.value=P.path;pi.scrollLeft=pi.scrollWidth}
  el.innerHTML=P.items.map((it,i)=>`<div class="sfrow${P.sel.has(it.name)?' on':''}" data-si="${i}" draggable="true"><span class="fbic">${ic(it.type==='dir'?'folder':it.type==='link'?'chev':'file',14)}</span><span class="sfn">${esc(it.name)}</span><span class="dim small mono">${it.type==='dir'?'':fmtB(it.size)}</span></div>`).join('')
    ||'<div class="dim small" style="padding:12px">Empty folder</div>';
  $('#sfup').disabled=!SF.l.sel.size;$('#sfdown').disabled=!SF.r.sel.size}
async function sfCopy(from){const P=SF[from],to=SF[from==='l'?'r':'l'],names=[...P.sel];if(!names.length)return;
  const op=from==='l'?'upload':'download';
  for(const n of names){const src=P.path.replace(/\/$/,'')+'/'+n;let j;
    try{j=await api('/api/lxfer',{op,server:SF.server,src,dest:to.path});
      if(j.exists){if(!await confirmBox(`<b>${esc(n)}</b> already exists in <code>${esc(to.path)}</code>${from==='l'?' on '+esc(SF.server):' on this computer'}. Replace it?<br><span class="small">Files with the same name inside are overwritten; others stay.</span>`,'Replace',true))continue;
        j=await api('/api/lxfer',{op,server:SF.server,src,dest:to.path,overwrite:true})}}
    catch(e){toast(esc(e.message),'bad');continue}}
  sfJobs()}
async function sfJobs(){clearInterval(SF.t);const draw=async()=>{const el=$('#sfjobs');if(!el)return clearInterval(SF.t);let j;try{j=await api('/api/lxfer',{op:'status'})}catch(_){return}
    const mine=j.jobs.filter(x=>x.server===SF.server).slice(0,6);
    el.innerHTML=mine.map(x=>{const pct=x.total?Math.min(100,Math.round(x.done/x.total*100)):null;
      return `<div class="sfjob ${x.state}"><span>${x.kind==='upload'?ic('arrowr',12):ic('back',12)}</span><b>${esc(x.name)}</b>
        <div class="sfbar"><i style="width:${x.state==='done'?100:pct||5}%"></i></div><span class="small dim">${fmtB(x.total?Math.min(x.done,x.total):x.done)}${x.total?' / '+fmtB(x.total):''}</span>
        <span class="small ${x.state==='failed'?'bad':x.state==='done'?'ok':''}">${x.state==='failed'?esc(x.error||'failed'):x.state}</span>${x.state==='running'?`<button class="btn ghost sm" data-sfc="${x.id}">${ic('x',11)}</button>`:''}</div>`}).join('');
    el.onclick=async e=>{const c=e.target.closest('[data-sfc]');if(c)await api('/api/lxfer',{op:'cancel',id:c.dataset.sfc}).catch(()=>{})};
    const run=mine.some(x=>x.state==='running');if(!run){clearInterval(SF.t);SF.t=null;if(SF.was){SF.was=false;sfLoad('l',SF.l.path);sfLoad('r',SF.r.path)}}else SF.was=true;return run};
  if(await draw())SF.t=setInterval(draw,1000)}
