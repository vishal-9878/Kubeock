// ---------- Kubernetes (Lens-like) ----------
const K={clusters:[],info:{},cid:null,kind:'overview',ns:'',q:'',data:null,sel:null,pick:new Set(),timer:null,nsList:[],sort:null,live:true,
  showHidden:false,kubectl:true,helm:false,known:[],cfilter:'',seq:0,busy:false,cr:null,cm:null,yorig:'',logT:null};
const KNAV=[['Cluster',[['overview','Overview','globe'],['nodes','Nodes','server'],['namespaces','Namespaces','folder'],['events','Events','alert']]],
 ['Workloads',[['pods','Pods','box'],['deployments','Deployments','layers'],['daemonsets','DaemonSets','layers'],['statefulsets','StatefulSets','layers'],
   ['replicasets','ReplicaSets','layers'],['replicationcontrollers','Replication Controllers','layers'],['jobs','Jobs','play'],['cronjobs','CronJobs','clock']]],
 ['Config',[['configmaps','ConfigMaps','file'],['secrets','Secrets','lock'],['resourcequotas','Resource Quotas','disk'],['limitranges','Limit Ranges','disk'],
   ['hpa','HPA','up'],['pdb','Pod Disruption Budgets','shield'],['priorityclasses','Priority Classes','list'],['runtimeclasses','Runtime Classes','list'],['leases','Leases','clock'],
   ['mutatingwebhooks','Mutating Webhooks','code'],['validatingwebhooks','Validating Webhooks','code']]],
 ['Network',[['services','Services','globe'],['endpoints','Endpoints','globe'],['endpointslices','Endpoint Slices','globe'],['ingresses','Ingresses','globe'],['ingressclasses','Ingress Classes','globe'],['networkpolicies','Network Policies','shield']]],
 ['Storage',[['pvc','Persistent Volume Claims','disk'],['pv','Persistent Volumes','disk'],['storageclasses','Storage Classes','disk']]],
 ['Access control',[['serviceaccounts','Service Accounts','lock'],['roles','Roles','lock'],['clusterroles','Cluster Roles','lock'],['rolebindings','Role Bindings','lock'],['clusterrolebindings','Cluster Role Bindings','lock']]],
 ['Helm',[['helm','Releases','k8s']]],['Custom resources',[['crds','Definitions','code']]],['Port forwarding',[['pf','Port forwards','globe']]]];
const KT=Object.fromEntries(KNAV.flatMap(([,a])=>a.map(([k,t,i])=>[k,{t,i}])));
const KOBJ={pods:'Pod',deployments:'Deployment',daemonsets:'DaemonSet',statefulsets:'StatefulSet',replicasets:'ReplicaSet',jobs:'Job',cronjobs:'CronJob',
  configmaps:'ConfigMap',secrets:'Secret',services:'Service',ingresses:'Ingress',nodes:'Node',namespaces:'Namespace',pvc:'PersistentVolumeClaim',pv:'PersistentVolume',
  hpa:'HorizontalPodAutoscaler',endpoints:'Endpoints',networkpolicies:'NetworkPolicy',serviceaccounts:'ServiceAccount',storageclasses:'StorageClass',
  replicationcontrollers:'ReplicationController',endpointslices:'EndpointSlice',leases:'Lease',runtimeclasses:'RuntimeClass',mutatingwebhooks:'MutatingWebhookConfiguration',validatingwebhooks:'ValidatingWebhookConfiguration'};
const KIND_OF={Pod:'pods',Deployment:'deployments',DaemonSet:'daemonsets',StatefulSet:'statefulsets',ReplicaSet:'replicasets',Job:'jobs',CronJob:'cronjobs',
  ConfigMap:'configmaps',Secret:'secrets',Service:'services',Ingress:'ingresses',Node:'nodes',Namespace:'namespaces',PersistentVolumeClaim:'pvc',PersistentVolume:'pv',
  HorizontalPodAutoscaler:'hpa',Endpoints:'endpoints',NetworkPolicy:'networkpolicies',ServiceAccount:'serviceaccounts',StorageClass:'storageclasses',
  ReplicationController:'replicationcontrollers',EndpointSlice:'endpointslices',Lease:'leases',RuntimeClass:'runtimeclasses'};
const lsg=k=>{try{return localStorage.getItem(k)}catch(_){return null}},lss=(k,v)=>{try{localStorage.setItem(k,v)}catch(_){}};
const kShort=n=>n.startsWith('arn:')?n.split('/').pop():n.startsWith('gke_')?n.split('_').pop():n;
const kCl=()=>K.clusters.find(c=>c.id===K.cid)||{name:'',id:''};
function kAgo(t){if(!t)return'';let s=Math.max(0,Date.now()/1000-t);return kDur(s)}
function kDur(s){s=Math.round(s);if(s<60)return s+'s';const m=Math.floor(s/60);if(m<60)return m+'m';const h=Math.floor(m/60);if(h<48)return h+'h'+(h<10&&m%60?` ${m%60}m`:'');return Math.floor(h/24)+'d'}
function kCell(c){if(c==null||c==='')return'';if(typeof c!=='object')return esc(c);
  if(c.t!==undefined)return c.t?kAgo(c.t):'';if(c.dur!==undefined)return kDur(c.dur);
  if(c.dots)return `<span class="kdots">${c.dots.map(([n,cl,t])=>`<i class="${esc(cl)}" title="${esc(n+': '+t)}"></i>`).join('')}</span>`;
  if(c.go)return `<a class="klink" data-go="${esc(JSON.stringify(c.go))}" title="${esc(c.tip||('Open '+c.v))}">${esc(c.v)}</a>`;
  if(c.bar!==undefined){const p=c.bar;return p==null?esc(c.v):`<span class="kbar"${c.tip?` title="${esc(c.tip)}"`:''}><i><b style="width:${clamp(p)}%;background:${pgrad(p)}"></b></i>${esc(c.v)}</span>`}
  return `<span class="kc-${c.c||''}"${c.tip?` title="${esc(c.tip)}"`:''}>${esc(c.v)}</span>`}
function kSortVal(c){if(c==null)return'';if(typeof c==='object'){if(c.t!==undefined)return -(c.t||0);if(c.dur!==undefined)return c.dur;if(c.bar!==undefined)return c.bar??-1;c=c.v}
  const n=parseFloat(c);return isNaN(n)?String(c).toLowerCase():n}
function kStop(){clearInterval(K.timer);K.timer=null;clearInterval(K.logT);K.logT=null}
window.k8Leave=()=>{kStop();$('#k8d')&&$('#k8d').classList.add('hidden');$('#k8bulk').classList.add('hidden')};

// ---- cluster list ----
async function k8Home(){setView('k8s');renderPTabs();kStop();K.cid=null;K.sel=null;K.pick.clear();$('#k8d').classList.add('hidden');$('#k8bulk').classList.add('hidden');
  $('#k8v').innerHTML=`<div class="k8home">${pageHead('k8s','Kubernetes clusters','','<span class="spin"></span> reading kubeconfig…')}<div class="kgrid">${'<div class="sk" style="height:150px"></div>'.repeat(4)}</div></div>`;
  let j;try{j=await api('/api/k8s_clusters')}catch(e){$('#k8v').innerHTML=`<div class="k8home"><div class="note bad">${esc(e.message)}</div></div>`;return}
  if(S.view!=='k8s')return;
  Object.assign(K,{clusters:j.clusters,kubectl:j.kubectl,helm:j.helm,known:j.known});renderK8Home();if(!OD)k8Infos()}
// status summary above the cards; a chip filters the cards to that status
const kGroup=st=>st==='ok'?'ok':st==='warn'||st==='lock'?'warn':st==='bad'?'bad':'wait';
function kSummary(){const el=$('#ksum');if(!el)return;const cs=K.clusters.filter(c=>K.showHidden||!c.hidden),n={ok:0,warn:0,bad:0,wait:0};
  cs.forEach(c=>n[kGroup(kState(K.info[c.id]))]++);
  const chip=(k,l)=>n[k]||K.sfilter===k?`<button class="ksc ${k} ${K.sfilter===k?'on':''}" data-ks="${k}"><i></i><b>${n[k]}</b> ${l}</button>`:'';
  el.innerHTML=chip('ok','healthy')+chip('warn','limited')+chip('bad','unreachable')+(n.wait&&!OD?`<span class="ksc wait"><span class="spin"></span> ${n.wait} checking</span>`:'');kVerSel();
  el.querySelectorAll('[data-ks]').forEach(b=>b.onclick=()=>{K.sfilter=K.sfilter===b.dataset.ks?'':b.dataset.ks;renderK8Home()})}
function renderK8Home(){
  const all=K.clusters,hid=all.filter(c=>c.hidden).length,f=K.cfilter.toLowerCase();
  const fav=kFavs(),vis=all.filter(c=>(K.showHidden||!c.hidden)&&(!f||(c.name+' '+c.sub).toLowerCase().includes(f))&&(!K.sfilter||kGroup(kState(K.info[c.id]))===K.sfilter)
      &&(!K.ffav||fav.has(c.id))&&(!K.vfilter||kMinor(K.info[c.id]&&K.info[c.id].version)===K.vfilter))
    .map((c,i)=>[c,i]).sort((a,b)=>(fav.has(b[0].id)-fav.has(a[0].id))||a[1]-b[1]).map(x=>x[0]);
  $('#k8v').innerHTML=`<div class="k8home">${pageHead('k8s','Kubernetes clusters',all.length,`From your kubeconfig${K.clusters.some(c=>c.type==='ssh')?' and servers over SSH':''}${K.kubectl?'':' · <span class="kc-warn">kubectl not found on this computer</span>'}`,
      `<button class="btn ghost" id="k8kc" title="Add clusters, update certificates, clean up your kubeconfig">${ic('edit',15)} Manage kubeconfig</button><button class="btn primary" id="k8add">${ic('plus',15)} Add cluster from a server</button>`)}
    ${!K.kubectl?`<div class="note warn" style="margin-bottom:14px">kubectl is not installed on this computer, so clusters from your kubeconfig can't be shown. Install kubectl, or add a server that runs kubectl / k3s / microk8s with <b>Add cluster from a server</b>.</div>`:''}
    <div class="toolbar" style="padding:0 0 16px"><div class="search" style="max-width:420px"><span>${ic('search',15)}</span><input id="k8cq" placeholder="Filter clusters…" value="${esc(K.cfilter)}" autocomplete="off"></div><div class="ksum" id="ksum"></div>${fav.size||K.ffav?`<button class="ksc fav ${K.ffav?'on':''}" id="k8ff" title="Show only your favourite clusters">${ic('star',12)} <b>${fav.size}</b> favourites</button>`:''}<select id="k8ver" class="ksel" title="Filter by Kubernetes version"></select><span class="grow"></span>
      ${hid?`<label class="toggle"><input type="checkbox" id="k8sh" ${K.showHidden?'checked':''}><span></span>Show hidden (${hid})</label>`:''}
      <div class="seg kvseg" id="k8vw" title="Show clusters as cards or as a list"><button data-v="grid" class="${kList()?'':'on'}" title="Cards">${ic('grid',14)}</button><button data-v="list" class="${kList()?'on':''}" title="List">${ic('list',14)}</button></div>
      <button class="btn ghost" id="k8rel">${ic('restart',15)} Refresh</button></div>
    <div class="kgrid${kList()?' klist':''}">${vis.length&&kList()?'<div class="klh"><span></span><span>Cluster</span><span>Namespace</span><span>Pods</span><span>Version · nodes · health</span><span></span></div>':''}${vis.map((c,i)=>kCard(c,i)).join('')||(f?`<div class="empty ecard"><div class="bigic">${ic('search',22)}</div><b>No clusters match “${esc(f)}”</b><div>Try a different filter.</div></div>`
      :`<div class="empty ecard"><div class="bigic">${ic('k8s',22)}</div><b>No Kubernetes clusters yet</b>
        <div class="emsg">Kubeock shows every context of your kubeconfig (<code>~/.kube/config</code>) here. A server that runs kubectl, k3s or microk8s can be added too — Kubeock talks to it over SSH.</div>
        <div class="eacts"><button class="btn primary" data-k8e="kc">${ic('plus',15)} Add from a kubeconfig</button><button class="btn ghost" data-k8e="add">${ic('plus',15)} Add cluster from a server</button><button class="btn ghost" data-k8e="rel">${ic('restart',15)} Check kubeconfig again</button></div></div>`)}</div></div>`;
  document.querySelectorAll('[data-k8e]').forEach(b=>b.onclick=()=>{if(b.dataset.k8e==='kc')PW().openKubeconfig();else if(b.dataset.k8e==='add')k8AddSsh();else{K.info={};k8Home()}});
  $('#k8add').onclick=k8AddSsh;$('#k8kc').onclick=()=>PW().openKubeconfig();$('#k8rel').onclick=()=>{K.info={};k8Home()};kSummary();
  $('#k8cq').oninput=e=>{K.cfilter=e.target.value;const p=e.target.selectionStart;renderK8Home();const i=$('#k8cq');i.focus();i.setSelectionRange(p,p)};
  $('#k8sh')&&($('#k8sh').onchange=e=>{K.showHidden=e.target.checked;renderK8Home();k8Infos()});
  $('#k8ff')&&($('#k8ff').onclick=()=>{K.ffav=!K.ffav;renderK8Home()});
  $('#k8ver').onchange=e=>{K.vfilter=e.target.value;renderK8Home()};
  $$('#k8vw [data-v]').forEach(x=>x.onclick=()=>{try{localStorage.setItem('kubeock.k8view',x.dataset.v)}catch(_){}renderK8Home()});
  renderK8HomeWire()}
// drag the right edge of a column header to resize it; double-click the edge to reset (widths kept per kind)
function colResize(tb,key){if(!tb)return;let W={};try{W=JSON.parse(localStorage.getItem(key)||'{}')}catch(_){}
  tb.classList.add('rsz');
  tb.querySelectorAll('th[data-s]').forEach(th=>{const id=th.dataset.s;if(W[id])th.style.width=th.style.minWidth=th.style.maxWidth=W[id]+'px';
    const h=document.createElement('span');h.className='colrs';h.title='Drag to resize · double-click to reset';th.appendChild(h);
    h.onclick=e=>e.stopPropagation();
    h.ondblclick=e=>{e.stopPropagation();delete W[id];th.style.width=th.style.minWidth=th.style.maxWidth='';try{localStorage.setItem(key,JSON.stringify(W))}catch(_){}};
    h.onpointerdown=e=>{e.preventDefault();e.stopPropagation();h.setPointerCapture(e.pointerId);const x0=e.clientX,w0=th.getBoundingClientRect().width;document.body.classList.add('colrsing');
      h.onpointermove=ev=>{const w=Math.max(48,Math.min(900,Math.round(w0+ev.clientX-x0)));th.style.width=th.style.minWidth=th.style.maxWidth=w+'px';W[id]=w};
      h.onpointerup=h.onpointercancel=()=>{h.onpointermove=null;document.body.classList.remove('colrsing');try{localStorage.setItem(key,JSON.stringify(W))}catch(_){}}}})}
// favourites (this computer only), kubectl terminal, version filter
const kList=()=>{try{return localStorage.getItem('kubeock.k8view')==='list'}catch(_){return false}};
const kFavs=()=>{try{return new Set(JSON.parse(localStorage.getItem('kubeock.k8fav')||'[]'))}catch(_){return new Set()}};
function kFavToggle(cid){const f=kFavs();f.has(cid)?f.delete(cid):f.add(cid);try{localStorage.setItem('kubeock.k8fav',JSON.stringify([...f]))}catch(_){}}
function k8Shell(c){if(!c||!c.id)return;openTerm(kShort(c.name),{container:'kubectl',k8s:{cid:c.id,shell:1}})}
const kMinor=v=>{const m=String(v||'').match(/v?(\d+)\.(\d+)/);return m?`v${m[1]}.${m[2]}`:''};
function kVerSel(){const el=$('#k8ver');if(!el)return;const n={};
  K.clusters.filter(c=>K.showHidden||!c.hidden).forEach(c=>{const m=kMinor(K.info[c.id]&&K.info[c.id].version);if(m)n[m]=(n[m]||0)+1});
  const vs=Object.keys(n).sort((a,b)=>b.localeCompare(a,undefined,{numeric:true}));if(K.vfilter&&!n[K.vfilter])vs.unshift(K.vfilter);
  const h=`<option value="">All versions</option>`+vs.map(v=>`<option value="${esc(v)}" ${v===K.vfilter?'selected':''}>${esc(v)} (${n[v]||0})</option>`).join('');
  if(el.dataset.h!==h){el.dataset.h=h;el.innerHTML=h}el.style.display=vs.length>1||K.vfilter?'':'none'}
// ---- cluster cards: provider badge, short names, status chip, nodes meter ----
const KPROV=[[/arn:aws:eks|-eks-|\.eks\.amazonaws/i,'EKS','eks'],[/gke_|-gke\.|\.gke\./i,'GKE','gke'],[/azmk8s|\baks\b/i,'AKS','aks'],[/\+rke2|rke2/i,'RKE2','rke'],
  [/\+k3s|k3s/i,'K3s','k3s'],[/minikube/i,'minikube','mk'],[/^kind-|kind-/i,'kind','kind'],[/microk8s/i,'MicroK8s','mk8s'],[/docker-desktop/i,'Docker','dd'],[/openshift|ocp/i,'OpenShift','ocp']];
function kProv(c,inf){const t=[c.name,c.sub,inf&&inf.version||'',inf&&inf.mode||''].join(' ');for(const [re,n,k] of KPROV)if(re.test(t))return {n,k};return {n:'K8s',k:'k8s'}}
// arn:aws:eks:eu-central-1:1234:cluster/zulu-prod -> zulu-prod · eu-central-1 ; gke_proj_zone_name -> name · zone
function kNice(x){x=String(x||'').trim();let m=x.match(/^arn:aws:eks:([^:]+):\d+:cluster\/(.+)$/);if(m)return m[2]+' · '+m[1];
  m=x.match(/^gke_[^_]+_([^_]+)_(.+)$/);if(m)return m[2]+' · '+m[1];return x}
function kSub(c){const p=String(c.sub||'').split(' · ').map(kNice),seen=new Set();return p.filter(x=>x&&x!==kShort(c.name)&&!seen.has(x)&&seen.add(x)).join(' · ')}
const kVer=v=>String(v||'').replace(/[+-](rke2|k3s|eks|gke|aks)[^ ]*$/i,'').replace(/-\d+\+[0-9a-f]+$/,'');
// one short reason instead of a paragraph (the whole text is in the tooltip)
function kWhy(e){e=String(e||'');const r=[[/forbidden/i,'No permission'],[/timed out|timeout|deadline/i,'Timed out'],[/unauthorized|must be logged in|credentials|token.*expired|exec plugin|aws sso|login/i,'Login needed'],
  [/x509|certificate/i,'Certificate problem'],[/refused|no such host|could not resolve|unable to connect|connection refused|no route|network is unreachable|dial tcp|eof/i,'Unreachable'],[/kubectl.*not|not installed/i,'kubectl missing']];
  for(const [re,t] of r)if(re.test(e))return t;return e.replace(/^error:?\s*/i,'').slice(0,48)||'Error'}
function kState(inf){return !inf?'wait':inf.locked?'lock':inf.error?'bad':inf.limited?'warn':inf.ready<inf.nodes?'warn':'ok'}
function kCard(c,i){const inf=K.info[c.id],st=kState(inf),pv=kProv(c,inf),sub=kSub(c);
  let foot;
  if(st==='wait')foot=OD?`<span class="kc-chip">${ic('plug',12)} Click to open and connect</span>`:`<span class="kc-chip"><span class="spin"></span> Connecting…</span>`;
  else if(st==='lock')foot=`<span class="kc-chip warn">${ic('lock',12)} sudo password needed</span><button class="btn sm" data-kunlock>Unlock</button>`;
  else if(st==='bad')foot=`<span class="kc-chip bad" title="${esc(inf.error)}">${ic('alert',12)} ${esc(kWhy(inf.error))}</span>`;
  else{const v=kVer(inf.version);
    foot=`<span class="kc-ver" title="${esc(inf.version)}">${esc(v||'?')}</span>`+(inf.limited?`<span class="kc-chip warn" title="${esc(inf.limited)}">${ic('lock',12)} Limited access</span>`
      :`<span class="kc-nodes" title="${inf.ready} of ${inf.nodes} nodes ready"><i><b style="width:${inf.nodes?Math.round(inf.ready/inf.nodes*100):0}%"></b></i><span><b>${inf.ready}</b>/${inf.nodes} nodes</span></span>`)
      +(inf.health!=null?`<span class="kc-health ${inf.health>=90?'ok':inf.health>=60?'warn':'bad'}" title="Health: half for nodes ready, half for pods running or finished fine">${inf.health}%</span>`:'')}
  const P=inf&&inf.pods,pods=P&&(st==='ok'||st==='warn')?`<div class="kc-pods" title="Pods in the whole cluster">${ic('box',11)}<span class="ok"><i></i>${P.running} running</span>${P.pending?`<span class="warn"><i></i>${P.pending} pending</span>`:''}${P.failed?`<span class="bad"><i></i>${P.failed} failed</span>`:''}${P.succeeded?`<span class="dim"><i></i>${P.succeeded} done</span>`:''}</div>`:'';
  const fav=kFavs().has(c.id);
  return `<div class="kc ${'st-'+st}" data-cid="${esc(c.id)}" style="--d:${Math.min(i,12)*30}ms">
   <div class="kc-h"><span class="kc-prov p-${pv.k}" title="${esc(pv.n)}">${esc(pv.n)}</span>
     <div class="kc-t"><div class="kc-n" title="${esc(c.name)}"><span class="kc-dot"></span>${c.protected?`<span class="kc-shield" title="Protected">${ic('shield',13)}</span>`:''}${esc(kShort(c.name))}</div>
       <div class="kc-s" title="${esc(c.sub)}">${esc(sub||'—')}</div></div>
     <button class="icon-btn sm kc-fav ${fav?'on':''}" data-kfav title="${fav?'Remove from favourites':'Add to favourites (shown first)'}">${ic('star',14)}</button>
     <button class="icon-btn sm" data-kmenu title="Options">${ic('more',15)}</button></div>
   <div class="kc-tags">${c.type==='ssh'?`<span class="kc-tag ssh">${ic('server',11)} SSH</span>`:''}${c.current?'<span class="kc-tag cur">current</span>':''}${c.hidden?'<span class="kc-tag">hidden</span>':''}${c.namespace?`<span class="kc-tag" title="Default namespace">${ic('folder',11)} ${esc(c.namespace)}</span>`:''}${inf&&inf.t?`<span class="kc-ago" title="Last health check: ${esc(new Date(inf.t*1000).toLocaleString())}">${ic('clock',11)} ${ago(inf.t*1000)}</span>`:''}</div>
   ${pods}<div class="kc-f">${foot}</div></div>`}
async function k8Infos(){const list=K.clusters.filter(c=>(K.showHidden||!c.hidden)&&!K.info[c.id]);let i=0;
  const work=async()=>{while(i<list.length){const c=list[i++];let r;
      try{const j=await raw('/api/k8s_info',{cid:c.id});r=j.need_sudo?{locked:true}:j.ok?j:{error:j.error}}catch(e){r={error:e.message}}
      K.info[c.id]=r;if(S.view==='k8s'&&!K.cid){const el=$(`#k8v .kc[data-cid="${CSS.escape(c.id)}"]`);if(el){const idx=[...el.parentNode.querySelectorAll('.kc')].indexOf(el);el.outerHTML=kCard(c,idx);const nel=$(`#k8v .kc[data-cid="${CSS.escape(c.id)}"]`);if(nel)nel.classList.add('na');renderK8HomeWire();kSummary()}}}};
  await Promise.all([work(),work(),work(),work()])}
function renderK8HomeWire(){$$('#k8v .kc').forEach(el=>{const c=K.clusters.find(x=>x.id===el.dataset.cid);
    el.onclick=e=>{if(e.target.closest('[data-kfav]')){kFavToggle(c.id);renderK8Home();return}if(e.target.closest('[data-kmenu]'))return k8CMenu(c);if(e.target.closest('[data-kunlock]'))return k8Unlock(c);
      if(EMBED)return k8Open(c.id);wtOpen(c.id,'k8s',!(e.ctrlKey||e.metaKey))};      // each cluster opens in its own tab, like servers
    el.onauxclick=e=>{if(e.button===1&&!EMBED){e.preventDefault();wtOpen(c.id,'k8s',false)}}})}
async function k8Unlock(c){if(await askSudo(c.name)){delete K.info[c.id];k8Infos()}}
function k8CMenu(c){
  modal(`<div class="form"><h3><span class="bigic" style="width:36px;height:36px;border-radius:11px">${ic('k8s',18)}</span> ${esc(kShort(c.name))}</h3>
    <p class="mono small" style="margin-top:-4px;word-break:break-all">${esc(c.name)}<br><span class="dim">${esc(c.sub)}</span></p>
    <div class="row" style="gap:10px;margin-top:8px;align-items:center"><span class="shield">${ic('shield',18)}</span>
      <div class="grow small">${c.protected?'<b>Protected.</b> Delete, scale, restart, edit YAML… ask you to type the name first.':'<b>Protect this cluster</b> (e.g. production): every change asks you to type its name first.'}</div>
      <button class="btn sm" id="kmprot">${c.protected?'Remove protection':'Protect'}</button></div>
    <div class="msep"></div>
    <div class="row" style="gap:10px;align-items:center"><span class="shield">${ic('term',18)}</span><div class="grow small"><b>kubectl terminal</b> — a shell where <code>kubectl</code>, <code>k</code> and <code>helm</code> already talk to this cluster.</div><button class="btn sm" id="kmsh">${ic('term',13)} Open</button></div>
    <div class="row" style="gap:10px;align-items:center;margin-top:8px"><span class="shield">${ic('alert',18)}</span><div class="grow small"><b>Pod troubleshooter</b> — why pods crash, run out of memory, cannot pull their image or cannot be scheduled.</div><button class="btn sm" id="kmdoc">${ic('search',13)} Check</button></div>
    <div class="row" style="gap:10px;align-items:center;margin-top:8px"><span class="shield">${ic('activity',18)}</span><div class="grow small"><b>Traffic map</b> — Internet → Ingress → Service → pods → other services, with live traffic from Cilium Hubble.</div><button class="btn sm" id="kmtm">${ic('activity',13)} Open</button></div>
    <div class="msep"></div>
    <div class="row end" style="gap:8px">${c.type==='ctx'?`<button class="btn" id="kmhide">${c.hidden?'Show this context again':'Hide from this page'}</button>`:`<button class="btn danger" id="kmrm">${ic('x',14)} Remove cluster</button>`}
    <button class="btn ghost" id="mno">Close</button></div></div>`);
  $('#mno').onclick=closeModal;$('#kmsh').onclick=()=>{closeModal();k8Shell(c)};if($('#kmdoc'))$('#kmdoc').onclick=()=>openPodDoctor(c.id,'');if($('#kmtm'))$('#kmtm').onclick=()=>openTrafficMap(c.id,'');
  $('#kmprot').onclick=async()=>{try{await api('/api/k8s_cfg',{op:'protect',cid:c.id,on:!c.protected});c.protected=!c.protected;closeModal();
    toast(c.protected?`${ic('shield',14)} <b>${esc(kShort(c.name))}</b> is now protected`:`Protection removed from <b>${esc(kShort(c.name))}</b>`,'ok');S.view==='k8s'&&(K.cid?renderK8Nav():renderK8Home())}catch(e){toast(esc(e.message),'bad')}};
  $('#kmhide')&&($('#kmhide').onclick=async()=>{await api('/api/k8s_cfg',{op:c.hidden?'unhide':'hide',cid:c.id}).catch(e=>toast(esc(e.message),'bad'));c.hidden=!c.hidden;closeModal();renderK8Home();k8Infos()});
  $('#kmrm')&&($('#kmrm').onclick=async()=>{closeModal();if(!await confirmBox(`Remove the cluster <b>${esc(c.name)}</b> from this page? Nothing changes on the server or the cluster.`,'Remove',true))return;
    await api('/api/k8s_cfg',{op:'remove_ssh',server:c.name}).catch(e=>toast(esc(e.message),'bad'));k8Home()})}
function k8AddSsh(){
  modal(`<div class="form"><h3><span class="bigic" style="width:36px;height:36px;border-radius:11px">${ic('k8s',18)}</span> Add cluster from a server</h3>
   <p>Pick a server that runs <b>kubectl</b>, <b>k3s</b> or <b>microk8s</b>. Kubeock runs kubectl there over SSH — nothing is installed. Clusters in your local kubeconfig show up automatically.</p>
   ${K.known.length?`<div class="pick" id="k8pick">${K.known.map(k=>`<label class="pk"><input type="radio" name="k8s" value="${esc(k.name)}" style="width:16px!important;accent-color:#7c5cff"><div><b>${esc(k.name)}</b><span class="mono">${esc(k.host)}</span></div></label>`).join('')}</div>`
     :'<div class="note">No servers yet. Add one on the Docker or PM2 page first.</div>'}
   <div id="k8aerr" class="err" style="margin-top:10px"></div>
   <div class="row end"><button class="btn ghost" id="mno">Cancel</button><button class="btn primary" id="myes">${ic('check',15)} Check &amp; add</button></div></div>`,true);
  $('#mno').onclick=closeModal;
  $('#myes').onclick=async()=>{const s=$('#k8pick input:checked')?.value;if(!s){$('#k8aerr').textContent='Pick a server';return}
    $('#myes').disabled=true;$('#k8aerr').innerHTML='<span class="spin"></span> <span class="mut">looking for kubectl…</span>';
    try{await api('/api/k8s_cfg',{op:'add_ssh',server:s});closeModal();toast(`<b>${esc(s)}</b> added as a cluster`,'ok');k8Home()}
    catch(e){if($('#k8aerr')){$('#k8aerr').textContent=e.message;$('#myes').disabled=false}}}}

// ---- namespace picker: search, one namespace, or tick several ----
const kNsL=()=>K.ns?K.ns.split(',').filter(Boolean):[],kNs1=()=>{const l=kNsL();return l.length===1?l[0]:''};
const kNsLabel=()=>{const l=kNsL();return !l.length?'All namespaces':l.length===1?l[0]:l.length===2?l.join(', '):l.length+' namespaces'};
function kNsSet(l){K.ns=[...new Set(l)].join(',');lss('k8ns:'+K.cid,K.ns);K.data=null;K.pick.clear();const b=$('#k8ns span');if(b)b.textContent=kNsLabel();k8Load()}
function kNsPick(){const old=$('#k8nsp');if(old){old.remove();return}const btn=$('#k8ns');if(!btn)return;
  const p=document.createElement('div');p.id='k8nsp';p.className='k8nsp';
  p.innerHTML=`<div class="search"><span>${ic('search',14)}</span><input id="k8nsq" placeholder="Search namespaces…" autocomplete="off"></div>
    <div class="k8nsl" id="k8nsl"></div><div class="k8nsf"><span class="dim small">Click a name for just that one · tick boxes for several</span></div>`;
  document.body.appendChild(p);const r=btn.getBoundingClientRect();p.style.top=(r.bottom+6)+'px';p.style.left=Math.max(8,Math.min(r.left,innerWidth-p.offsetWidth-8))+'px';
  let q='',hi=0,nav=false;
  const list=()=>{const ql=q.toLowerCase(),sel=new Set(kNsL());return K.nsList.filter(n=>!ql||n.toLowerCase().includes(ql)).sort((a,b)=>(sel.has(b)-sel.has(a))||a.localeCompare(b))};
  const draw=()=>{const sel=new Set(kNsL()),L=list();hi=Math.min(hi,Math.max(0,L.length-1));
    $('#k8nsl').innerHTML=(q?'':`<div class="k8nso ${!sel.size?'on':''}" data-all="1"><span class="k8nsc">${!sel.size?ic('check',12):''}</span><b>All namespaces</b></div>`)
      +L.map((n,i)=>`<div class="k8nso ${sel.has(n)?'on':''} ${(q||nav)&&i===hi?'hi':''}" data-n="${esc(n)}"><input type="checkbox" ${sel.has(n)?'checked':''} title="Add / remove"><span class="mono">${esc(n)}</span></div>`).join('')
      +(L.length?'':`<div class="dim small" style="padding:10px">No namespace matches</div>`)+(sel.size>1?`<div class="k8nso" data-clear="1"><span class="k8nsc">${ic('x',12)}</span>Clear (show all)</div>`:'')};
  draw();const qi=$('#k8nsq');qi.focus();
  qi.oninput=()=>{q=qi.value.trim();hi=0;draw()};
  qi.onkeydown=e=>{const L=list();if(e.key==='ArrowDown'){e.preventDefault();if(!nav&&!q){nav=true;hi=-1}hi=Math.min(L.length-1,hi+1);draw()}
    else if(e.key==='ArrowUp'){e.preventDefault();nav=true;hi=Math.max(0,hi-1);draw()}
    else if(e.key==='Enter'&&L[hi]){e.preventDefault();if(e.ctrlKey||e.metaKey){const s=new Set(kNsL());s.has(L[hi])?s.delete(L[hi]):s.add(L[hi]);kNsSet([...s]);draw()}else{kNsSet([L[hi]]);close()}}
    else if(e.key==='Escape'){e.preventDefault();close()}};
  const close=()=>{p.remove();document.removeEventListener('mousedown',out,true)};
  const out=e=>{if(!p.contains(e.target)&&!e.target.closest('#k8ns'))close()};document.addEventListener('mousedown',out,true);
  p.onclick=e=>{const o=e.target.closest('.k8nso');if(!o)return;
    if(o.dataset.all||o.dataset.clear){kNsSet([]);close();return}
    const n=o.dataset.n,s=new Set(kNsL());
    if(e.target.matches('input[type=checkbox]')||e.ctrlKey||e.metaKey){s.has(n)?s.delete(n):s.add(n);kNsSet([...s]);draw();qi.focus()}
    else{kNsSet([n]);close()}}}

// ---- cluster view ----
async function k8Open(cid,kind){K.cid=cid;K.kind=kind||lsg('k8kind:'+cid)||'overview';K.ns=lsg('k8ns:'+cid)||'';K.sel=null;K.pick.clear();K.q='';K.data=null;K.sort=null;K.cr=null;
  if(K.kind.startsWith('cr:'))K.kind='crds';
  $('#k8v').innerHTML=`<div class="k8wrap"><aside class="k8nav" id="k8nav"></aside><div class="k8main"><div class="k8head" id="k8head"></div><div class="k8body" id="k8body"></div></div></div>`;
  renderK8Nav();renderK8Head();k8Load();kStart();
  try{const j=await api('/api/k8s_ns',{cid});if(K.cid!==cid)return;K.nsList=j.namespaces;if(K.ns){const keep=kNsL().filter(n=>K.nsList.includes(n));if(keep.join(',')!==K.ns){K.ns=keep.join(',');K.data=null;k8Load()}}renderK8Head()}catch(_){K.nsList=[]}}
function kStart(){clearInterval(K.timer);K.timer=setInterval(()=>{if(S.view!=='k8s'||!K.cid||!K.live||document.hidden||!$('#modal').classList.contains('hidden'))return;
  if(['helm','pf','crds'].includes(K.kind)&&!K.cr)return;k8Load(true)},K.kind==='overview'?15000:5000)}
// sidebar groups fold like in Lens (remembered); the group of the open page always stays open
const kNavC=()=>{try{return new Set(JSON.parse(lsg('kubeock.k8navc')||'[]'))}catch(_){return new Set()}};
async function kGoKind(k,cr){if(!await k8CloseD())return;K.kind=k;K.cr=cr||null;lss('k8kind:'+K.cid,K.kind);K.data=null;K.sort=null;K.pick.clear();
  renderK8Nav();renderK8Head();k8Load();kStart()}
// custom resources under their API group in the sidebar (loaded once per cluster)
async function kCrdNav(cid){K.crdNav=K.crdNav||{};if(K.crdNav[cid])return;K.crdNav[cid]='loading';
  try{const j=await api('/api/k8s_list',{cid,kind:'crds'});K.crdNav[cid]=j.rows.map(r=>({group:r.cells[0]||'',kind:(r.x||{}).kind||r.name,resource:(r.x||{}).resource,namespaced:(r.x||{}).namespaced})).filter(x=>x.resource)}
  catch(_){K.crdNav[cid]=[]}
  if(K.cid===cid&&$('#k8nav'))renderK8Nav()}
function renderK8Nav(){const c=kCl(),col=kNavC(),crs=(K.crdNav||{})[K.cid];
  if(!crs)kCrdNav(K.cid);
  const grp=(h,body,open,key)=>`<h5 class="kng ${open?'':'shut'}" data-ng="${esc(key||h)}">${ic('chev',11)}${h}</h5><div class="kngb ${open?'':'hidden'}">${body}</div>`;
  const crG={};(Array.isArray(crs)?crs:[]).forEach(x=>(crG[x.group]=crG[x.group]||[]).push(x));
  const crOpen=new Set(JSON.parse(lsg('kubeock.k8navo')||'[]'));
  const crHtml=`<a data-kk="crds" class="${K.kind==='crds'&&!K.cr?'on':''}">${ic('code',14)}Definitions</a>`+(crs==='loading'?`<div class="dim small" style="padding:4px 10px"><span class="spin"></span></div>`:'')
    +Object.keys(crG).sort().map(g=>{const on=K.cr&&crG[g].some(x=>x.resource===K.cr.resource),open=on||crOpen.has(g);
      return `<div class="kcrg ${open?'':'shut'}" data-crg="${esc(g)}" title="${esc(g)}">${ic('chev',10)}<span>${esc(g)}</span></div><div class="${open?'':'hidden'}">`
        +crG[g].sort((a,b)=>a.kind.localeCompare(b.kind)).map(x=>`<a class="kcra ${K.cr&&K.cr.resource===x.resource?'on':''}" data-cr="${esc(JSON.stringify(x))}">${esc(x.kind)}</a>`).join('')+'</div>'}).join('');
  $('#k8nav').innerHTML=`<div class="kcl"><span class="bigic" style="width:32px;height:32px;border-radius:10px;flex:none">${ic('k8s',16)}</span><div style="min-width:0"><b title="${esc(c.name)}">${c.protected?`<span style="color:var(--warn)">${ic('shield',13)}</span> `:''}${esc(kShort(c.name))}</b><div class="dim small">${c.type==='ssh'?'via SSH':'kubeconfig'}</div></div></div>
   ${KNAV.map(([h,items])=>{if(h==='Custom resources')return grp(h,crHtml,!col.has(h)||K.kind==='crds');
     const here=items.some(([k])=>k===K.kind);return grp(h,items.map(([k,t,i])=>`<a data-kk="${k}" class="${K.kind===k&&!K.cr?'on':''}">${ic(i,14)}${t}</a>`).join(''),here||!col.has(h))}).join('')}`;
  $('#k8nav').onclick=async e=>{
    const g=e.target.closest('[data-ng]');if(g){const s=kNavC(),k=g.dataset.ng;s.has(k)?s.delete(k):s.add(k);lss('kubeock.k8navc',JSON.stringify([...s]));
      g.classList.toggle('shut');g.nextElementSibling.classList.toggle('hidden');return}
    const cg=e.target.closest('[data-crg]');if(cg){const s=new Set(JSON.parse(lsg('kubeock.k8navo')||'[]')),k=cg.dataset.crg;s.has(k)?s.delete(k):s.add(k);lss('kubeock.k8navo',JSON.stringify([...s]));
      cg.classList.toggle('shut');cg.nextElementSibling.classList.toggle('hidden');return}
    const cr=e.target.closest('[data-cr]');if(cr){const x=JSON.parse(cr.dataset.cr);return kGoKind('crds',{resource:x.resource,namespaced:x.namespaced,kind:x.kind})}
    const a=e.target.closest('[data-kk]');if(!a)return;kGoKind(a.dataset.kk)}}
function kTitle(){return K.cr?K.cr.kind:(KT[K.kind]||{}).t||K.kind}
function kNamespaced(){if(K.cr)return K.cr.namespaced;if(['nodes','namespaces','pv','storageclasses','clusterroles','clusterrolebindings','crds','priorityclasses','ingressclasses','pf','runtimeclasses','mutatingwebhooks','validatingwebhooks'].includes(K.kind))return false;return true}
function renderK8Head(){const c=kCl(),nsd=kNamespaced()&&K.kind!=='helm';
  $('#k8head').innerHTML=`<button class="icon-btn" id="k8back" title="All clusters">${ic('back',18)}</button>
   <h2>${K.cr?`<a class="dim" id="k8crb" style="cursor:pointer;font-weight:600">CRDs /</a> `:''}${esc(kTitle())} <span id="k8cnt">·</span></h2><span class="grow"></span>
   ${K.kind!=='pf'?`<button class="btn k8nsb" id="k8ns" ${nsd||K.kind==='overview'?'':'disabled'} title="Namespaces: pick one, or tick several">${ic('folder',14)} <span>${esc(kNsLabel())}</span> ${ic('chev',12)}</button>`:''}
   ${!['overview','pf'].includes(K.kind)?`<div class="search"><span>${ic('search',15)}</span><input id="k8q" placeholder="Filter…" value="${esc(K.q)}" autocomplete="off"><kbd>/</kbd></div>`:''}
   <label class="toggle" title="Refresh automatically"><input type="checkbox" id="k8live" ${K.live?'checked':''}><span></span>Live</label>
   <button class="btn ghost" id="k8ref" title="Refresh">${ic('restart',15)}</button>
   <button class="btn ghost" id="k8kt" title="kubectl terminal: kubectl, k and helm already set to this cluster">${ic('term',14)} kubectl</button>
   <button class="btn ghost" id="k8tm" title="Traffic map: how requests flow from the Internet through Ingresses and Services to pods (live from Cilium Hubble)">${ic('activity',14)} Traffic map</button>
   <button class="btn ghost" id="k8doc" title="Pod troubleshooter: why pods crash, run out of memory or do not start">${ic('alert',14)} Troubleshoot</button>
   <button class="btn" id="k8new" title="Create a resource from YAML">${ic('plus',14)} Create</button>
   <button class="icon-btn" id="k8cm" title="Cluster options">${ic('more',16)}</button>
   ${(()=>{const g=!K.cr&&KNAV.find(([,a])=>a.some(([k])=>k===K.kind));return g&&g[1].length>1?`<nav class="ksub" id="k8sub">${g[1].map(([k,t])=>`<a data-kk="${k}" class="${K.kind===k?'on':''}">${t}</a>`).join('')}</nav>`:''})()}`;
  $('#k8sub')&&($('#k8sub').onclick=e=>{const a=e.target.closest('[data-kk]');if(a&&a.dataset.kk!==K.kind)kGoKind(a.dataset.kk)});
  $('#k8back').onclick=async()=>{if(!await k8CloseD())return;if(EMBED){try{parent.wtCloseFrame(window)}catch(_){}return}k8Home()};$('#k8ref').onclick=()=>k8Load();$('#k8new').onclick=k8Create;$('#k8cm').onclick=()=>k8CMenu(c);$('#k8kt').onclick=()=>k8Shell(c);$('#k8doc').onclick=()=>openPodDoctor(c.id,kNs1());$('#k8tm').onclick=()=>openTrafficMap(c.id,kNs1());
  $('#k8live').onchange=e=>{K.live=e.target.checked};
  $('#k8crb')&&($('#k8crb').onclick=()=>{K.cr=null;K.data=null;renderK8Head();k8Load()});
  $('#k8ns')&&($('#k8ns').onclick=e=>{e.stopPropagation();kNsPick()});
  $('#k8q')&&($('#k8q').oninput=e=>{K.q=e.target.value;renderK8Table()})}
async function k8Load(quiet){if(!K.cid)return;const seq=++K.seq,cid=K.cid,kind=K.kind;
  if(!quiet&&!K.data)$('#k8body').innerHTML=`<div class="uisk"><i></i><i></i><i></i><i></i><span class="dim small"><span class="spin"></span> loading…</span></div>`;
  try{
    if(kind==='overview'){const j=await api('/api/k8s_overview',{cid,ns:K.ns});if(seq!==K.seq)return;renderK8Over(j);return}
    if(kind==='pf'){const j=await api('/api/k8s_pf',{op:'list'});if(seq!==K.seq)return;renderK8Pf(j.forwards);return}
    if(kind==='helm'){const j=await api('/api/k8s_helm',{cid,op:'list'});if(seq!==K.seq)return;
      const rel=j.releases.filter(r=>!K.ns||kNsL().includes(r.namespace));
      K.data={namespaced:true,helm:true,cols:['Revision','Status','Chart','App version','Updated'],rows:rel.map(r=>({name:r.name,ns:r.namespace,created:null,
        cells:[String(r.revision),{v:r.status,c:r.status==='deployed'?'ok':/fail/.test(r.status)?'bad':'warn'},r.chart,r.app_version,r.updated?String(r.updated).slice(0,19).replace('T',' '):''],st:r.status==='deployed'?'ok':/fail/.test(r.status)?'bad':'warn',x:r}))};
      renderK8Table();return}
    const kk=K.cr?'cr:'+K.cr.resource:kind;
    const j=await api('/api/k8s_list',{cid,kind:kk,ns:K.ns,namespaced:K.cr?K.cr.namespaced:undefined});if(seq!==K.seq||K.cid!==cid)return;
    K.data=j;renderK8Table();
    if(K.sel&&K.sel.kind===kk){const r=j.rows.find(x=>x.name===K.sel.name&&x.ns===K.sel.ns);if(r){K.sel.row=r;kDHead()}}
  }catch(e){if(seq!==K.seq)return;if(!quiet)$('#k8body').innerHTML=`<div class="note bad" style="margin-top:10px;white-space:pre-wrap">${esc(e.message)}</div>`;
    else $('#k8cnt')&&($('#k8cnt').textContent='!')}}
function kRows(){const d=K.data;if(!d)return[];const q=K.q.trim().toLowerCase();
  let rows=d.rows.filter(r=>!q||(r.name+' '+r.ns+' '+r.cells.map(c=>c&&typeof c==='object'?(c.v??''):c).join(' ')).toLowerCase().includes(q));
  if(K.sort){const {k,dir}=K.sort;const v=r=>k==='name'?r.name.toLowerCase():k==='ns'?r.ns:k==='age'?-(r.created||0):k==='warn'?-((r.x&&r.x.warn)||[]).length:kSortVal(r.cells[k]);
    rows=rows.slice().sort((a,b)=>{const x=v(a),y=v(b);return (x>y?1:x<y?-1:0)*dir})}
  return rows}
function kQuick(r){const k=K.kind;let h='';
  if(k==='pods'){h+=`<button class="icon-btn sm" data-qa="logs" title="Logs">${ic('logs',14)}</button>`;if(!NOPTY)h+=`<button class="icon-btn sm" data-qa="shell" title="Shell">${ic('term',14)}</button>`}
  if(['deployments','statefulsets','replicasets','replicationcontrollers'].includes(k))h+=`<button class="icon-btn sm" data-qa="scale" title="Scale">${ic('up',14)}</button>`;
  if(['deployments','statefulsets','daemonsets'].includes(k))h+=`<button class="icon-btn sm" data-qa="restart" title="Rollout restart">${ic('restart',14)}</button>`;
  if(k==='cronjobs')h+=`<button class="icon-btn sm" data-qa="trigger" title="Run now">${ic('play',13)}</button>`;
  if(k==='nodes')return h+`<button class="icon-btn sm" data-qm="1" title="Shell, cordon, drain, edit, delete">${ic('more',15)}</button>`;
  if(!['events','helm','crds'].includes(k)||K.cr)h+=`<button class="icon-btn sm x2" data-qa="delete" title="Delete">${ic('trash',14)}</button>`;
  return h}
// ---- columns: Lens-style chooser (⋮ in the header), hidden columns remembered per kind ----
const KCOL_HIDE={pods:['IP','QoS'],nodes:['OS']};
const kColKey=()=>'kubeock.kcols.'+(K.cr?'cr:'+K.cr.resource:K.kind);
function kHidden(){const v=lsg(kColKey());if(v==null)return new Set(KCOL_HIDE[K.kind]||[]);try{return new Set(JSON.parse(v))}catch(_){return new Set()}}
function kCols(d){const showNs=d.namespaced&&!kNs1(),out=[];
  if(K.kind==='pods'&&!K.cr)out.push({id:'warn',name:'Warnings',th:ic('alert',13)});
  if(showNs)out.push({id:'ns',name:'Namespace'});
  d.cols.forEach((c,i)=>out.push({id:i,name:c}));
  if(!d.helm)out.push({id:'age',name:'Age'});
  const h=kHidden();return {all:out,vis:out.filter(c=>!h.has(c.name))}}
function kColMenu(btn){const old=$('#kcolm');if(old){old.remove();return}const d=K.data;if(!d)return;
  const p=document.createElement('div');p.id='kcolm';p.className='k8nsp';p.style.width='230px';
  const draw=()=>{const h=kHidden(),{all}=kCols(d);
    p.innerHTML=`<div class="dim small" style="padding:2px 8px 6px">Columns</div><div class="k8nsl"><div class="k8nso" style="opacity:.6;cursor:default"><input type="checkbox" checked disabled><span>Name</span></div>${all.map(c=>`<div class="k8nso" data-c="${esc(c.name)}"><input type="checkbox" ${h.has(c.name)?'':'checked'}><span>${esc(c.name)}</span></div>`).join('')}</div>
      <div class="k8nsf"><a class="small" id="kcolr" style="cursor:pointer">Reset to default</a></div>`};
  draw();document.body.appendChild(p);const r=btn.getBoundingClientRect();p.style.top=(r.bottom+6)+'px';p.style.left=Math.max(8,Math.min(r.right-p.offsetWidth,innerWidth-p.offsetWidth-8))+'px';
  p.onclick=e=>{if(e.target.id==='kcolr'){lss(kColKey(),JSON.stringify(KCOL_HIDE[K.kind]||[]));draw();renderK8Table();return}
    const o=e.target.closest('[data-c]');if(!o)return;const h=kHidden(),n=o.dataset.c;h.has(n)?h.delete(n):h.add(n);lss(kColKey(),JSON.stringify([...h]));draw();renderK8Table()};
  const out=e=>{if(!p.contains(e.target)&&!e.target.closest('#kcolb')){p.remove();document.removeEventListener('mousedown',out,true)}};document.addEventListener('mousedown',out,true)}
// open what a link in a cell points to (owner, node)
function kGo(go,ns){const kind=KIND_OF[go.kind];if(!kind){toast(`${esc(go.kind)} <b>${esc(go.name)}</b> can't be opened here`,'info');return}
  k8Detail({name:go.name,ns:['nodes','namespaces','pv','storageclasses'].includes(kind)?'':(ns||''),cells:[],x:{}},kind)}
function renderK8Table(){const d=K.data;if(!d||!$('#k8body'))return;
  if(['overview','pf'].includes(K.kind)&&!d.helm)return;
  const rows=kRows(),ev=K.kind==='events'&&!K.cr,canPick=!['events','crds','helm'].includes(K.kind)||K.cr,{vis}=kCols(d);
  $('#k8cnt').textContent=rows.length+(rows.length!==d.rows.length?' / '+d.rows.length:'');
  const lim=rows.slice(0,1500),sk=K.sort||{};
  const th=(k,t,cls)=>`<th data-s="${k}" class="${cls||''} ${sk.k===k?'srt'+(sk.dir<0?' up':''):''}">${t}</th>`;
  const metNote=d.metrics===false&&['pods','nodes'].includes(K.kind)?`<div class="dim small" style="margin:0 0 8px">${K.kind==='nodes'?'CPU / memory show what the pods <b>request</b> — real usage needs <b>metrics-server</b> in the cluster.':'CPU / memory usage needs <b>metrics-server</b> in the cluster.'}</div>`:'';
  const td=(r,c)=>{if(c.id==='warn'){const w=(r.x&&r.x.warn)||[];return `<td class="kw">${w.length?`<span class="kwi" title="${esc(w.join('\n'))}">${ic('alert',14)}</span>`:''}</td>`}
    if(c.id==='ns')return `<td class="kcp"><a class="klink" data-nsgo="${esc(r.ns)}" title="Show only namespace ${esc(r.ns)}">${esc(r.ns)}</a>${cpBtn(r.ns,'namespace')}</td>`;
    if(c.id==='age')return `<td>${kAgo(r.created)}</td>`;
    const v=r.cells[c.id],tip=typeof v==='string'&&v.length>40?` title="${esc(v)}"`:'';
    return `<td class="${ev&&c.id===3?'msg':''}"${tip}>${kCell(v)}</td>`};
  $('#k8body').innerHTML=metNote+(rows.length?`<div class="ktwrap"><table class="kt ${K.kind==='nodes'&&!K.cr?'knodes':''}"><thead><tr>${canPick?`<th class="w0"><input type="checkbox" id="kall"></th>`:''}${th('name','Name')}
    ${vis.map(c=>th(c.id,c.th||esc(c.name),c.id==='warn'?'kw':'')).join('')}<th class="kcolh"><button class="icon-btn sm" id="kcolb" title="Choose columns">${ic('more',14)}</button></th></tr></thead><tbody>
    ${lim.map((r,i)=>{const key=r.ns+'/'+r.name,on=K.sel&&K.sel.name===r.name&&K.sel.ns===r.ns;
      return `<tr data-i="${i}" class="${on?'on':''} ${K.pick.has(key)?'pk':''}">${canPick?`<td class="w0"><input type="checkbox" data-pk="${esc(key)}" ${K.pick.has(key)?'checked':''}></td>`:''}
      <td class="kn kcp" title="${esc(r.name)}"><i class="${r.st||''}"></i>${esc(r.name)}${cpBtn(r.name,(KOBJ[K.kind]||'name').toLowerCase()+(KOBJ[K.kind]?' name':''))}</td>${vis.map(c=>td(r,c)).join('')}<td class="ka">${kQuick(r)}</td></tr>`}).join('')}
    </tbody></table></div>${rows.length>lim.length?`<div class="dim small" style="padding:10px">Showing 1500 of ${rows.length} — use the filter.</div>`:''}`
    :`<div class="empty">${d.rows.length?'Nothing matches the filter.':`No ${esc(kTitle())}${K.ns?` in ${kNs1()?'namespace':'namespaces'} <b>${esc(kNsLabel())}</b>`:''}.`}</div>`);
  K.view=lim;kBulk();
  const tb=$('#k8body tbody');if(!tb)return;
  $('#kcolb').onclick=e=>{e.stopPropagation();kColMenu(e.currentTarget)};
  $$('#k8body th[data-s]').forEach(t=>t.onclick=()=>{const k=t.dataset.s,kk=isNaN(+k)?k:+k;K.sort=K.sort&&K.sort.k===kk?{k:kk,dir:-K.sort.dir}:{k:kk,dir:1};renderK8Table()});
  colResize($('#k8body table.kt'),'kubeock.kw.'+kColKey().replace('kubeock.kcols.',''));
  $('#kall')&&($('#kall').onchange=e=>{lim.forEach(r=>{const k=r.ns+'/'+r.name;e.target.checked?K.pick.add(k):K.pick.delete(k)});renderK8Table()});
  tb.onclick=e=>{const tr=e.target.closest('tr');if(!tr)return;const r=K.view[+tr.dataset.i];if(!r)return;
    const pk=e.target.closest('[data-pk]');if(pk){pk.checked?K.pick.add(pk.dataset.pk):K.pick.delete(pk.dataset.pk);tr.classList.toggle('pk',pk.checked);kBulk();return}
    if(e.target.closest('.w0'))return;
    const nl=e.target.closest('[data-nsgo]');if(nl){e.stopPropagation();kNsSet([nl.dataset.nsgo]);return}
    const gl=e.target.closest('[data-go]');if(gl){e.stopPropagation();return kGo(JSON.parse(gl.dataset.go),r.ns)}
    const qa=e.target.closest('[data-qa]');if(qa){e.stopPropagation();return kAct(qa.dataset.qa,r)}
    const qm=e.target.closest('[data-qm]');if(qm){e.stopPropagation();return kRowMenu(qm,r)}
    if(ev&&r.x&&r.x.obj&&KIND_OF[r.x.obj.kind]){return k8Detail({...r,name:r.x.obj.name,ns:r.x.obj.ns||''},KIND_OF[r.x.obj.kind])}
    if(K.sel&&K.sel.name===r.name&&K.sel.ns===r.ns&&K.sel.kind===K.kind){k8CloseD();return}
    k8Detail(r)}}
function kRowMenu(btn,r){const old=$('#krowm');if(old){const same=old._r===r;old._close();if(same)return}
  const x=r.x||{},it=[];if(K.kind==='nodes'){if(!NOPTY)it.push(['nshell','Shell','term']);it.push(x.unschedulable?['uncordon','Uncordon','check']:['cordon','Cordon','stop'],['drain','Drain','alert'],['edit','Edit','edit'],['delete','Delete','trash'])}
  const p=document.createElement('div');p.id='krowm';p.className='k8nsp krowm';p._r=r;
  p.innerHTML=it.map(([op,l,i])=>`<button class="krmi ${op==='delete'?'bad':''}" data-op="${op}">${ic(i,14)} ${l}</button>`).join('');
  document.body.appendChild(p);const b=btn.getBoundingClientRect();p.style.top=Math.min(b.bottom+4,innerHeight-p.offsetHeight-8)+'px';p.style.left=Math.max(8,b.right-p.offsetWidth)+'px';
  const out=e=>{if(!p.contains(e.target)&&!btn.contains(e.target))p._close()};p._close=()=>{p.remove();document.removeEventListener('mousedown',out,true)};
  setTimeout(()=>document.addEventListener('mousedown',out,true));
  p.onclick=async e=>{const o=e.target.closest('[data-op]');if(!o)return;p._close();if(o.dataset.op==='edit'){await k8Detail(r);if(K.sel)kTab('yaml');return}kAct(o.dataset.op,r)}}
function kBulk(){const n=K.pick.size,b=$('#k8bulk');if(!n||S.view!=='k8s'){b.classList.add('hidden');return}
  b.classList.remove('hidden');b.innerHTML=`<b>${n}</b> selected<button class="btn sm danger" id="kbdel">${ic('trash',13)} Delete</button><button class="btn sm ghost" id="kbclr">Clear</button>`;
  $('#kbclr').onclick=()=>{K.pick.clear();renderK8Table()};
  $('#kbdel').onclick=async()=>{const items=[...K.pick].map(k=>{const i=k.indexOf('/');return{ns:k.slice(0,i),name:k.slice(i+1)}});
    if(!await confirmBox(`Delete <b>${items.length}</b> ${esc(kTitle())}?<br><span class="mono small">${items.slice(0,8).map(i=>esc(i.name)).join('<br>')}${items.length>8?'<br>…':''}</span>`,'Delete',true))return;
    try{await api('/api/k8s_action',{cid:K.cid,kind:K.cr?'cr:'+K.cr.resource:K.kind,namespaced:K.cr?K.cr.namespaced:undefined,op:'delete',items});K.pick.clear();toast(`Deleted ${items.length}`,'ok');k8Load()}catch(e){toast(esc(e.message),'bad')}}}

// ---- overview ----
function renderK8Over(o){if(!$('#k8body'))return;$('#k8cnt').textContent=K.ns?kNsLabel():'cluster';
  const res=(t,r,fmt)=>{const a=r.alloc||1,row=(l,v,c)=>v==null?'':`<div><div class="rl"><span>${l}</span><b>${fmt(v)} <span class="dim">/ ${fmt(r.alloc)} · ${Math.round(v/a*100)}%</span></b></div><div class="rb"><i style="width:${clamp(v/a*100)}%;background:${c}"></i></div></div>`;
    return `<div class="kbox"><h4>${ic('cpu',14)} ${t}</h4><div class="kres">${row('Usage',r.use,'var(--grad)')}${row('Requests',r.req,'linear-gradient(90deg,#5fa8ff,#7c5cff)')}${row('Limits',r.lim,'linear-gradient(90deg,#ffb020,#ff7a5c)')}
      ${r.use==null?'<div class="dim small">Live usage needs metrics-server.</div>':''}</div></div>`};
  const fc=m=>m>=1000?(m/1000).toFixed(m>=10000?0:1)+' cores':Math.round(m)+'m',fm=b=>fmtB(b);
  const ph=o.phase,wk=Object.entries(o.workloads);
  $('#k8body').innerHTML=`<div class="kov">
    <div class="kbox"><h4>${ic('server',14)} Nodes</h4><div class="big ${o.ready<o.nodes?'kc-warn':''}">${o.ready}<small> / ${o.nodes} ready</small></div></div>
    <div class="kbox"><h4>${ic('box',14)} Pods${K.ns?' · '+esc(kNsLabel()):''}</h4><div class="big">${o.pods}<small>${!K.ns&&o.podcap?` / ${o.podcap} capacity`:''}</small></div>
      <div class="kdots" style="margin-top:8px"><span><i style="background:var(--ok)"></i>${ph.ok} running</span><span><i style="background:var(--warn)"></i>${ph.warn} pending</span><span><i style="background:var(--bad)"></i>${ph.bad} failing</span><span><i style="background:var(--dim)"></i>${ph.dim} completed</span></div></div>
    ${res('CPU',o.cpu,fc)}${res('Memory',o.mem,fm)}</div>
   ${wk.length?`<div class="kov">${wk.map(([k,v])=>`<div class="kbox" style="cursor:pointer" data-wk="${esc(KIND_OF[k]||'')}"><h4>${ic('layers',14)} ${esc(k)}s</h4><div class="big">${v.total}</div>
     <div class="kdots" style="margin-top:6px">${v.ok?`<span><i style="background:var(--ok)"></i>${v.ok} ok</span>`:''}${v.warn?`<span><i style="background:var(--warn)"></i>${v.warn} not ready</span>`:''}${v.bad?`<span><i style="background:var(--bad)"></i>${v.bad} failing</span>`:''}</div></div>`).join('')}</div>`:''}
   ${kOvNs(o,fc,fm)}${kOvNodes(o,fc,fm)}
   <h3 style="margin:18px 0 10px;font-size:15px;display:flex;gap:8px;align-items:center">${ic('alert',16)} Warnings <span class="pill">${o.warnings.length}</span></h3>
   ${o.warnings.length?`<table class="kt"><thead><tr><th>Object</th>${kNs1()?'':'<th>Namespace</th>'}<th>Reason</th><th>Message</th><th>Count</th><th>Last seen</th></tr></thead><tbody>
     ${o.warnings.map(w=>`<tr><td class="kn"><i class="warn"></i>${esc(w.obj)}</td>${kNs1()?'':`<td>${esc(w.ns)}</td>`}<td class="kc-warn">${esc(w.reason)}</td><td class="msg">${esc(w.msg)}</td><td>${esc(w.count)}</td><td>${kAgo(w.t)}</td></tr>`).join('')}</tbody></table>`
     :`<div class="note good">No warning events${K.ns?(kNs1()?' in this namespace':' in these namespaces'):''}. 🎉</div>`}`;
  $$('#k8body [data-wk]').forEach(b=>b.onclick=()=>{const k=b.dataset.wk;if(!k)return;$(`#k8nav [data-kk="${k}"]`)?.click()});
  $$('#k8body [data-ovns]').forEach(a=>a.onclick=()=>kNsSet([a.dataset.ovns]));
  $$('#k8body [data-ovnode]').forEach(a=>a.onclick=()=>kGo({kind:'Node',name:a.dataset.ovnode},''))}
// namespaces: pods by state as one bar, and what they request (like a cluster summary)
function kOvNs(o,fc,fm){const L=o.namespaces||[];if(!L.length)return '';const mx=Math.max(1,...L.map(n=>n.ok+n.warn+n.bad+n.dim));
  const seg=(n,k,c)=>n[k]?`<i class="${c}" style="flex:${n[k]}" title="${n[k]} ${{ok:'running',warn:'pending',bad:'failing',dim:'completed'}[k]}"></i>`:'';
  return `<h3 class="kovh">${ic('folder',16)} Namespaces <span class="pill">${L.length}</span><span class="grow"></span><span class="kovleg"><span><i class="ok"></i>Running</span><span><i class="warn"></i>Pending</span><span><i class="bad"></i>Failing</span><span><i class="dim"></i>Completed</span></span></h3>
   <div class="kovt"><table class="kt"><thead><tr><th>Name</th><th>Status</th><th style="width:44%">Pods</th><th>CPU requests</th><th>Memory requests</th></tr></thead><tbody>
   ${L.map(n=>{const t=n.ok+n.warn+n.bad+n.dim;return `<tr><td class="kn"><a class="klink" data-ovns="${esc(n.name)}" title="Show only this namespace">${esc(n.name)}</a></td><td class="${n.status==='Active'||!n.status?'':'kc-warn'}">${esc(n.status||'—')}</td>
     <td>${t?`<div class="kpbar"><div style="width:${Math.max(4,t/mx*100)}%">${seg(n,'ok','ok')}${seg(n,'warn','warn')}${seg(n,'bad','bad')}${seg(n,'dim','dim')}</div><span>${t}</span></div>`:'<span class="dim small">No pods</span>'}</td>
     <td>${n.cpu?fc(n.cpu):'<span class="dim">—</span>'}</td><td>${n.mem?fm(n.mem):'<span class="dim">—</span>'}</td></tr>`}).join('')}</tbody></table></div>`}
function kOvNodes(o,fc,fm){const L=o.nodelist||[];if(!L.length)return '';
  const bar=(u,a,f)=>u==null?`<span class="dim">${f(a)}</span>`:`<div class="kubar"><i><b style="width:${clamp(a?u/a*100:0)}%;background:${pgrad(a?u/a*100:0)}"></b></i><span>${f(u)} / ${f(a)}</span></div>`;
  return `<h3 class="kovh">${ic('server',16)} Nodes <span class="pill">${L.length}</span>${o.metrics?'':'<span class="dim small" style="font-weight:400">· live CPU / memory needs metrics-server</span>'}</h3>
   <div class="kovt"><table class="kt"><thead><tr><th>Name</th><th>Health</th><th>CPU</th><th>Memory</th><th>Pods</th><th>IP</th><th>Version</th><th>OS</th></tr></thead><tbody>
   ${L.map(n=>`<tr><td class="kn"><i class="${n.ready?(n.cordon||n.pressure.length?'warn':'ok'):'bad'}"></i><a class="klink" data-ovnode="${esc(n.name)}">${esc(n.name)}</a>${n.roles.length?` <span class="dim small">${esc(n.roles.join(', '))}</span>`:''}</td>
     <td class="${n.ready?(n.cordon||n.pressure.length?'kc-warn':'kc-ok'):'kc-bad'}">${n.ready?(n.pressure.length?esc(n.pressure.join(', ')):n.cordon?'Cordoned':'Ready'):'Not ready'}</td>
     <td>${bar(n.ucpu,n.cpu,fc)}</td><td>${bar(n.umem,n.mem,fm)}</td><td>${n.pods} <span class="dim">/ ${n.podcap}</span></td><td class="mono small">${esc(n.ip)}</td><td>${esc(n.ver)}</td><td class="small">${esc(n.os)}</td></tr>`).join('')}</tbody></table></div>`}

// ---- port forwards ----
function renderK8Pf(list){if(!$('#k8body'))return;$('#k8cnt').textContent=list.length;
  $('#k8body').innerHTML=`<p class="mut small" style="margin-top:0">Open forwards from a Pod, Service, Deployment or StatefulSet (detail panel → <b>Port forward</b>) — pick one or several of its ports. Forwards run on this computer while Kubeock is open.</p>`+
   (list.length?list.map(f=>{const c=K.clusters.find(x=>x.id===f.cid);return `<div class="kpf"><span class="pulse ${f.dead?'st-error':'st-ok'}" style="margin:0"></span>
     <div class="grow" style="min-width:0"><b>${esc(f.kind.replace(/s$/,''))}/${esc(f.name)}</b> <span class="dim">· ${esc(f.ns)} · ${esc(c?kShort(c.name):f.cid)}</span><div class="mono small">127.0.0.1:${f.local} → ${f.port}${f.pname?` <span class="dim">(${esc(f.pname)})</span>`:''}${f.dead?' <span class="kc-bad">stopped</span>':''}</div></div>
     ${f.dead?'':`<a class="btn sm" href="http://127.0.0.1:${f.local}/" target="_blank" rel="noopener">${ic('globe',13)} Open</a><button class="btn sm ghost" data-cp="127.0.0.1:${f.local}">${ic('copy',13)}</button>`}
     <button class="btn sm danger" data-stop="${esc(f.id)}">${f.dead?'Remove':'Stop'}</button></div>`}).join(''):`<div class="empty">No port forwards running.</div>`);
  $$('#k8body [data-stop]').forEach(b=>b.onclick=async()=>{const j=await api('/api/k8s_pf',{op:'stop',id:b.dataset.stop}).catch(e=>toast(esc(e.message),'bad'));if(j)renderK8Pf(j.forwards)});
  $$('#k8body [data-cp]').forEach(b=>b.onclick=()=>{navigator.clipboard?.writeText(b.dataset.cp);toast('Copied','ok',1500)})}

// ---- actions ----
function kSel(r,kind){return{kind:kind||(K.cr?'cr:'+K.cr.resource:K.kind),namespaced:K.cr?K.cr.namespaced:undefined,name:r.name,ns:r.ns,row:r}}
async function kAct(op,r,kind){const o=kSel(r,kind),base={cid:K.cid,kind:o.kind,namespaced:o.namespaced,ns:o.ns,name:o.name};
  const done=(msg)=>{toast(msg,'ok');setTimeout(()=>k8Load(true),600)};
  try{
    if(op==='logs'){await k8Detail(r,o.kind);kTab('logs');return}
    if(op==='shell')return kShell(o);
    if(op==='nshell')return kNodeShell(o);
    if(op==='delete'){if(!await confirmBox(`Delete ${esc((KOBJ[o.kind]||o.kind).toLowerCase())} <b>${esc(o.name)}</b>${o.ns?` in <b>${esc(o.ns)}</b>`:''}?${o.kind==='pods'&&r.x&&r.x.owner?'<br><span class="dim small">It belongs to '+esc(r.x.owner)+', which will start a new pod.</span>':''}`,'Delete',true))return;
      await api('/api/k8s_action',{...base,op:'delete'});if(K.sel&&K.sel.name===o.name&&K.sel.ns===o.ns)k8CloseD(true);done(`<b>${esc(o.name)}</b> deleted`);return}
    if(op==='scale'){const cur=(r.x&&r.x.replicas)??1;const n=await kPrompt(`Scale ${esc(o.name)}`,'Replicas',String(cur),'number');if(n==null)return;
      await api('/api/k8s_action',{...base,op:'scale',replicas:+n});done(`<b>${esc(o.name)}</b> scaled to ${+n}`);return}
    if(op==='restart'){if(!await confirmBox(`Rollout restart <b>${esc(o.name)}</b>? Pods are replaced one by one.`,'Restart'))return;
      await api('/api/k8s_action',{...base,op:'restart'});done(`<b>${esc(o.name)}</b> restarting`);return}
    if(op==='trigger'){const j=await api('/api/k8s_action',{...base,op:'trigger'});done(esc(j.output||'job created'));return}
    if(op==='suspend'||op==='resume'){await api('/api/k8s_action',{...base,op});done(`<b>${esc(o.name)}</b> ${op==='suspend'?'suspended':'resumed'}`);return}
    if(op==='cordon'||op==='uncordon'){await api('/api/k8s_action',{...base,op});done(`<b>${esc(o.name)}</b> ${op}ed`);return}
    if(op==='drain'){if(!await confirmBox(`Drain node <b>${esc(o.name)}</b>? It is cordoned and its pods are evicted (DaemonSets stay). This can take a while.`,'Drain',true))return;
      toast('Draining… (up to 2 min)','info');const j=await api('/api/k8s_action',{...base,op:'drain'});done(`<b>${esc(o.name)}</b> drained`);return}
    if(op==='pf')return kPf(o,r);
  }catch(e){toast(esc(e.message),'bad',7000)}}
function kPrompt(title,label,val,type){return new Promise(res=>{
  dlg2(`<h3>${title}</h3><div class="form"><label>${label}</label><input id="d2v" type="${type||'text'}" value="${esc(val||'')}" min="0"></div>
   <div class="row end" style="margin-top:12px"><button class="btn ghost" id="d2no">Cancel</button><button class="btn primary" id="d2yes">OK</button></div>`);
  const ok=()=>{const v=$('#d2v').value.trim();closeDlg2();res(v===''?null:v)};
  $('#d2yes').onclick=ok;$('#d2v').onkeydown=e=>{if(e.key==='Enter')ok()};$('#d2no').onclick=()=>{closeDlg2();res(null)};setTimeout(()=>{$('#d2v').focus();$('#d2v').select()},30)})}
async function kNodeShell(o){const cl=kCl();
  if(!await confirmBox(`Open a <b>root shell on node ${esc(o.name)}</b>?<br><br><span class="small dim">Kubeock starts a privileged pod (<code>busybox</code>, in <code>kube-system</code>) on that node which enters the node's namespaces, like Lens does. You get root on the node itself. The pod is deleted when you exit or close the shell.</span>`,'Open node shell'))return;
  let confirm='';if(cl.protected){if(!await protectConfirm(cl.name,'open a root shell on node '+o.name))return;confirm=cl.name}
  openTerm(kShort(cl.name),{container:'node › '+o.name,k8s:{cid:K.cid,node:o.name,confirm}})}
async function kShell(o){const cs=(o.row.x&&o.row.x.containers)||[];let c=cs[0]||'';
  if(cs.length>1){c=await choose2(`Shell into ${esc(o.name)}`,'<p>Which container?</p>',cs.map(x=>[x,esc(x),'']));if(!c)return}
  openTerm(kShort(kCl().name),{container:o.name+(cs.length>1?'/'+c:''),k8s:{cid:K.cid,ns:o.ns,pod:o.name,c}})}
// port forward: every port the pod / service declares, with its name; pick one or several (RabbitMQ: amqp 5672 + management 15672)
const PF_WEB=/http|web|ui|manage|dash|admin|console|grafana|kibana/i;
function kPf(o,r){const raw=((r.x&&r.x.ports)||[]).filter(Boolean),seen=new Set();
  const ports=raw.map(p=>typeof p==='object'?p:{port:+p,name:'',proto:'TCP'}).filter(p=>p.port&&!seen.has(p.port)&&seen.add(p.port));
  const tcp=ports.filter(p=>(p.proto||'TCP')==='TCP'),pre=new Set((tcp.filter(p=>PF_WEB.test(p.name)).length?tcp.filter(p=>PF_WEB.test(p.name)):tcp.slice(0,1)).map(p=>p.port));
  const row=(p,i)=>{const udp=(p.proto||'TCP')!=='TCP';return `<label class="pfrow ${udp?'dis':''}" title="${udp?'kubectl port-forward works with TCP only':''}"><input type="checkbox" data-pfi="${i}" ${pre.has(p.port)&&!udp?'checked':''} ${udp?'disabled':''}>
     <b class="mono">${p.port}</b><span class="grow">${p.name?esc(p.name):'<span class="dim">no name</span>'}${p.target&&String(p.target)!==String(p.port)?` <span class="dim small">→ pod ${esc(p.target)}</span>`:''}${p.c?` <span class="dim small">· ${esc(p.c)}</span>`:''} <span class="dim small">${esc(p.proto||'TCP')}</span></span>
     <span class="dim small">local</span><input class="mono" data-pfl="${i}" type="number" min="1024" max="65535" placeholder="${p.port>=1024?p.port:p.port+8000}" style="width:96px"></label>`};
  dlg2(`<h3>${ic('globe',18)} Port forward · ${esc(o.name)}</h3>
   ${ports.length?`<p class="small dim" style="margin:-4px 0 8px">Tick the ports to open on this computer. The local port is the same number when it is free (empty = automatic).</p><div class="pflist">${ports.map(row).join('')}</div>`
     :`<p class="small dim" style="margin:-4px 0 8px">This ${esc(o.kind.replace(/s$/,''))} declares no ports — type the port number(s).</p>`}
   <div class="row" style="gap:8px;margin-top:10px;align-items:center"><span class="small">Other port</span><input id="d2p" class="mono" type="text" placeholder="e.g. 8080 or 8080,9090" style="width:180px"><span class="dim small grow">optional, comma separated</span></div>
   <div id="d2err" class="err" style="margin-top:8px;white-space:pre-wrap"></div>
   <div class="row end" style="margin-top:8px"><button class="btn ghost" id="d2no">Cancel</button><button class="btn primary" id="d2yes">${ic('play',13)} Start</button></div>`);
  $('#d2no').onclick=closeDlg2;
  $('#d2yes').onclick=async()=>{const sel=ports.map((p,i)=>[p,i]).filter(([p,i])=>$(`[data-pfi="${i}"]`).checked).map(([p,i])=>({port:p.port,name:p.name||'',local:+$(`[data-pfl="${i}"]`).value||0}));
    for(const v of ($('#d2p').value||'').split(/[\s,]+/).filter(Boolean)){const n=+v;if(!(n>0&&n<65536)){$('#d2err').textContent=`"${v}" is not a port number`;return}if(!sel.some(x=>x.port===n))sel.push({port:n,name:'',local:0})}
    if(!sel.length){$('#d2err').textContent='Tick a port or type one';return}
    $('#d2yes').disabled=true;$('#d2err').innerHTML=`<span class="spin"></span> starting ${sel.length} forward${sel.length>1?'s':''}…`;
    try{const j=await api('/api/k8s_pf',{op:'start_many',cid:K.cid,kind:o.kind,ns:o.ns,name:o.name,ports:sel});
      if(!j.started.length){$('#d2err').textContent=j.failed.map(f=>`${f.port}: ${f.error}`).join('\n');$('#d2yes').disabled=false;return}
      closeDlg2();
      toast(j.started.map(f=>`<a href="http://127.0.0.1:${f.local}/" target="_blank" rel="noopener"><b>127.0.0.1:${f.local}</b></a> → ${f.port}${f.name?' ('+esc(f.name)+')':''}${f.reused?' <span class="dim">already running</span>':''}`).join('<br>')
        +(j.failed.length?`<br><span style="color:var(--bad)">${j.failed.map(f=>`${f.port}: ${esc(f.error)}`).join('<br>')}</span>`:''),j.failed.length?'info':'ok',12000);
      if(K.kind==='pf')renderK8Pf(j.forwards)}
    catch(e){if($('#d2err')){$('#d2err').textContent=e.message;$('#d2yes').disabled=false}}}}

// ---- detail drawer ----
function kDirty(){return K.cm&&K.sel&&K.sel.tab==='yaml'&&(K.cm.getValue?K.cm.getValue():K.cm.value)!==K.yorig}
async function k8CloseD(force){if(!K.sel)return true;if(!force&&kDirty()&&!await confirmBox('Discard your YAML changes?','Discard',true))return false;
  clearInterval(K.logT);K.logT=null;kFsStop();K.sel=null;K.cm=null;$('#k8d').classList.add('hidden');$$('#k8body tr.on').forEach(t=>t.classList.remove('on'));return true}
async function k8Detail(r,kind){if(K.sel&&!await k8CloseD())return;
  K.sel={...kSel(r,kind),tab:'overview'};
  if(kind&&kind!==K.kind)K.sel.namespaced=undefined;
  $('#k8d').innerHTML=`<div id="kdh"></div><div class="kdbody" id="kdb"></div>`;$('#k8d').classList.remove('hidden');
  K.sel.tab=K.kind==='helm'&&!kind?'values':'overview';kDHead();kTab(K.sel.tab);
  $$('#k8body tbody tr').forEach(t=>{const x=K.view[+t.dataset.i];t.classList.toggle('on',!!x&&x.name===r.name&&x.ns===r.ns)})}
function kTabs(){const k=K.sel.kind;if(K.kind==='helm'&&k==='helm')return[['values','Values'],['history','History'],['manifest','Manifest'],['notes','Notes']];
  const t=[['overview','Overview'],['yaml','YAML'],['events','Events']];if(k==='pods')t.splice(1,0,['logs','Logs'],['files','Files']);if(k==='nodes')t.splice(1,0,['files','Files']);if(k==='secrets'||k==='configmaps')t.splice(1,0,['data','Data']);
  if(['deployments','statefulsets','daemonsets','jobs'].includes(k))t.splice(1,0,['wlogs','Logs']);if(k==='deployments')t.splice(1,0,['revs','History']);return t}
function kDHead(){const s=K.sel;if(!s)return;const r=s.row||{},k=s.kind,x=r.x||{};
  const b=(op,label,icon,cls)=>`<button class="btn sm ${cls||''}" data-da="${op}">${ic(icon,13)} ${label}</button>`;
  let acts='';
  if(K.kind==='helm'&&k==='helm')acts=b('rollback','Roll back…','restart')+b('uninstall','Uninstall','trash','danger');
  else{
    if(k==='pods'){if(!NOPTY)acts+=b('shell','Shell','term','primary');acts+=b('pf','Port forward','globe')}
    if(['deployments','statefulsets','replicasets','replicationcontrollers'].includes(k))acts+=b('scale','Scale','up');
    if(['deployments','statefulsets','daemonsets'].includes(k))acts+=b('restart','Restart','restart');
    if(['deployments','statefulsets','services'].includes(k))acts+=b('pf','Port forward','globe');
    if(k==='cronjobs')acts+=b('trigger','Run now','play')+(x.suspend?b('resume','Resume','play'):b('suspend','Suspend','stop'));
    if(k==='nodes'){if(!NOPTY)acts+=b('nshell','Shell','term','primary')}
    if(k==='nodes')acts+=(x.unschedulable?b('uncordon','Uncordon','check'):b('cordon','Cordon','stop'))+b('drain','Drain','alert');
    if(k==='crds'&&x.resource)acts+=b('crlist',`Show ${esc(x.kind||'resources')}`,'list','primary');
    if(k!=='events'&&k!=='crds')acts+=b('delete','Delete','trash','danger')}
  const ti=K.kind==='helm'?'k8s':(KT[k]||{}).i||'code';
  if(!$('#kdh'))return;
  $('#kdh').innerHTML=`<div class="dr-head"><div class="dr-ico run" style="${r.st==='bad'?'background:rgba(255,77,109,.12);color:var(--bad);box-shadow:none':r.st==='warn'?'background:rgba(255,176,32,.12);color:var(--warn);box-shadow:none':''}">${ic(ti,22)}</div>
    <div style="flex:1;min-width:0"><h2 class="kcp">${esc(s.name)}${cpBtn(s.name,(KOBJ[k]||'name').toLowerCase()+(KOBJ[k]?' name':''))}</h2><div class="dr-sub"><span>${esc(K.kind==='helm'&&k==='helm'?'Helm release':(KOBJ[k]||(K.cr?K.cr.kind:k)))}</span>${s.ns?`<span class="kcp">${ic('folder',13)} ${esc(s.ns)}${cpBtn(s.ns,'namespace')}</span>`:''}${r.created?`<span>age ${kAgo(r.created)}</span>`:''}
    ${(r.cells||[]).slice(0,3).map((c,i)=>c&&K.data&&K.data.cols[i]?`<span class="dim">${esc(K.data.cols[i])}:</span>${kCell(c)}`:'').join(' ')}</div></div>
    <button class="icon-btn" id="kdx" title="Close (Esc)">${ic('x',16)}</button></div>
   <div class="dr-actions">${acts}</div>
   <nav class="dtabs" id="kdtabs">${kTabs().map(([t,l])=>`<a data-kt="${t}" class="${s.tab===t?'on':''}">${l}</a>`).join('')}</nav>`;
  $('#kdx').onclick=()=>k8CloseD();
  $('#kdh .dr-sub').onclick=e=>{const g=e.target.closest('[data-go]');if(g)kGo(JSON.parse(g.dataset.go),s.ns)};
  $('#kdtabs').onclick=async e=>{const a=e.target.closest('[data-kt]');if(!a||a.dataset.kt===K.sel.tab)return;if(kDirty()&&!await confirmBox('Discard your YAML changes?','Discard',true))return;kTab(a.dataset.kt)};
  $$('#k8d [data-da]').forEach(btn=>btn.onclick=()=>{const op=btn.dataset.da;
    if(op==='crlist'){K.cr={resource:x.resource,namespaced:x.namespaced,kind:x.kind};k8CloseD(true);K.data=null;K.pick.clear();renderK8Head();k8Load();return}
    if(op==='rollback'||op==='uninstall')return kHelmAct(op);
    kAct(op,s.row||{name:s.name,ns:s.ns,x:{}},s.kind)})}
async function kTab(t){const s=K.sel;if(!s)return;
  clearInterval(K.logT);K.logT=null;
  if(t!=='files')kFsStop();
  s.tab=t;K.cm=null;$$('#kdtabs a').forEach(a=>a.classList.toggle('on',a.dataset.kt===t));const body=$('#kdb');if(!body)return;body.dataset.tab=t;
  body.ondragenter=body.ondragover=body.ondragleave=body.ondrop=null;body.classList.remove('kfdz');
  const base={cid:K.cid,kind:s.kind,namespaced:s.namespaced,ns:s.ns,name:s.name};
  const load=`<div class="mut" style="padding:30px;text-align:center"><span class="spin"></span></div>`;
  const fail=e=>{if(K.sel===s&&s.tab===t)body.innerHTML=`<div class="note bad" style="white-space:pre-wrap">${esc(e.message)}</div>`};
  body.onclick=null;if(t==='revs')return kRevs(s,body);if(t==='wlogs')return kWLogs(s,body);
  if(t==='overview'){body.innerHTML=load;try{const j=await api('/api/k8s_describe',base);if(K.sel!==s||s.tab!==t)return;
      body.innerHTML=`<pre class="kpre">${esc(j.text).replace(/^([A-Z][\w ()/-]*:)/gm,'<span class="k">$1</span>')}</pre>`}catch(e){fail(e)}return}
  if(t==='yaml'){body.innerHTML=load;try{const j=await api('/api/k8s_yaml',base);if(K.sel!==s||s.tab!==t)return;K.yorig=j.yaml;
      body.innerHTML=`<div class="row" style="margin-bottom:10px"><span class="dim small grow">Edit and save — Kubeock runs <code>kubectl replace</code>. If someone changed it meanwhile, saving fails instead of overwriting.</span>
        <button class="btn sm ghost" id="kyrel">${ic('restart',13)} Reload</button><button class="btn sm primary" id="kysave">${ic('check',13)} Save</button></div><div class="kyaml" id="kyed"></div>`;
      if(window.CodeMirror)K.cm=CodeMirror($('#kyed'),{value:j.yaml,mode:'yaml',theme:'material-darker',lineNumbers:true,indentUnit:2,tabSize:2,
        extraKeys:{'Ctrl-S':()=>$('#kysave').click(),'Cmd-S':()=>$('#kysave').click(),Tab:cm=>cm.replaceSelection('  ')}});
      else{const ta=document.createElement('textarea');ta.value=j.yaml;ta.style.cssText='width:100%;height:100%;background:#05060a;color:#d7dbea;border:0;font:12.5px/1.5 var(--mono);padding:10px';$('#kyed').appendChild(ta);K.cm=ta}
      $('#kyrel').onclick=async()=>{if(kDirty()&&!await confirmBox('Discard your YAML changes?','Discard',true))return;kTab('yaml')};
      $('#kysave').onclick=()=>busy($('#kysave'),async()=>{const y=K.cm.getValue?K.cm.getValue():K.cm.value;if(y===K.yorig){toast('No changes','info',1500);return}
        if(!await kDiffConfirm(y,s.ns,'Save '+s.name))return;
        try{const r=await api('/api/k8s_apply',{cid:K.cid,yaml:y,mode:'replace'});toast(esc(r.output||'saved'),'ok');K.yorig=y;setTimeout(()=>{k8Load(true);if(K.sel===s&&s.tab==='yaml')kTab('yaml')},700)}
        catch(e){toast(esc(e.message),'bad',9000)}})}catch(e){fail(e)}return}
  if(t==='events'){body.innerHTML=load;try{const j=await api('/api/k8s_events',{...base,objkind:KOBJ[s.kind]||(K.cr?K.cr.kind:'')});if(K.sel!==s||s.tab!==t)return;
      body.innerHTML=j.events.length?`<table class="kt"><thead><tr><th>Type</th><th>Reason</th><th>Message</th><th>Count</th><th>Source</th><th>Last seen</th></tr></thead><tbody>${j.events.map(e=>`<tr><td class="${e.type==='Warning'?'kc-warn':''}">${esc(e.type)}</td><td>${esc(e.reason)}</td><td class="msg">${esc(e.msg)}</td><td>${e.count}</td><td>${esc(e.src)}</td><td>${kAgo(e.t)}</td></tr>`).join('')}</tbody></table>`
        :`<div class="empty">No recent events. <span class="dim small">(Kubernetes keeps events for about an hour.)</span></div>`}catch(e){fail(e)}return}
  if(t==='data'){body.innerHTML=load;try{
      if(s.kind==='secrets'){const j=await api('/api/k8s_secret',base);if(K.sel!==s)return;kSecretEd(s,body,j)}
      else{const j=await api('/api/k8s_yaml',base);if(K.sel!==s)return;body.innerHTML=`<pre class="kpre">${esc(j.yaml.replace(/^[\s\S]*?\ndata:\n/,'data:\n').replace(/\nkind:[\s\S]*$/,''))}</pre>`}
    }catch(e){fail(e)}return}
  if(t==='logs')return kLogs(s,body);
  if(t==='files')return kFiles(s,body);
  if(['values','history','manifest','notes'].includes(t)){const r=s.row||{};body.innerHTML=load;
    try{if(t==='history'){const j=await api('/api/k8s_helm',{cid:K.cid,op:'history',ns:s.ns,name:s.name});if(K.sel!==s)return;
        body.innerHTML=`<table class="kt"><thead><tr><th>Revision</th><th>Updated</th><th>Status</th><th>Chart</th><th>App version</th><th>Description</th><th></th></tr></thead><tbody>${j.history.slice().reverse().map(h=>`<tr><td><b>${h.revision}</b></td><td>${esc(String(h.updated||'').slice(0,19).replace('T',' '))}</td><td class="${h.status==='deployed'?'kc-ok':/fail/.test(h.status)?'kc-bad':''}">${esc(h.status)}</td><td>${esc(h.chart)}</td><td>${esc(h.app_version)}</td><td class="msg">${esc(h.description)}</td><td>${h.status!=='deployed'?`<button class="btn sm" data-rb="${h.revision}">Roll back</button>`:''}</td></tr>`).join('')}</tbody></table>`;
        $$('#kdb [data-rb]').forEach(b=>b.onclick=()=>kHelmAct('rollback',+b.dataset.rb))}
      else{const j=await api('/api/k8s_helm',{cid:K.cid,op:t,ns:s.ns,name:s.name,all:t==='values'&&s.allv});if(K.sel!==s)return;
        body.innerHTML=(t==='values'?`<div class="row" style="margin-bottom:10px"><span class="grow dim small">${s.allv?'All values (chart defaults + yours)':'Values you set (user-supplied)'}</span><button class="btn sm ghost" id="kallv">${s.allv?'Only mine':'Show all'}</button></div>`:'')+`<pre class="kpre">${esc(j.text||'(empty)')}</pre>`;
        $('#kallv')&&($('#kallv').onclick=()=>{s.allv=!s.allv;kTab('values')})}}catch(e){fail(e)}}}
// Secret Data tab (like Lens): every key with its value hidden; the eye shows it and makes it editable; Save writes
// only the changed / added / removed keys (the server refuses if someone changed the secret meanwhile).
function kSecretEd(s,body,j){
  const dec=v=>{try{const b=atob(v);try{return {t:decodeURIComponent(escape(b)),bin:false}}catch(_){return {t:b,bin:true}}}catch(_){return {t:v,bin:true}}};
  const st={rv:j.rv,keys:Object.keys(j.data).sort().map(k=>{const d=dec(j.data[k]);return {k,orig:d.t,v:d.t,bin:d.bin,show:false,isNew:false,del:false}})};
  const dirty=()=>st.keys.some(x=>x.isNew?(!x.del&&x.k):(x.del||x.v!==x.orig));
  const draw=()=>{
    body.innerHTML=`<div class="dim small" style="margin-bottom:10px">Type <code>${esc(j.type)}</code> · values stay hidden until you press ${ic('eye',12)}. Edit a value, then <b>Save</b>.</div>
      <div class="kdata ksed">${st.keys.map((x,i)=>x.del?'':`<div class="ksv">
        <div class="kh">${ic('lock',13)} ${x.isNew?`<input class="ksk" data-kn="${i}" placeholder="key name" value="${esc(x.k)}" spellcheck="false">`:`<b>${esc(x.k)}</b>`}
          ${!x.isNew&&x.v!==x.orig?'<span class="pill warn">changed</span>':''}${x.bin?'<span class="pill" title="Not text: shown as is, cannot be edited here (use YAML)">binary</span>':''}<span class="grow"></span>
          <button class="icon-btn sm" data-rev="${i}" title="${x.show?'Hide':'Show and edit'}">${ic(x.show?'eyeoff':'eye',14)}</button>
          <button class="icon-btn sm" data-cpy="${i}" title="Copy value">${ic('copy',14)}</button>
          <button class="icon-btn sm" data-del="${i}" title="Remove this key">${ic('trash',14)}</button></div>
        ${x.show||x.isNew?`<textarea class="ksval" data-val="${i}" rows="${Math.min(12,Math.max(1,x.v.split('\n').length))}" spellcheck="false" ${x.bin?'readonly':''}>${esc(x.v)}</textarea>`:`<pre class="ksmask" data-rev2="${i}" title="Click to show">••••••••••••</pre>`}</div>`).join('')||'<div class="empty">No data</div>'}</div>
      <div class="row" style="gap:8px;margin-top:12px"><button class="btn sm ghost" id="ksadd">${ic('plus',13)} Add key</button><span class="grow"></span>
        <button class="btn sm ghost" id="ksundo" ${dirty()?'':'disabled'}>Undo changes</button><button class="btn sm primary" id="kssave" ${dirty()?'':'disabled'}>${ic('check',13)} Save</button></div>`;
    const upd=()=>{const d=dirty();$('#kssave').disabled=!d;$('#ksundo').disabled=!d};
    $$('#kdb [data-rev],#kdb [data-rev2]').forEach(b=>b.onclick=()=>{const x=st.keys[+(b.dataset.rev??b.dataset.rev2)];x.show=!x.show;draw()});
    $$('#kdb [data-cpy]').forEach(b=>b.onclick=()=>{navigator.clipboard?.writeText(st.keys[+b.dataset.cpy].v);toast('Copied','ok',1500)});
    $$('#kdb [data-del]').forEach(b=>b.onclick=()=>{const x=st.keys[+b.dataset.del];if(x.isNew)st.keys.splice(+b.dataset.del,1);else x.del=true;draw()});
    $$('#kdb [data-val]').forEach(t=>t.oninput=()=>{const x=st.keys[+t.dataset.val];x.v=t.value;t.rows=Math.min(12,Math.max(1,t.value.split('\n').length));upd()});
    $$('#kdb [data-kn]').forEach(t=>t.oninput=()=>{st.keys[+t.dataset.kn].k=t.value.trim();upd()});
    $('#ksadd').onclick=()=>{st.keys.push({k:'',orig:'',v:'',bin:false,show:true,isNew:true,del:false});draw();const n=$$('#kdb [data-kn]');n.length&&n[n.length-1].focus()};
    $('#ksundo').onclick=()=>{st.keys=st.keys.filter(x=>!x.isNew);st.keys.forEach(x=>{x.v=x.orig;x.del=false});draw()};
    $('#kssave').onclick=()=>busy($('#kssave'),async()=>{
      const set={},remove=[],have=new Set(st.keys.filter(x=>!x.isNew&&!x.del).map(x=>x.k));
      for(const x of st.keys){if(x.isNew){if(x.del||!x.k)continue;if(!/^[-._a-zA-Z0-9]{1,253}$/.test(x.k)){toast(`Invalid key name <b>${esc(x.k)}</b>: letters, digits, - _ . only`,'bad');return}
          if(have.has(x.k)||x.k in set){toast(`Key <b>${esc(x.k)}</b> is there already`,'bad');return}set[x.k]=x.v}
        else if(x.del)remove.push(x.k);else if(x.v!==x.orig&&!x.bin)set[x.k]=x.v}
      const n=Object.keys(set).length,m=remove.length;if(!n&&!m)return;
      if(!await confirmBox(`Save secret <b>${esc(s.name)}</b> in <b>${esc(s.ns)}</b>?<br><span class="small">${n?`Set ${n} key${n==1?'':'s'}: ${Object.keys(set).map(esc).join(', ')}`:''}${n&&m?'<br>':''}${m?`<span class="bad">Remove ${m}: ${remove.map(esc).join(', ')}</span>`:''}<br>Pods read new values only after a restart (env vars) or after a short delay (mounted files).</span>`,'Save',!!m))return;
      try{const r=await api('/api/k8s_secret',{cid:K.cid,ns:s.ns,name:s.name,op:'save',rv:st.rv,set,remove});if(K.sel!==s)return;
        toast(`Secret <b>${esc(s.name)}</b> saved`,'ok');kSecretEd(s,body,r)}
      catch(e){toast(esc(e.message),'bad',9000)}})};
  draw()}
async function kHelmAct(op,rev){const s=K.sel;if(!s)return;
  try{if(op==='uninstall'){if(!await confirmBox(`Uninstall Helm release <b>${esc(s.name)}</b> from <b>${esc(s.ns)}</b>? All its resources are deleted.`,'Uninstall',true))return;
      await api('/api/k8s_helm',{cid:K.cid,op,ns:s.ns,name:s.name});k8CloseD(true);toast(`<b>${esc(s.name)}</b> uninstalled`,'ok');k8Load();return}
    if(rev==null){const v=await kPrompt(`Roll back ${esc(s.name)}`,'Revision number',String(Math.max(1,(+((s.row||{}).x||{}).revision||2)-1)),'number');if(v==null)return;rev=+v}
    if(!await confirmBox(`Roll back <b>${esc(s.name)}</b> to revision <b>${rev}</b>?`,'Roll back'))return;
    await api('/api/k8s_helm',{cid:K.cid,op:'rollback',ns:s.ns,name:s.name,revision:rev});toast(`<b>${esc(s.name)}</b> rolled back to ${rev}`,'ok');k8Load();if(K.sel===s)kTab('history')}
  catch(e){toast(esc(e.message),'bad',8000)}}
function kLogs(s,body){const cs=((s.row||{}).x||{}).containers||[],ini=((s.row||{}).x||{}).init||[];
  const st=s.log||(s.log={c:cs[0]||'',tail:'500',prev:false,ts:false,follow:true,q:''});
  body.innerHTML=`<div class="klogbar">${cs.length+ini.length>1?`<select id="klc">${cs.map(c=>`<option value="${esc(c)}" ${c===st.c?'selected':''}>${esc(c)}</option>`).join('')}${ini.map(c=>`<option value="${esc(c)}" ${c===st.c?'selected':''}>init: ${esc(c)}</option>`).join('')}<option value="*" ${st.c==='*'?'selected':''}>All containers</option></select>`:''}
    <select id="klt">${['100','500','2000','10000'].map(n=>`<option value="${n}" ${n===st.tail?'selected':''}>Last ${n}</option>`).join('')}</select>
    <label class="toggle" title="Logs of the previous (crashed) container"><input type="checkbox" id="klp" ${st.prev?'checked':''}><span></span>Previous</label>
    <label class="toggle"><input type="checkbox" id="klts" ${st.ts?'checked':''}><span></span>Timestamps</label>
    <label class="toggle"><input type="checkbox" id="klf" ${st.follow?'checked':''}><span></span>Follow</label>
    <div class="search"><span>${ic('search',14)}</span><input id="klq" placeholder="Filter lines…" value="${esc(st.q)}"></div>
    <button class="btn sm ghost" id="klcp" title="Copy">${ic('copy',13)}</button><button class="btn sm ghost" id="kldl" title="Download">${ic('download',13)}</button></div>
    <pre class="kpre" id="klout"><span class="spin"></span></pre>`;
  let text='';
  const show=()=>{const o=$('#klout');if(!o)return;const q=st.q.toLowerCase();const atEnd=o.scrollHeight-o.scrollTop-o.clientHeight<60;
    const lines=q?text.split('\n').filter(l=>l.toLowerCase().includes(q)):null;o.textContent=(lines?lines.join('\n'):text)||'(no output)';if(atEnd||!o.dataset.done){o.scrollTop=1e9;o.dataset.done=1}};
  const load=async()=>{if(K.sel!==s||s.tab!=='logs')return;try{const j=await api('/api/k8s_logs',{cid:K.cid,ns:s.ns,name:s.name,container:st.c,tail:+st.tail,previous:st.prev,timestamps:st.ts});
      if(K.sel!==s||s.tab!=='logs')return;text=j.text;show()}catch(e){const o=$('#klout');if(o&&K.sel===s){o.textContent=e.message;clearInterval(K.logT);K.logT=null}}};
  const follow=()=>{clearInterval(K.logT);K.logT=st.follow&&!st.prev?setInterval(()=>{if(!document.hidden)load()},3000):null};
  $('#klc')&&($('#klc').onchange=e=>{st.c=e.target.value;load()});$('#klt').onchange=e=>{st.tail=e.target.value;load()};
  $('#klp').onchange=e=>{st.prev=e.target.checked;load();follow()};$('#klts').onchange=e=>{st.ts=e.target.checked;load()};
  $('#klf').onchange=e=>{st.follow=e.target.checked;follow()};$('#klq').oninput=e=>{st.q=e.target.value;show()};
  $('#klcp').onclick=()=>{navigator.clipboard?.writeText($('#klout').textContent);toast('Copied','ok',1500)};
  $('#kldl').onclick=()=>{const a=document.createElement('a');a.href=URL.createObjectURL(new Blob([text],{type:'text/plain'}));a.download=`${s.name}${st.c&&st.c!=='*'?'-'+st.c:''}.log`;a.click();setTimeout(()=>URL.revokeObjectURL(a.href),5000)};
  load();follow()}

// ---- files in a pod / on a node ----
function kFsTgt(s){return s.kind==='nodes'?{cid:K.cid,node:s.name}:{cid:K.cid,ns:s.ns,pod:s.name,c:(s.fs&&s.fs.c)||''}}
function kFsKey(t){return t.cid+'|'+(t.node?'node:'+t.node:t.ns+'/'+t.pod+'/'+t.c)}
function kFsStop(){K.fsPaste=null;const n=K.fsNode;K.fsNode=null;if(n)raw('/api/k8s_fs',{op:'close',...n}).catch(()=>{})}
function kFsUrl(t,path,k,inline){const p=new URLSearchParams({...t,path,t:TOKEN,k:k||'file'});if(inline)p.set('inline','1');return '/k8s_dl?'+p}
document.addEventListener('paste',e=>{if(!K.fsPaste)return;const tg=e.target;if(tg&&tg.closest&&tg.closest('input,textarea,select,.CodeMirror,.xterm,#modal:not(.hidden),#modal2'))return;K.fsPaste(e)});
async function kFiles(s,body){const cs=((s.row||{}).x||{}).containers||[],node=s.kind==='nodes';
  const f=s.fs||(s.fs={c:cs[0]||'',path:null,data:null,q:'',sel:new Set(),last:-1,confirm:''});
  if(node&&!f.ok){body.innerHTML=`<div class="note" style="line-height:1.6"><b>${ic('folder',15)} Files on node ${esc(s.name)}</b><br><span class="small dim">Like the node shell, Kubeock starts a small privileged pod (<code>busybox</code>, in <code>kube-system</code>) on this node and works in the node's own filesystem as <b>root</b>. The pod is deleted when you leave this tab, and stops by itself after 3 hours.</span>
      <div class="row" style="margin-top:12px"><button class="btn primary sm" id="kfok">${ic('folder',13)} Open node files</button></div></div>`;
    $('#kfok').onclick=()=>{f.ok=true;kFiles(s,body)};return}
  const tgt=()=>kFsTgt(s),alive=()=>K.sel===s&&s.tab==='files'&&$('#kflist'),join=(d,n)=>d.replace(/\/$/,'')+'/'+n;
  body.innerHTML=`<div class="kfbar">${cs.length>1?`<select id="kfc" title="Container">${cs.map(c=>`<option value="${esc(c)}" ${c===f.c?'selected':''}>${esc(c)}</option>`).join('')}</select>`:''}
     <button class="btn sm" id="kfup" title="Parent folder (Backspace)">${ic('up',13)}</button><button class="btn sm" id="kfroot" title="Root folder">/</button>
     <input id="kfpath" class="mono" spellcheck="false" placeholder="/path/to/folder or file"><button class="btn sm primary" id="kfgo">Go</button><button class="btn sm ghost" id="kfre" title="Reload">${ic('restart',13)}</button></div>
   <div class="kfbar"><div class="search" style="flex:1;min-width:120px"><span>${ic('search',14)}</span><input id="kfq" placeholder="Filter in this folder… (Enter = find in all sub-folders)" value="${esc(f.q)}"></div>
     <button class="btn sm" id="kffind" title="Find files by name, or text inside files (grep), in this folder and all sub-folders">${ic('search',13)} Find</button>
     <button class="btn sm" id="kfmk" title="New folder">${ic('plus',13)} Folder</button>
     <button class="btn sm" id="kfupl" title="Upload files from this computer (or drop files / folders on this list)">${ic('upload',13)} Upload</button><button class="btn sm" id="kfupd" title="Upload a whole folder">${ic('folder',13)}</button>
     <input type="file" id="kffile" multiple class="hidden"><input type="file" id="kfdir" webkitdirectory multiple class="hidden">
     <button class="btn sm" id="kfpaste" title="Paste here (Ctrl V)">${ic('copy',13)} Paste</button></div>
   <div id="kfprog" class="hidden"></div>
   <div id="kflist" class="kflist" tabindex="0"><div class="mut" style="padding:24px;text-align:center"><span class="spin"></span></div></div>
   <div id="kfsel" class="kfsel hidden"></div>
   <div class="kfdrop" id="kfdrop"></div>
   <div class="dim small" style="margin-top:6px">Click selects (Ctrl / Shift for more) · double-click opens · <kbd>Ctrl C</kbd> <kbd>Ctrl X</kbd> <kbd>Ctrl V</kbd> copy, cut, paste · <kbd>Del</kbd> delete · <kbd>F2</kbd> rename · drag rows onto a folder to move (hold Ctrl to copy) · drop files from your computer to upload</div>`;
  const conf=async what=>{const cl=kCl();if(!cl||!cl.protected)return {};if(!f.confirm){if(!await protectConfirm(cl.name,what))throw new Error('Cancelled');f.confirm=cl.name}return {confirm_server:f.confirm}};
  const fs=async(op,o,what)=>api('/api/k8s_fs',{op,...tgt(),...o,...(what?await conf(what):{})});
  const cur=()=>f.data&&f.data.kind==='dir'?f.data.path:null;
  const label=node?'node '+s.name:s.name;
  const load=async(p,keepSel)=>{f.path=p;$('#kfpath').value=p;if(!keepSel)f.sel.clear();
    try{const j=await api('/api/k8s_fs',{op:'ls',...tgt(),path:p});if(!alive())return;f.data=j;if(node)K.fsNode={cid:K.cid,node:s.name};
      if(j.kind==='dir')lss('kubeock.kfpath.'+kFsKey(tgt()),j.path);$('#kfpath').value=j.path;render()}
    catch(e){if(!alive())return;f.data=null;$('#kflist').innerHTML=`<div class="note warn" style="margin:10px;white-space:pre-wrap">${esc(e.message)}</div>`}};
  const view=()=>{const d=f.data;if(!d)return[];const q=f.q.toLowerCase();return d.items.map((it,i)=>[it,i]).filter(([it])=>!q||it.name.toLowerCase().includes(q))};
  const clipHere=()=>K.fclip&&K.fclip.key===kFsKey(tgt());
  const render=()=>{const d=f.data;if(!d||!alive())return;const when=t=>{if(!t)return'';const x=Date.now()/1000-t;return x<3600?Math.max(1,Math.round(x/60))+'m ago':x<86400?Math.round(x/3600)+'h ago':x<86400*60?Math.round(x/86400)+'d ago':new Date(t*1000).toLocaleDateString()};
    const cut=clipHere()&&K.fclip.move?new Set(K.fclip.paths):new Set();
    $('#kflist').innerHTML=view().map(([it,i])=>{const full=d.kind==='file'?d.path:join(d.path,it.name);
      return `<div class="kfrow ${it.type} ${f.sel.has(it.name)?'on':''} ${cut.has(full)?'cut':''}" data-i="${i}" draggable="${d.kind==='dir'}">
       <span class="fbic">${ic(it.type==='dir'?'folder':it.type==='link'?'chev':'file',15)}</span><span class="fbname" title="${esc(it.name)}">${esc(it.name)}</span>
       <span class="dim small mono">${it.type==='dir'?'':fmtB(it.size)}</span><span class="dim small">${when(it.mtime)}</span>
       <span class="fbacts">${it.type==='file'?`<button class="btn sm ghost" data-ka="tail" title="Follow: show new lines as they are written (logs)">${ic('logs',13)}</button>`:''}${it.type==='file'&&it.size<=5e6?`<button class="btn sm ghost" data-ka="copytxt" title="Copy the file's text to the clipboard">${ic('copy',13)}</button><button class="btn sm ghost" data-ka="view" title="Open in a new browser tab">${ic('file',13)}</button>`:''}
         ${it.type==='dir'?`<button class="btn sm ghost" data-ka="tar" title="Download this folder as .tar">${ic('download',13)} .tar</button>`:`<button class="btn sm ghost" data-ka="dl" title="Download">${ic('download',13)}</button>`}
         ${d.kind==='dir'?`<button class="btn sm ghost" data-ka="ren" title="Rename (F2)">${ic('edit',13)}</button><button class="btn sm ghost" data-ka="rm" title="Delete (Del)">${ic('trash',13)}</button>`:''}</span></div>`}).join('')
      ||`<div class="dim" style="padding:20px;text-align:center">${f.q?'Nothing matches':'Empty folder'}</div>`;
    selBar()};
  const selBar=()=>{const n=f.sel.size,el=$('#kfsel'),pb=$('#kfpaste');if(!el)return;
    const c=clipHere();pb.disabled=!c;pb.innerHTML=`${ic('copy',13)} Paste${c?` (${K.fclip.paths.length})`:''}`;pb.title=c?`${K.fclip.move?'Move':'Copy'} ${K.fclip.paths.length} item(s) here (Ctrl V)`:K.fclip?'The copied items are in another pod / node: paste works inside the same one':'Copy (Ctrl C) or cut (Ctrl X) files first';
    el.classList.toggle('hidden',!n);if(!n)return;
    el.innerHTML=`<b>${n} selected</b><span class="grow"></span><button class="btn sm" data-sa="copy">${ic('copy',13)} Copy</button><button class="btn sm" data-sa="cut">Cut</button><button class="btn sm" data-sa="dl">${ic('download',13)} Download</button><button class="btn sm danger" data-sa="rm">${ic('trash',13)} Delete</button><button class="btn sm ghost" data-sa="none">${ic('x',13)}</button>`};
  const selItems=()=>f.data?f.data.items.filter(it=>f.sel.has(it.name)):[];
  const fullOf=it=>f.data.kind==='file'?f.data.path:join(f.data.path,it.name);
  const toClip=move=>{const its=selItems();if(!its.length||!cur())return;K.fclip={key:kFsKey(tgt()),paths:its.map(fullOf),move,label};
    navigator.clipboard?.writeText(K.fclip.paths.join('\n')).catch(()=>{});
    toast(`${move?'Cut':'Copied'} ${its.length} item${its.length>1?'s':''} — open a folder and press <kbd>Ctrl V</kbd>`,'ok',2500);render()};
  const paste=async(dst,clip,move)=>{clip=clip||K.fclip;dst=dst||cur();if(!clip||!dst)return;
    if(clip.key!==kFsKey(tgt())){toast('Those files were copied in another pod / node. Paste works inside the same one (use Download + Upload between pods).','info',6000);return}
    move=move==null?clip.move:move;
    try{const j=await fs('paste',{paths:clip.paths,dst,move},`${move?'move':'copy'} files in ${label}`);
      if(move&&clip===K.fclip)K.fclip=null;
      toast(`${move?'Moved':'Copied'} ${clip.paths.length-j.skipped.length-j.failed.length} item(s)`+(j.skipped.length?` · skipped (already there): ${j.skipped.map(esc).join(', ')}`:'')+(j.failed.length?` · failed: ${j.failed.map(esc).join(', ')}`:''),j.failed.length||j.skipped.length?'info':'ok',j.skipped.length?7000:3000)}
    catch(e){if(e.message!=='Cancelled')toast(esc(e.message),'bad')}
    if(alive()&&f.data)load(f.data.path,true)};
  const rm=async its=>{if(!its.length)return;
    if(!await confirmBox(`Delete ${its.length>1?`<b>${its.length} items</b>`:`<b>${esc(its[0].name)}</b>`} from <b>${esc(label)}</b>?<pre class="term" style="max-height:28vh;overflow:auto;margin-top:8px">${its.map(it=>esc(fullOf(it))+(it.type==='dir'?'/   (folder and everything in it)':'')).join('\n')}</pre><span class="small dim">This can't be undone.</span>`,'Delete',true))return;
    try{await fs('rm',{paths:its.map(fullOf)},`delete files in ${label}`);toast(`Deleted ${its.length} item${its.length>1?'s':''}`,'ok')}catch(e){if(e.message!=='Cancelled')toast(esc(e.message),'bad')}
    load(f.data.path)};
  const ren=async it=>{const n=await kPrompt('Rename','New name',it.name);if(!n||n===it.name)return;
    try{await fs('rename',{path:fullOf(it),to:n},`rename files in ${label}`);f.sel=new Set([n])}catch(e){if(e.message!=='Cancelled')toast(esc(e.message),'bad')}load(f.data.path,true)};
  const follow1=p=>followDlg(label,p,off=>api('/api/k8s_fs',{op:'tail',...tgt(),path:p,offset:off}));
  const dl=it=>{const a=document.createElement('a');a.href=kFsUrl(tgt(),fullOf(it),it.type==='dir'?'dir':'file');a.download=it.name+(it.type==='dir'?'.tar':'');document.body.appendChild(a);a.click();a.remove()};
  const open=it=>{if(it.type==='dir'||it.type==='link')load(fullOf(it));else dl(it)};
  const act=async(a,it)=>{if(a==='dl'||a==='tar'){dl(it);toast(`Downloading <b>${esc(it.name)}${a==='tar'?'.tar':''}</b>`,'ok');return}
    if(a==='view')return window.open(kFsUrl(tgt(),fullOf(it),'file',true),'_blank');
    if(a==='ren')return ren(it);if(a==='rm')return rm([it]);if(a==='tail')return follow1(fullOf(it));
    if(a==='copytxt'){try{const r=await fetch(kFsUrl(tgt(),fullOf(it),'file',true));if(!r.ok)throw new Error(await r.text());const t=await r.text();await navigator.clipboard.writeText(t);toast(`Copied the text of <b>${esc(it.name)}</b>`,'ok')}catch(e){toast('Copy failed: '+esc(e.message),'bad')}}};
  // ---- upload (button, drop, Ctrl V with files) ----
  const upload=async(items,dir)=>{items=(items||[]).map(x=>x instanceof File?{file:x,rel:x.webkitRelativePath||x.name}:x).filter(x=>x&&x.rel);
    dir=dir||cur();if(!items.length)return;if(!dir){toast('Open a folder first','info');return}
    if(f.up){toast('An upload is already running','info');return}
    let extra;try{extra=await conf(`upload files to ${label}`)}catch(_){return}
    const files=items.filter(x=>!x.dir),dirs=items.filter(x=>x.dir);
    let over=false;if(dir===cur()){const have=new Set(f.data.items.filter(i=>i.type!=='dir').map(i=>i.name)),ex=files.filter(x=>!x.rel.includes('/')&&have.has(x.rel)).map(x=>x.rel);
      if(ex.length){const a=await choose2(`${ic('alert',20)} Already there`,`<p>In <code>${esc(dir)}</code>:</p><pre class="term" style="max-height:30vh;overflow:auto">${ex.map(esc).join('\n')}</pre>`,[['skip','Keep existing files'],['over','Replace','danger']]);if(!a)return;over=a==='over'}}
    if(dirs.length){try{for(const x of dirs)await fs('mkdir',{path:join(dir,x.rel),...extra})}catch(e){toast(esc(e.message),'bad')}}
    if(!files.length){load(f.data.path,true);return}
    f.up=true;const P=$('#kfprog');P.classList.remove('hidden');const total=files.reduce((a,x)=>a+x.file.size,0);let doneB=0,ok=0,kept=0;const bad=[];
    P.innerHTML=`<div class="note" style="margin-bottom:8px"><div class="row" style="gap:8px;margin-bottom:6px"><b>${ic('upload',14)} Uploading to <code>${esc(dir)}</code></b><span class="grow"></span><span class="dim small mono" id="kfcnt"></span></div><div class="mbar"><i id="kfbar" style="width:0%"></i></div><div class="dim small mono" id="kfcur" style="margin-top:6px;white-space:nowrap;overflow:hidden;text-overflow:ellipsis"></div><div id="kfbad"></div></div>`;
    const ui=c=>{const b=$('#kfbar');if(b)b.style.width=(total?doneB/total*100:100).toFixed(1)+'%';const n=$('#kfcnt');if(n)n.textContent=`${ok+kept+bad.length} / ${files.length} · ${fmtB(doneB)} / ${fmtB(total)}`;const u=$('#kfcur');if(u&&c!=null)u.textContent=c};
    const one=(x,cs)=>new Promise((res,rej)=>{const q=new URLSearchParams({...tgt(),path:join(dir,x.rel),overwrite:over?'1':'0',...extra,...(cs?{confirm_server:cs}:{})});
      const r=new XMLHttpRequest();r.open('POST','/k8s_up?'+q);r.setRequestHeader('X-Kubeock',TOKEN);r.setRequestHeader('Content-Type','application/octet-stream');
      const b0=doneB;r.upload.onprogress=e=>{if(e.lengthComputable){doneB=b0+x.file.size*e.loaded/e.total;ui(x.rel)}};
      r.onload=()=>{doneB=b0;try{res(JSON.parse(r.responseText))}catch(_){rej(new Error('HTTP '+r.status))}};r.onerror=()=>{doneB=b0;rej(new Error('connection to Kubeock lost'))};r.send(x.file)});
    for(const x of files){const b0=doneB;
      try{let j=await one(x);
        if(j.protected&&await protectConfirm(j.protected,j.what)){f.confirm=j.protected;extra={confirm_server:j.protected};j=await one(x)}
        if(j.need_sudo&&await askSudo(j.need_sudo))j=await one(x);
        if(j.ok)ok++;else if(j.exists)kept++;else bad.push(x.rel+': '+(j.error||(j.protected?'cancelled':j.need_sudo?'sudo password needed':'failed')))}
      catch(e){bad.push(x.rel+': '+e.message)}
      doneB=b0+x.file.size;ui(x.rel)}
    f.up=false;const bar=$('#kfbar');if(bar)bar.style.background=bad.length?'var(--warn)':'var(--ok)';ui(bad.length?'':'done'+(kept?` · ${kept} kept as they were`:''));
    if(bad.length){const el=$('#kfbad');if(el)el.innerHTML=`<pre class="term" style="max-height:20vh;overflow:auto;margin-top:8px;color:var(--bad)">${bad.slice(0,200).map(esc).join('\n')}</pre>`;toast(`${ok} uploaded, ${bad.length} failed`,'bad',8000)}
    else{toast(`${ok} file${ok==1?'':'s'} uploaded to <b>${esc(dir)}</b>${kept?` (${kept} kept)`:''}`,'ok');setTimeout(()=>{const p=$('#kfprog');if(p&&!f.up)p.classList.add('hidden')},3000)}
    if(alive()&&f.data)load(f.data.path,true)};
  // ---- wiring ----
  $('#kfc')&&($('#kfc').onchange=e=>{f.c=e.target.value;load(lsg('kubeock.kfpath.'+kFsKey(tgt()))||'/')});
  $('#kfgo').onclick=()=>load($('#kfpath').value.trim()||'/');$('#kfpath').onkeydown=e=>{if(e.key==='Enter')load($('#kfpath').value.trim()||'/')};
  $('#kfre').onclick=()=>load(f.path||'/',true);$('#kfroot').onclick=()=>load('/');
  const up=()=>{const p=(f.data&&f.data.path)||f.path||'/';if(p!=='/')load(p.replace(/\/[^\/]+\/?$/,'')||'/')};$('#kfup').onclick=up;
  $('#kfq').oninput=e=>{f.q=e.target.value;render()};
  const find=()=>{const base=cur()||(f.data?f.data.path.replace(/\/[^\/]+$/,'')||'/':'/');
    findDlg({where:label,base,q:$('#kfq').value.trim(),run:(op,b)=>api('/api/k8s_fs',{op,...tgt(),...b}),
      openDir:p=>{closeDlg2();load(p)},openFile:p=>window.open(kFsUrl(tgt(),p,'file',true),'_blank'),follow:follow1})};
  $('#kfq').onkeydown=e=>{if(e.key==='Enter'){e.stopPropagation();find()}};$('#kffind').onclick=find;
  $('#kfmk').onclick=async()=>{const d=cur();if(!d)return;const n=await kPrompt('New folder','Name in '+esc(d),'');if(!n)return;
    if(n.includes('/')&&n.startsWith('/')){toast('Type a name, not a full path','info');return}
    try{await fs('mkdir',{path:join(d,n)},`create a folder in ${label}`);f.sel=new Set([n.split('/')[0]])}catch(e){if(e.message!=='Cancelled')toast(esc(e.message),'bad')}load(d,true)};
  $('#kfupl').onclick=()=>$('#kffile').click();$('#kfupd').onclick=()=>$('#kfdir').click();
  $('#kffile').onchange=e=>{const x=[...e.target.files];e.target.value='';upload(x)};$('#kfdir').onchange=e=>{const x=[...e.target.files];e.target.value='';upload(x)};
  $('#kfpaste').onclick=()=>paste();
  $('#kfsel').onclick=e=>{const b=e.target.closest('[data-sa]');if(!b)return;const a=b.dataset.sa;
    if(a==='copy'||a==='cut')toClip(a==='cut');else if(a==='rm')rm(selItems());else if(a==='dl')selItems().forEach((it,i)=>setTimeout(()=>dl(it),i*400));else{f.sel.clear();render()}};
  const L=$('#kflist');
  L.onclick=e=>{const r=e.target.closest('.kfrow');if(!r)return;const it=f.data.items[+r.dataset.i];
    const a=e.target.closest('[data-ka]');if(a){e.stopPropagation();return act(a.dataset.ka,it)}
    if(e.detail>=2&&!e.shiftKey&&!(e.ctrlKey||e.metaKey))return open(it);
    const vis=view().map(([x])=>x.name),idx=vis.indexOf(it.name);
    if(e.shiftKey&&f.last>=0){const [a1,b1]=[Math.min(f.last,idx),Math.max(f.last,idx)];if(!(e.ctrlKey||e.metaKey))f.sel.clear();vis.slice(a1,b1+1).forEach(n=>f.sel.add(n))}
    else if(e.ctrlKey||e.metaKey){f.sel.has(it.name)?f.sel.delete(it.name):f.sel.add(it.name);f.last=idx}
    else{f.sel=new Set([it.name]);f.last=idx}
    // only repaint the selection: rebuilding the rows here swallowed the second click of a double-click
    L.focus({preventScroll:true});L.querySelectorAll('.kfrow').forEach(x=>x.classList.toggle('on',f.sel.has(f.data.items[+x.dataset.i].name)));selBar()};
  L.onkeydown=e=>{const c=e.ctrlKey||e.metaKey,k=e.key.toLowerCase();if(!f.data)return;
    if(c&&k==='c'&&f.sel.size){e.preventDefault();toClip(false)}
    else if(c&&k==='x'&&f.sel.size){e.preventDefault();toClip(true)}
    else if(c&&k==='a'){e.preventDefault();view().forEach(([x])=>f.sel.add(x.name));render()}
    else if(e.key==='Delete'&&f.sel.size){e.preventDefault();rm(selItems())}
    else if(e.key==='F2'&&f.sel.size===1){e.preventDefault();ren(selItems()[0])}
    else if(e.key==='Enter'&&f.sel.size===1){e.preventDefault();open(selItems()[0])}
    else if(e.key==='Backspace'){e.preventDefault();up()}
    else if(e.key==='ArrowDown'||e.key==='ArrowUp'){e.preventDefault();const vis=view().map(([x])=>x.name);if(!vis.length)return;
      let i=f.last<0?-1:f.last;i=Math.max(0,Math.min(vis.length-1,i+(e.key==='ArrowDown'?1:-1)));f.sel=new Set([vis[i]]);f.last=i;render();
      const r=L.querySelectorAll('.kfrow')[i];r&&r.scrollIntoView({block:'nearest'})}
    else if(e.key==='Escape'&&f.sel.size){e.preventDefault();f.sel.clear();render()}};
  // Ctrl V: files / screenshots from the system clipboard are uploaded; otherwise the files copied here are pasted
  K.fsPaste=e=>{if(!alive())return;const fl=[...((e.clipboardData&&e.clipboardData.files)||[])];
    if(fl.length){e.preventDefault();const stamp=new Date().toISOString().slice(0,19).replace(/[:T]/g,'-');
      upload(fl.map((x,i)=>({file:x,rel:/^image\.\w+$/.test(x.name)?`pasted-${stamp}${fl.length>1?'-'+(i+1):''}.${x.name.split('.').pop()}`:x.name})));return}
    if(K.fclip){e.preventDefault();paste()}};
  // drag & drop: files from this computer upload; rows dragged onto a folder move (Ctrl = copy)
  let cnt=0,rowEl=null,drag=null;
  const isF=e=>e.dataTransfer&&[...e.dataTransfer.types].includes('Files');
  const dirRow=e=>{const r=e.target.closest&&e.target.closest('.kfrow.dir');return r&&f.data&&f.data.kind==='dir'?r:null};
  const setRow=r=>{if(rowEl&&rowEl!==r)rowEl.classList.remove('dropin');rowEl=r;if(r)r.classList.add('dropin')};
  const end=()=>{cnt=0;body.classList.remove('kfdz');setRow(null)};
  L.ondragstart=e=>{const r=e.target.closest('.kfrow');if(!r||!cur())return;const it=f.data.items[+r.dataset.i];if(!f.sel.has(it.name)){f.sel=new Set([it.name]);render()}
    drag={key:kFsKey(tgt()),paths:selItems().map(fullOf)};e.dataTransfer.effectAllowed='copyMove';try{e.dataTransfer.setData('text/plain',drag.paths.join('\n'))}catch(_){}};
  L.ondragend=()=>{drag=null;setRow(null)};
  body.ondragenter=e=>{if(!isF(e)||!alive())return;e.preventDefault();cnt++;body.classList.add('kfdz')};
  body.ondragleave=e=>{if(!isF(e))return;if(--cnt<=0)end()};
  body.ondragover=e=>{if(!alive())return;const r=dirRow(e);
    if(drag){if(!r||drag.paths.includes(join(f.data.path,f.data.items[+r.dataset.i].name))){setRow(null);return}e.preventDefault();e.dataTransfer.dropEffect=e.ctrlKey||e.altKey?'copy':'move';setRow(r);return}
    if(!isF(e))return;e.preventDefault();e.dataTransfer.dropEffect='copy';setRow(r);
    const t=$('#kfdrop');if(t)t.textContent='Drop to upload into '+(r?join(f.data.path,f.data.items[+r.dataset.i].name):cur()||'')};
  body.ondrop=async e=>{if(!alive())return;const r=rowEl&&f.data.items[+rowEl.dataset.i],dst=r?join(f.data.path,r.name):null;
    if(drag){e.preventDefault();const d=drag,copy=e.ctrlKey||e.altKey;drag=null;setRow(null);if(dst)paste(dst,{...d,move:!copy},!copy);return}
    if(!isF(e))return;e.preventDefault();end();const items=await dropEntries(e.dataTransfer);upload(items,dst)};
  load(f.path||lsg('kubeock.kfpath.'+kFsKey(tgt()))||'/',true)}

// ---- create from YAML ----
const KTPL={Deployment:`apiVersion: apps/v1
kind: Deployment
metadata:
  name: my-app
spec:
  replicas: 1
  selector:
    matchLabels:
      app: my-app
  template:
    metadata:
      labels:
        app: my-app
    spec:
      containers:
        - name: app
          image: nginx:1.27
          ports:
            - containerPort: 80
`,Service:`apiVersion: v1
kind: Service
metadata:
  name: my-app
spec:
  selector:
    app: my-app
  ports:
    - port: 80
      targetPort: 80
`,ConfigMap:`apiVersion: v1
kind: ConfigMap
metadata:
  name: my-config
data:
  KEY: value
`,Secret:`apiVersion: v1
kind: Secret
metadata:
  name: my-secret
type: Opaque
stringData:
  PASSWORD: change-me
`,Job:`apiVersion: batch/v1
kind: Job
metadata:
  name: my-job
spec:
  template:
    spec:
      restartPolicy: Never
      containers:
        - name: job
          image: busybox:1.36
          command: ["sh", "-c", "echo hello"]
`,CronJob:`apiVersion: batch/v1
kind: CronJob
metadata:
  name: my-cron
spec:
  schedule: "*/15 * * * *"
  jobTemplate:
    spec:
      template:
        spec:
          restartPolicy: OnFailure
          containers:
            - name: job
              image: busybox:1.36
              command: ["sh", "-c", "date"]
`,Ingress:`apiVersion: networking.k8s.io/v1
kind: Ingress
metadata:
  name: my-app
spec:
  rules:
    - host: app.example.com
      http:
        paths:
          - path: /
            pathType: Prefix
            backend:
              service:
                name: my-app
                port:
                  number: 80
`,Namespace:`apiVersion: v1
kind: Namespace
metadata:
  name: my-namespace
`};
function k8Create(){
  modal(`<h3><span class="bigic" style="width:36px;height:36px;border-radius:11px">${ic('plus',18)}</span> Create resource · ${esc(kShort(kCl().name))}</h3>
   <p>Paste YAML (several documents with <code>---</code> are fine) and apply. ${kNs1()?`Objects without a namespace go to <b>${esc(kNs1())}</b>.`:'Objects without a namespace go to the default namespace.'}</p>
   <div class="ktpl"><span class="dim small" style="align-self:center">Templates:</span>${Object.keys(KTPL).map(k=>`<button class="btn sm ghost" data-tpl="${k}">${k}</button>`).join('')}</div>
   <div class="kcm" id="kcm"></div><div id="kcerr" class="err" style="margin-top:8px;white-space:pre-wrap"></div>
   <div class="row end" style="margin-top:8px"><button class="btn ghost" id="mno">Cancel</button><button class="btn primary" id="myes">${ic('check',15)} Apply</button></div>`,'xl');
  let ed;if(window.CodeMirror)ed=CodeMirror($('#kcm'),{value:'',mode:'yaml',theme:'material-darker',lineNumbers:true,indentUnit:2,tabSize:2,extraKeys:{Tab:cm=>cm.replaceSelection('  ')}});
  else{ed=document.createElement('textarea');$('#kcm').appendChild(ed)}
  const get=()=>ed.getValue?ed.getValue():ed.value,set=v=>ed.setValue?ed.setValue(v):(ed.value=v);
  $$('#mbox [data-tpl]').forEach(b=>b.onclick=()=>set(KTPL[b.dataset.tpl]));setTimeout(()=>ed.focus&&ed.focus(),50);
  $('#mno').onclick=async()=>{if(get().trim()&&!await choose2('Discard this YAML?','',[['y','Discard','danger']]))return;closeModal()};
  $('#myes').onclick=()=>busy($('#myes'),async()=>{if(!get().trim()){$('#kcerr').textContent='Nothing to apply';return}
    if(!await kDiffConfirm(get(),kNs1(),'Apply'))return;
    try{const j=await api('/api/k8s_apply',{cid:K.cid,yaml:get(),mode:'apply',ns:kNs1()});closeModal();toast(esc(j.output||'applied').replace(/\n/g,'<br>'),'ok',6000);k8Load()}
    catch(e){if($('#kcerr'))$('#kcerr').textContent=e.message}})}

document.addEventListener('keydown',e=>{if(S.view!=='k8s')return;
  const free=$('#modal').classList.contains('hidden')&&$('#modal2').classList.contains('hidden')&&$('#pal').classList.contains('hidden');
  if(e.key==='Escape'&&free&&K.sel&&!document.activeElement.closest?.('.CodeMirror')){e.stopImmediatePropagation();k8CloseD()}
  const typing=/INPUT|TEXTAREA|SELECT/.test(document.activeElement.tagName)||document.activeElement.closest?.('.CodeMirror');
  if(e.key==='/'&&!typing&&free&&$('#k8q')){e.preventDefault();$('#k8q').focus()}},true);
window.addEventListener('beforeunload',e=>{if(kDirty()){e.preventDefault();e.returnValue=''}});
// clicking the list side (not a row, button or field) closes the detail drawer, like clicking outside it
document.addEventListener('mousedown',e=>{if(!K.sel||$('#k8d').classList.contains('hidden'))return;const t=e.target;
  if(!t.closest||!t.closest('#k8v')||t.closest('#k8d,tbody tr,th,button,a,input,select,textarea,label,.k8nsp,.CodeMirror'))return;
  if(document.querySelector('#modal:not(.hidden),#modal2:not(.hidden)'))return;k8CloseD()});
