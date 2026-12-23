// ---------- deployment center: every compose project and every Kubernetes deployment in one place ----------
const DPC={tab:'compose',q:'',idx:null,k8:{},cl:[],sel:new Set(),out:''};
async function openDeploy(){
  modal(`<div class="form dpm"><h3><span class="bigic" style="width:36px;height:36px;border-radius:11px">${ic('upload',18)}</span> Deployment Center</h3>
   <div class="row" style="gap:8px;align-items:center;flex-wrap:wrap"><nav class="ksub dptabs" id="dptabs"><a data-dt="compose">${ic('box',13)} Docker Compose</a><a data-dt="k8s">${ic('k8s',13)} Kubernetes</a></nav>
     <div class="search grow" style="min-width:200px"><span>${ic('search',14)}</span><input id="dpq" placeholder="Filter by name, server, image, namespace…" value="${esc(DPC.q)}" autocomplete="off"></div>
     <button class="btn ghost sm" id="dpre">${ic('restart',13)} Refresh</button></div>
   <div id="dpb" class="dpb"><div class="uisk"><i></i><i></i><i></i><i></i><span class="dim small"><span class="spin"></span> loading…</span></div></div>
   <pre id="dpout" class="wfout dpout ${DPC.out?'':'hidden'}">${esc(DPC.out)}</pre>
   <div class="row end" style="gap:8px;margin-top:10px"><span class="dim small grow" id="dpnote"></span><button class="btn ghost" id="mno">Close</button></div></div>`,'xwide');
  $('#mno').onclick=closeModal;
  $('#dptabs').onclick=e=>{const a=e.target.closest('[data-dt]');if(a){DPC.tab=a.dataset.dt;DPC.sel.clear();dpDraw();if(DPC.tab==='k8s')dpK8s()}};
  $('#dpq').oninput=e=>{DPC.q=e.target.value;dpDraw()};$('#dpre').onclick=()=>{DPC.idx=null;DPC.k8={};dpLoad(true)};
  dpLoad()}
async function dpLoad(force){
  if(!DPC.idx||force){try{DPC.idx=await api('/api/index',{force:!!force})}catch(e){toast(esc(e.message),'bad')}}
  try{DPC.cl=(await api('/api/k8s_clusters')).clusters.filter(c=>!c.hidden)}catch(_){DPC.cl=[]}
  dpDraw();if(DPC.tab==='k8s')dpK8s()}
function dpOut(t){DPC.out=t;const o=$('#dpout');if(!o)return;o.classList.toggle('hidden',!t);o.textContent=t;o.scrollTop=o.scrollHeight}
const dpHit=s=>{const q=DPC.q.toLowerCase().trim().split(/\s+/).filter(Boolean);return q.every(w=>s.toLowerCase().includes(w))};
function dpProjects(){const by={};for(const c of (DPC.idx&&DPC.idx.containers)||[]){if(!c.project)continue;const k=c.server+'\u0000'+c.project;
    (by[k]=by[k]||{server:c.server,project:c.project,cs:[]}).cs.push(c)}
  return Object.values(by).sort((a,b)=>byName(a.project,b.project)||byName(a.server,b.server))}
function dpDraw(){const el=$('#dpb');if(!el)return;$$('#dptabs [data-dt]').forEach(a=>a.classList.toggle('on',a.dataset.dt===DPC.tab));
  if(DPC.tab==='compose'){const P=dpProjects().filter(p=>dpHit(p.project+' '+p.server+' '+p.cs.map(c=>c.image+' '+c.name).join(' ')));
    $('#dpnote').textContent=S.fleet&&!HC?'Status check is off: only servers that are connected show their projects (Refresh checks all).':`${P.length} compose project${P.length==1?'':'s'}`;
    el.innerHTML=P.length?`<div class="dpbar"><label class="toggle"><input type="checkbox" id="dpall"><span></span>Select all</label><span class="grow"></span>
       <button class="btn sm" id="dpbulk" ${DPC.sel.size?'':'disabled'}>${ic('upload',12)} Redeploy selected (${DPC.sel.size})</button></div>
     <div class="gotab"><table><thead><tr><th></th><th>Project</th><th>Server</th><th>Containers</th><th>Images</th><th style="text-align:right">Actions</th></tr></thead><tbody>
     ${P.map(p=>{const k=p.server+'/'+p.project,run=p.cs.filter(c=>c.running).length,imgs=[...new Set(p.cs.map(c=>c.image.split('/').pop()))];
       return `<tr><td><input type="checkbox" data-dsel="${esc(k)}" ${DPC.sel.has(k)?'checked':''} style="width:auto"></td><td><b>${esc(p.project)}</b><div class="dim small mono" title="${esc((p.cs[0].workdir||''))}">${esc(p.cs[0].workdir||'')}</div></td>
         <td>${esc(p.server)}</td><td><b style="color:${run===p.cs.length?'var(--ok)':run?'var(--warn)':'var(--bad)'}">${run}</b><span class="dim"> / ${p.cs.length} running</span></td>
         <td class="small" style="white-space:normal;max-width:260px">${imgs.slice(0,4).map(esc).join(', ')}${imgs.length>4?' …':''}</td>
         <td style="text-align:right"><div class="row end" style="gap:4px"><button class="btn primary sm" data-dc="pull" data-k="${esc(k)}" title="docker compose pull, then up -d">${ic('upload',12)} Redeploy</button>
           <button class="btn sm" data-dc="edit" data-k="${esc(k)}" title="Edit the compose file (checked before saving)">${ic('edit',12)}</button><button class="btn sm" data-dc="up" data-k="${esc(k)}" title="docker compose up -d">Up</button><button class="btn sm" data-dc="recreate" data-k="${esc(k)}" title="up -d --force-recreate (whole project)">Recreate</button>
           <button class="icon-btn sm" data-dc="open" data-k="${esc(k)}" title="Open the server">${ic('arrowr',13)}</button></div></td></tr>`}).join('')}</tbody></table></div>`
     :`<div class="empty" style="padding:40px">${DPC.q?'Nothing matches':'No Docker Compose projects found on the checked servers.'}</div>`;
    const all=$('#dpall');if(all)all.onchange=()=>{P.forEach(p=>all.checked?DPC.sel.add(p.server+'/'+p.project):DPC.sel.delete(p.server+'/'+p.project));dpDraw()};
    el.onchange=e=>{const c=e.target.closest('[data-dsel]');if(c){c.checked?DPC.sel.add(c.dataset.dsel):DPC.sel.delete(c.dataset.dsel);const b=$('#dpbulk');if(b){b.disabled=!DPC.sel.size;b.innerHTML=`${ic('upload',12)} Redeploy selected (${DPC.sel.size})`}}};
    el.onclick=async e=>{const b=e.target.closest('[data-dc]');if(b){const p=dpProjects().find(x=>x.server+'/'+x.project===b.dataset.k);if(p)dpCompose(p,b.dataset.dc,b);return}
      if(e.target.closest('#dpbulk'))dpBulk()};
    return}
  // kubernetes
  const rows=[];for(const c of DPC.cl){const d=DPC.k8[c.id];if(d&&d.rows)d.rows.forEach(r=>rows.push({c,r}))}
  const R=rows.filter(({c,r})=>dpHit(kShort(c.name)+' '+r.ns+' '+r.name+' '+(r.x.ctrs||[]).map(x=>x[1]).join(' ')));
  const pend=DPC.cl.filter(c=>!DPC.k8[c.id]).length,errs=DPC.cl.filter(c=>DPC.k8[c.id]&&DPC.k8[c.id].error);
  $('#dpnote').innerHTML=`${R.length} deployment${R.length==1?'':'s'} in ${DPC.cl.length-pend-errs.length} cluster${DPC.cl.length==1?'':'s'}${pend?` · <span class="spin"></span> ${pend} loading`:''}${errs.length?` · <span class="kc-warn" title="${esc(errs.map(c=>kShort(c.name)+': '+DPC.k8[c.id].error).join('\n'))}">${errs.length} not reachable</span>`:''}`;
  el.innerHTML=R.length?`<div class="gotab"><table><thead><tr><th>Deployment</th><th>Cluster</th><th>Ready</th><th>Image</th><th style="text-align:right">Actions</th></tr></thead><tbody>
    ${R.map(({c,r},i)=>`<tr><td><b>${esc(r.name)}</b><div class="dim small">${esc(r.ns)}</div></td><td>${esc(kShort(c.name))}</td><td class="kc-${r.st||'dim'}">${esc(r.cells[0].v||r.cells[0])}</td>
      <td class="small mono" style="white-space:normal;max-width:300px">${(r.x.ctrs||[]).map(x=>`<div title="${esc(x[0])}">${esc(x[1])}</div>`).join('')}</td>
      <td style="text-align:right"><div class="row end" style="gap:4px"><button class="btn primary sm" data-dk="image" data-i="${i}">${ic('upload',12)} Set image</button><button class="btn sm" data-dk="restart" data-i="${i}">Restart</button>
        <button class="btn sm" data-dk="scale" data-i="${i}">Scale</button><button class="btn sm" data-dk="undo" data-i="${i}" title="kubectl rollout undo">Roll back</button></div></td></tr>`).join('')}</tbody></table></div>`
    :`<div class="empty" style="padding:40px">${pend?'<span class="spin"></span> loading deployments…':DPC.q?'Nothing matches':'No deployments found.'}</div>`;
  el.onclick=e=>{const b=e.target.closest('[data-dk]');if(b){const {c,r}=R[+b.dataset.i];dpK8Act(c,r,b.dataset.dk)}}}
async function dpK8s(){const todo=DPC.cl.filter(c=>!DPC.k8[c.id]);let i=0;
  const work=async()=>{while(i<todo.length){const c=todo[i++];try{const j=await raw('/api/k8s_list',{cid:c.id,kind:'deployments',ns:''});DPC.k8[c.id]=j.ok?j:{error:j.error||(j.need_sudo?'sudo password needed':'error')}}catch(e){DPC.k8[c.id]={error:e.message}}
    if(DPC.tab==='k8s')dpDraw()}};await Promise.all([work(),work(),work()])}
async function dpCompose(p,a,btn){const c=p.cs[0];
  if(a==='open'){closeModal();setPage('docker');wtOpen(p.server,'docker',true,{c:c.name});return}
  if(a==='edit'){const f=(p.cs.find(x=>x.files&&x.files.length)||{}).files;if(!f){toast('The compose file of this project is not known','bad');return}
    const path=f[0].startsWith('/')?f[0]:((c.workdir||'').replace(/\/$/,'')+'/'+f[0]);FB.server=p.server;FB.c=null;FB.q='';fbEdit(path,{name:path.split('/').pop()});return}
  const what={pull:'pull the images and redeploy (up -d)',up:'run up -d for',recreate:'recreate all containers of'}[a];
  closeModal();const ok=await confirmBox(`${what[0].toUpperCase()+what.slice(1)} <b>${esc(p.project)}</b> on <b>${esc(p.server)}</b>?`,a==='pull'?'Redeploy':a==='up'?'Up':'Recreate');openDeploy();if(!ok)return;
  dpOut(`$ docker compose ${a==='recreate'?'up -d --force-recreate':a==='pull'?'pull && up -d':'up -d'}   (${p.project} @ ${p.server})\n… running`);
  try{const j=await api('/api/compose',a==='recreate'?{server:p.server,name:c.name,cmd:'rebuild',opts:{service:false,build:false,recreate:true}}:{server:p.server,name:c.name,cmd:a});
    dpOut(DPC.out.replace(/… running$/,'')+(j.output||'')+`\n${j.rc?'✗ failed (exit '+j.rc+')':'✓ done'}`);toast(`${esc(p.project)}: ${j.rc?'failed':'deployed'}`,j.rc?'bad':'ok')}
  catch(e){dpOut(DPC.out+'\n'+e.message);toast(esc(e.message),'bad')}
  DPC.idx=null;dpLoad()}
async function dpBulk(){const P=dpProjects().filter(p=>DPC.sel.has(p.server+'/'+p.project));if(!P.length)return;
  closeModal();const ok=await confirmBox(`Redeploy (pull + up -d) <b>${P.length}</b> project${P.length==1?'':'s'}, one after another?<br><span class="small mono">${P.map(p=>esc(p.project+' @ '+p.server)).join('<br>')}</span>`,'Redeploy');openDeploy();if(!ok)return;
  let log='';for(const p of P){log+=`\n$ docker compose pull && up -d   (${p.project} @ ${p.server})\n`;dpOut(log.trim()+'\n… running');
    try{const j=await api('/api/compose',{server:p.server,name:p.cs[0].name,cmd:'pull'});log+=(j.output||'')+`\n${j.rc?'✗ failed':'✓ done'}\n`}catch(e){log+=e.message+'\n✗ failed\n'}dpOut(log.trim())}
  DPC.sel.clear();toast('Redeploy finished — see the output','ok');DPC.idx=null;dpLoad()}
async function dpK8Act(c,r,a){const base={cid:c.id,kind:'deployments',items:[{ns:r.ns,name:r.name}]},nm=`<b>${esc(r.ns)}/${esc(r.name)}</b> on <b>${esc(kShort(c.name))}</b>`;let extra={};
  closeModal();
  if(a==='image'){const ctrs=r.x.ctrs||[];if(!ctrs.length){openDeploy();return}
    const res=await new Promise(done=>{modal(`<div class="form"><h3>${ic('upload',18)} Set image</h3><p>${nm}</p>
      <label>Container</label><select id="dpc">${ctrs.map(x=>`<option value="${esc(x[0])}">${esc(x[0])}</option>`).join('')}</select>
      <label>New image</label><input id="dpi" class="mono" value="${esc(ctrs[0][1])}" spellcheck="false"><div class="dim small">Kubernetes rolls the pods over to the new image; <b>Roll back</b> undoes it.</div>
      <div class="row end" style="gap:8px;margin-top:12px"><button class="btn ghost" id="mno">Cancel</button><button class="btn primary" id="myes">${ic('upload',14)} Deploy</button></div></div>`);
      $('#dpc').onchange=()=>{$('#dpi').value=(ctrs.find(x=>x[0]===$('#dpc').value)||[])[1]||''};$('#mno').onclick=()=>{closeModal();done(null)};$('#myes').onclick=()=>{const v={container:$('#dpc').value,image:$('#dpi').value.trim()};closeModal();done(v)}});
    if(!res||!res.image){openDeploy();return}extra=res}
  else if(a==='scale'){const n=await kPrompt(`Scale ${esc(r.name)}`,'Replicas',String(r.x.replicas??1),'number');if(n==null||n===''){openDeploy();return}
    if(!/^\d+$/.test(n)||+n>1000){toast('Replicas: a number 0–1000','bad');openDeploy();return}extra={replicas:+n}}
  else if(!await confirmBox(`${a==='restart'?'Rollout restart':'Roll back'} ${nm}?`,a==='restart'?'Restart':'Roll back',a==='undo')){openDeploy();return}
  openDeploy();dpOut(`$ kubectl ${a==='image'?`set image deployment/${r.name} ${extra.container}=${extra.image}`:a==='scale'?`scale deployment/${r.name} --replicas=${extra.replicas}`:a==='restart'?`rollout restart deployment/${r.name}`:`rollout undo deployment/${r.name}`} -n ${r.ns}   (${kShort(c.name)})\n… running`);
  try{const j=await api('/api/k8s_action',{...base,op:a,...extra});dpOut(DPC.out.replace(/… running$/,'')+(j.output||'done')+'\n✓ done');toast(`${esc(r.name)}: done`,'ok')}
  catch(e){dpOut(DPC.out.replace(/… running$/,'')+e.message+'\n✗ failed');toast(esc(e.message),'bad')}
  delete DPC.k8[c.id];setTimeout(dpK8s,1500)}
