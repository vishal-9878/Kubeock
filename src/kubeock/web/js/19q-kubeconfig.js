// ---------- kubeconfig manager: add clusters, update certificates / server / token, split into one file per cluster ----------
const KC={v:null,q:'',open:{}};
const kcHome=p=>String(p||'').replace(/^\/(home|Users)\/[^/]+/,'~');
const kcDays=d=>d==null?'':d<0?`expired ${Math.ceil(-d)} d ago`:d<1?'expires today':`${Math.floor(d)} d left`;
const kcLv=d=>d==null?'':d<7?'bad':d<30?'warn':'ok';
async function openKubeconfig(){
  modal(`<div class="form kcfgm"><div class="kctop"><h3><span class="bigic" style="width:36px;height:36px;border-radius:11px">${ic('k8s',18)}</span> Kubeconfig <span class="dim small" style="font-weight:400" id="kcsub">clusters of this computer — add, update certificates, clean up</span></h3>
      <div class="kctopb"><button class="btn ghost sm" id="kcbk">${ic('archive',14)} Backups</button><button class="btn ghost sm" id="kcre">${ic('restart',14)} Refresh</button><button class="btn primary" id="kcadd">${ic('plus',14)} Add cluster</button></div></div>
    <div id="kcf"></div><div id="kcl"><div class="uisk"><i></i><i></i><i></i><i></i><span class="dim small"><span class="spin"></span> reading kubeconfig…</span></div></div>
    <div class="row" style="gap:8px;margin-top:12px;align-items:center"><span class="grow"></span><button class="btn ghost" id="kco">Close</button></div></div>`,'xwide');
  $('#kco').onclick=closeModal;$('#kcadd').onclick=kcAddForm;$('#kcbk').onclick=kcBackups;$('#kcre').onclick=()=>kcLoad(true);
  $('#kcl').onclick=kcClick;await kcLoad(true)}
async function kcLoad(force){try{KC.v=await api('/api/kubeconfig',{op:'list',force:!!force});AL.kc=KC.v.expiring}catch(e){if($('#kcl'))$('#kcl').innerHTML=`<div class="err">${esc(e.message)}</div>`;return}kcDraw()}
function kcAll(){return (KC.v?KC.v.files:[]).flatMap(f=>f.contexts.map(c=>({...c,path:f.path})))}
function kcDraw(){const el=$('#kcl');if(!el||!KC.v)return;const v=KC.v,all=kcAll(),q=KC.q.toLowerCase();
  const big=v.files.find(f=>!f.managed&&f.contexts.length>1&&f.writable);
  $('#kcsub').innerHTML=`${all.length} context${all.length===1?'':'s'} in ${v.files.filter(f=>f.exists).length} file${v.files.filter(f=>f.exists).length===1?'':'s'}${v.current?` · current <b>${esc(v.current)}</b>`:''}`;
  const exp=all.filter(c=>(c.cert&&c.cert.days<30)||(c.ca&&c.ca.days<30)).length,sh=all.filter(c=>c.shadowed.length||c.missing.length).length;
  let h='';
  if(big)h+=`<div class="kcban"><div class="kcbi">${ic('layers',18)}</div><div class="grow"><b>${esc(kcHome(big.path))} has ${big.contexts.length} clusters in one file</b><div class="dim small">Move each one into its own file in <code>${esc(kcHome(v.dir))}</code>: adding, updating or deleting a cluster then never touches the others. The file is backed up first, and Kubeock reads the folder automatically.</div></div>
      <button class="btn sm" data-kcsplit="${esc(big.path)}">${ic('layers',13)} Split into one file per cluster</button></div>`;
  if(v.dir_in_use)h+=`<details class="kcsh"><summary>${ic('term',13)} Use the folder <code>${esc(kcHome(v.dir))}</code> in your terminal too</summary><div class="dim small" style="margin:6px 0">Kubeock already reads it. For kubectl, k9s, helm… in your shell add this line to <code>~/.zshrc</code> or <code>~/.bashrc</code>:</div>
      <div class="kcline"><code>${esc(v.shell)}</code><button class="icon-btn sm" id="kccp" title="Copy">${ic('copy',13)}</button></div></details>`;
  h+=`<div class="toolbar" style="padding:8px 0"><div class="search" style="max-width:340px"><span>${ic('search',14)}</span><input id="kcq" placeholder="Filter by name, server, user…" value="${esc(KC.q)}" autocomplete="off"></div>
    ${exp?`<span class="kcchip warn">${ic('clock',12)} ${exp} certificate${exp>1?'s':''} expiring</span>`:''}${sh?`<span class="kcchip bad">${ic('alert',12)} ${sh} with problems</span>`:''}</div>`;
  for(const f of v.files){const rows=f.contexts.filter(c=>!q||[c.name,c.server,c.user,c.cluster,c.namespace].join(' ').toLowerCase().includes(q));
    if(q&&!rows.length)continue;if(!f.exists&&!f.managed&&!f.contexts.length&&v.files.length>1&&!q){h+=`<div class="kcfile miss"><span class="mono small">${esc(kcHome(f.path))}</span><span class="dim small">· not there</span></div>`;continue}
    h+=`<div class="kcfile"><div class="kcfh">${ic(f.managed?'file':'folder',13)}<span class="mono">${esc(kcHome(f.path))}</span>${f.managed?'':f===v.files[0]?'<span class="kctag">main</span>':'<span class="kctag" title="listed in your KUBECONFIG">KUBECONFIG</span>'}${f.writable?'':'<span class="kctag bad">read-only</span>'}<span class="dim small">${f.contexts.length} context${f.contexts.length===1?'':'s'}</span></div>
      ${f.error?`<div class="err small">${esc(f.error)}</div>`:''}
      ${rows.map(c=>kcRow(c,f)).join('')||(f.error?'':'<div class="dim small" style="padding:6px 12px">no contexts</div>')}</div>`}
  if(!all.length&&!v.files.some(f=>f.error))h+=`<div class="empty ecard"><div class="bigic">${ic('k8s',22)}</div><b>No clusters in your kubeconfig yet</b><div class="emsg">Add one by pasting its kubeconfig (what <code>kubeadm</code>, k3s, Rancher or your cloud gives you) or choosing the file.</div></div>`;
  el.innerHTML=h;const qi=$('#kcq');qi.oninput=e=>{KC.q=e.target.value;const p=e.target.selectionStart;kcDraw();const i=$('#kcq');i.focus();i.setSelectionRange(p,p)};
  $('#kccp')&&($('#kccp').onclick=()=>navigator.clipboard?.writeText(v.shell).then(()=>toast('Copied — paste it into ~/.zshrc','ok')))}
function kcRow(c,f){const cd=c.cert&&c.cert.days,ad=c.ca&&c.ca.days,worst=[cd,ad].filter(x=>x!=null).sort((a,b)=>a-b)[0];
  const probs=[...c.missing.map(m=>`${m} entry missing`),...c.shadowed.map(s=>`${s.kind} “${s.name}” is ignored: kubectl uses the one in ${kcHome(s.winner)}`)];
  const st=probs.length?'bad':worst!=null?kcLv(worst):'ok',id=esc(f.path+'\n'+c.name);
  return `<div class="kcr ${st}"><span class="ddot ${st}"></span><div class="kcn"><b>${esc(c.name)}</b>${c.current?'<span class="kctag ok">current</span>':''}${c.namespace?`<span class="dim small">ns ${esc(c.namespace)}</span>`:''}
      <div class="dim small mono kcsrv">${esc(c.server||'—')}${c.insecure?' <span class="kctag warn" title="TLS certificate of the server is not checked">insecure</span>':''}</div></div>
    <div class="kca"><span class="small">${esc(c.auth.label)}</span>${c.auth.renews?'<span class="dim small">renews itself</span>':''}<span class="dim small">user ${esc(c.user)}</span></div>
    <div class="kcx">${c.cert?`<span class="kcexp ${kcLv(cd)}" title="client certificate ${esc(c.cert.subject)} · until ${esc(new Date(c.cert.not_after*1000).toLocaleDateString())}">cert ${kcDays(cd)}</span>`:''}${c.ca?`<span class="kcexp ${kcLv(ad)} dim2" title="CA until ${esc(new Date(c.ca.not_after*1000).toLocaleDateString())}">CA ${kcDays(ad)}</span>`:''}</div>
    <div class="kcb"><button class="btn sm ghost" data-kcping="${id}" title="Connect to the cluster with this entry">Test</button>${c.current?'':`<button class="btn sm ghost" data-kcuse="${id}" title="Make it kubectl's current context">Use</button>`}
      <button class="icon-btn sm" data-kced="${id}" title="Update server, certificates, token…">${ic('edit',13)}</button><button class="icon-btn sm" data-kcdel="${id}" title="Delete this context">${ic('trash',13)}</button></div>
    <div class="kcping" data-kcpr="${id}"></div>
    ${probs.length?`<div class="kcprob">${probs.map(p=>`<div>${ic('alert',11)} ${esc(p)}</div>`).join('')}</div>`:''}</div>`}
function kcKey(s){const i=s.indexOf('\n');return [s.slice(0,i),s.slice(i+1)]}
async function kcClick(e){const b=e.target.closest('button');if(!b)return;
  if(b.dataset.kcsplit){if(!sure2(b,'Move every context into its own file? The file is backed up first.'))return;b.disabled=true;
    try{const j=await api('/api/kubeconfig',{op:'split',path:b.dataset.kcsplit});toast(`Split into ${j.made.length} files in <b>${esc(kcHome(KC.v.dir))}</b>`,'ok',6000);kcChanged()}catch(er){toast(esc(er.message),'bad');b.disabled=false}return}
  const key=b.dataset.kcping||b.dataset.kcuse||b.dataset.kced||b.dataset.kcdel;if(!key)return;const [path,ctx]=kcKey(key),c=kcAll().find(x=>x.path===path&&x.name===ctx);
  if(b.dataset.kcping){const r=[...document.querySelectorAll('[data-kcpr]')].find(x=>x.dataset.kcpr===key);b.disabled=true;r.innerHTML='<span class="spin"></span> connecting…';
    try{const j=await api('/api/kubeconfig',{op:'ping',path,ctx});r.innerHTML=j.ok?`<span class="kcok" title="${esc(j.note||'')}">${ic('check',12)} ${esc(j.version||'connected')} · ${j.ms} ms</span>`:`<span class="kcbad" title="${esc(j.error)}">${ic('x',12)} ${esc(j.error.length>160?j.error.slice(0,160)+'…':j.error)}</span>`}catch(er){r.innerHTML=`<span class="kcbad">${esc(er.message)}</span>`}b.disabled=false}
  if(b.dataset.kcuse){try{await api('/api/kubeconfig',{op:'use',ctx});toast(`kubectl now uses <b>${esc(ctx)}</b>`,'ok');kcChanged()}catch(er){toast(esc(er.message),'bad')}}
  if(b.dataset.kced)kcEdit(c);
  if(b.dataset.kcdel){if(!sure2(b,`Delete ${ctx}? A backup is kept.`))return;
    try{const j=await api('/api/kubeconfig',{op:'delete',path,ctx});toast(`Deleted <b>${esc(ctx)}</b>${j.removed_file?' and its file':''} · backup kept`,'ok');kcChanged()}catch(er){toast(esc(er.message),'bad')}}}
function kcChanged(){$('#kcf').innerHTML='';kcLoad(true);try{if(typeof K!=='undefined'){K.info={};if(S.view==='k8s'&&!K.cid)k8Home()}}catch(_){}}
// a textarea that can also be filled from a file
const kcPem=(id,label,ph)=>`<label>${label}</label><div class="kcpem"><textarea id="${id}" rows="3" spellcheck="false" placeholder="${ph}"></textarea><label class="btn sm ghost kcfb">${ic('folder',12)} File…<input type="file" data-kcfile="${id}" class="hidden"></label></div>`;
function kcFiles(root){root.querySelectorAll('[data-kcfile]').forEach(i=>i.onchange=async()=>{const f=i.files[0];if(!f)return;if(f.size>2e6)return toast('That file is too big','bad');$('#'+i.dataset.kcfile).value=await f.text();i.value='';$('#'+i.dataset.kcfile).dispatchEvent(new Event('input'))})}
function kcEdit(c){const el=$('#kcf'),cert=c.auth.kind==='cert';
  el.innerHTML=`<div class="kcform"><div class="kcfh2"><b style="white-space:nowrap">${ic('edit',14)} ${esc(c.name)}</b><span class="dim small mono" style="word-break:break-all">${esc(kcHome(c.path))}</span><span class="grow"></span><button class="icon-btn sm" id="kcfx">${ic('x',13)}</button></div>
    <div class="dim small">Leave a field empty to keep it. The file is backed up before saving.</div>
    <div class="kcg"><div><label>Context name</label><div class="row" style="gap:6px"><input id="kcnm" value="${esc(c.name)}" spellcheck="false" style="flex:1;min-width:0"><button class="btn sm ghost" id="kcrn">Rename</button></div></div>
      <div><label>Default namespace</label><input id="kcns" value="${esc(c.namespace)}" placeholder="default" spellcheck="false"></div>
      <div class="full"><label>Server URL ${c.shared_cluster?`<span class="kctag warn" title="cluster entry “${esc(c.cluster)}” is used by other contexts in this file">shared with other contexts</span>`:''}</label><input id="kcsv" value="${esc(c.server)}" placeholder="https://10.0.0.1:6443" spellcheck="false"></div>
      <div class="full">${kcPem('kcca','CA certificate (of the cluster)'+(c.ca?` <span class="dim small">now: ${kcDays(c.ca.days)}</span>`:''),'-----BEGIN CERTIFICATE-----  (ca.crt)')}</div></div>
    <div class="kcsec2"><b class="small">Credentials of user “${esc(c.user)}”</b> <span class="dim small">${esc(c.auth.label)}${c.shared_user?' · also used by other contexts in this file':''}</span></div>
    ${c.auth.renews?`<div class="note small">This user logs in through ${esc(c.auth.label.replace(/^.*?: /,''))}, which renews its credentials itself — nothing to update here. Run your cloud CLI again (for example <code>aws eks update-kubeconfig</code>) if it stopped working.</div>`:''}
    <div class="kcg"><div class="full ${cert||!c.auth.renews?'':'hidden'}" id="kccertw">${kcPem('kccrt','New client certificate'+(c.cert?` <span class="dim small">now: ${kcDays(c.cert.days)}</span>`:''),'-----BEGIN CERTIFICATE-----  (client.crt)')}${kcPem('kckey','Its private key','-----BEGIN … PRIVATE KEY-----  (client.key)')}</div>
      <div class="full"><label>${c.auth.kind==='token'?'New token':'Or switch to a token'} <span class="dim small">(replaces the user's current login)</span></label><input id="kctok" type="password" autocomplete="off" spellcheck="false" placeholder="${c.auth.kind==='token'?'paste the new token':'service-account or OIDC token'}"></div></div>
    <div class="row" style="gap:8px;margin-top:10px;align-items:center"><span class="grow err small" id="kcfe"></span><button class="btn ghost" id="kcfc">Cancel</button><button class="btn primary" id="kcsave">${ic('check',14)} Save changes</button></div></div>`;
  kcFiles(el);el.scrollIntoView({block:'start',behavior:'smooth'});const close=()=>{el.innerHTML=''};$('#kcfx').onclick=close;$('#kcfc').onclick=close;
  $('#kcrn').onclick=async()=>{const n=$('#kcnm').value.trim();if(!n||n===c.name)return;try{await api('/api/kubeconfig',{op:'rename',path:c.path,ctx:c.name,new:n});toast(`Renamed to <b>${esc(n)}</b>`,'ok');kcChanged()}catch(er){$('#kcfe').textContent=er.message}};
  $('#kcsave').onclick=async()=>{const b=$('#kcsave'),d={op:'update',path:c.path,ctx:c.name,ca:$('#kcca').value,cert:$('#kccrt').value,key:$('#kckey').value,token:$('#kctok').value};
    if($('#kcsv').value.trim()!==c.server)d.server=$('#kcsv').value.trim();if($('#kcns').value.trim()!==c.namespace)d.namespace=$('#kcns').value.trim();
    if(d.token&&c.auth.kind!=='token'&&!sure2(b,'The user will log in with this token instead of its '+c.auth.label+'.'))return;
    b.disabled=true;$('#kcfe').textContent='';try{const j=await api('/api/kubeconfig',d);toast(`Updated ${esc(j.done.join(', '))} of <b>${esc(c.name)}</b> · backup kept`,'ok',5000);kcChanged()}catch(er){$('#kcfe').textContent=er.message;b.disabled=false}}}
function kcAddForm(){const el=$('#kcf'),v=KC.v||{};let chk=null;
  el.innerHTML=`<div class="kcform"><div class="kcfh2"><b>${ic('plus',14)} Add a cluster</b><span class="grow"></span><button class="icon-btn sm" id="kcfx">${ic('x',13)}</button></div>
    ${kcPem('kcin','Kubeconfig of the new cluster','paste it here (apiVersion: v1 … clusters: … users: … contexts: …), or choose the file')}
    <div id="kcchk"></div>
    <div class="kcmode"><label class="kcradio"><input type="radio" name="kcmode" value="file" checked><div><b>Its own file</b> <span class="kctag ok">recommended</span><div class="dim small">saved in <code>${esc(kcHome(v.dir||'~/.kube/configs'))}</code> — easy to update or remove later, other clusters are never touched</div></div></label>
      <label class="kcradio"><input type="radio" name="kcmode" value="merge"><div><b>Into ${esc(kcHome(((v.files||[])[0]||{}).path||'~/.kube/config'))}</b><div class="dim small">merged into your main file (backed up first)</div></div></label></div>
    <div class="row" style="gap:8px;margin-top:10px;align-items:center"><span class="grow err small" id="kcfe"></span><button class="btn ghost" id="kcfc">Cancel</button><button class="btn primary" id="kcsave" disabled>${ic('plus',14)} Add</button></div></div>`;
  kcFiles(el);el.scrollIntoView({block:'start',behavior:'smooth'});const close=()=>{el.innerHTML=''};$('#kcfx').onclick=close;$('#kcfc').onclick=close;
  const ren=()=>{const r={};el.querySelectorAll('[data-kcren]').forEach(i=>{if(i.value.trim()&&i.value.trim()!==i.dataset.kcren)r[i.dataset.kcren]=i.value.trim()});return r};
  let tm=null;const check=async()=>{const txt=$('#kcin').value;$('#kcfe').textContent='';if(!txt.trim()){$('#kcchk').innerHTML='';$('#kcsave').disabled=true;return}
    try{chk=await api('/api/kubeconfig',{op:'check',content:txt,renames:ren()})}catch(er){chk=null;$('#kcchk').innerHTML=`<div class="err small">${esc(er.message)}</div>`;$('#kcsave').disabled=true;return}
    const keep=ren();$('#kcchk').innerHTML=`<div class="kcprev">${chk.contexts.map(c=>{const orig=Object.keys(keep).find(k=>keep[k]===c.name)||c.name;return `<div class="kcpr ${c.exists?'bad':''}"><span class="ddot ${c.exists?'bad':'ok'}"></span>
        <div class="grow"><div class="row" style="gap:6px;align-items:center"><span class="dim small">context</span><input data-kcren="${esc(orig)}" value="${esc(c.name)}" spellcheck="false" style="max-width:260px">${c.exists?'<span class="kcbad small">this name is taken — choose another</span>':''}</div>
        <div class="dim small mono">${esc(c.server)} · ${esc(c.auth)}${c.cert?` · cert ${kcDays(c.cert.days)}`:''}</div></div></div>`}).join('')}
      ${chk.auto.length?`<div class="dim small" style="margin-top:4px">${ic('info',11)} Renamed so they don't clash with entries you already have (kubectl would silently use the old ones): ${chk.auto.map(a=>`${a.kind} <code>${esc(a.old)}</code> → <code>${esc(a.new)}</code>`).join(', ')}</div>`:''}</div>`;
    el.querySelectorAll('[data-kcren]').forEach(i=>i.oninput=()=>{clearTimeout(tm);tm=setTimeout(check,500)});$('#kcsave').disabled=!!chk.conflicts.length};
  $('#kcin').oninput=()=>{clearTimeout(tm);tm=setTimeout(check,400)};
  $('#kcsave').onclick=async()=>{const b=$('#kcsave');b.disabled=true;$('#kcfe').textContent='';
    try{const j=await api('/api/kubeconfig',{op:'add',content:$('#kcin').value,renames:ren(),mode:el.querySelector('[name=kcmode]:checked').value});
      toast(`Added <b>${esc(j.contexts.join(', '))}</b> to ${esc(kcHome(j.path))}`,'ok',6000);kcChanged()}catch(er){$('#kcfe').textContent=er.message;b.disabled=false}}}
async function kcBackups(){const el=$('#kcf');el.innerHTML=`<div class="kcform"><div class="dim"><span class="spin"></span> loading backups…</div></div>`;let L;
  try{L=(await api('/api/kubeconfig',{op:'history'})).backups}catch(e){el.innerHTML=`<div class="err">${esc(e.message)}</div>`;return}
  const when=ts=>{const m=ts.match(/^(\d{4})(\d\d)(\d\d)-(\d\d)(\d\d)(\d\d)/);return m?new Date(+m[1],m[2]-1,+m[3],+m[4],+m[5],+m[6]).toLocaleString([],{dateStyle:'medium',timeStyle:'short'}):ts};
  el.innerHTML=`<div class="kcform"><div class="kcfh2"><b>${ic('archive',14)} Backups</b><span class="dim small">taken before every change · last 15 per file</span><span class="grow"></span><button class="icon-btn sm" id="kcfx">${ic('x',13)}</button></div>
    ${L.length?`<div class="kcbkl">${L.map(b=>`<div class="kcbk"><span class="small">${esc(when(b.ts))}</span><span class="mono small">${esc(kcHome(b.path))}</span>${b.gone?'<span class="kctag warn">file removed</span>':''}<span class="dim small grow">${esc(b.why)}</span><button class="btn sm ghost" data-kcrs="${esc(b.id)}">Restore</button></div>`).join('')}</div>`
      :'<div class="dim small" style="padding:8px 2px">No backups yet — one is made automatically before every change.</div>'}</div>`;
  $('#kcfx').onclick=()=>{el.innerHTML=''};
  el.querySelectorAll('[data-kcrs]').forEach(b=>b.onclick=async()=>{if(!sure2(b,'Put this version back? The current file is backed up first.'))return;
    try{const j=await api('/api/kubeconfig',{op:'restore',id:b.dataset.kcrs});toast(`Restored ${esc(kcHome(j.path))}`,'ok');kcChanged()}catch(er){toast(esc(er.message),'bad')}})}
