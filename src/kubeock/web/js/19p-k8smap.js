// ---------- cluster traffic map: Internet -> Ingress -> Service -> pods -> ..., live from Cilium Hubble ----------
const TM={cid:'',ns:'',live:true,min:5,res:null,sel:null,q:'',cl:[],nss:[],z:1,x:20,y:20};
const TMI={internet:'globe',ingress:'link',service:'plug',workload:'box',container:'box',external:'globe',reserved:'server'};
const tmDk=()=>String(TM.cid).startsWith('dk:');
async function openTrafficMap(cid,ns){if(cid&&cid!==TM.cid){TM.cid=cid;TM.res=null}if(ns!=null)TM.ns=ns;
  modal(`<div class="form tmm"><h3><span class="bigic" style="width:36px;height:36px;border-radius:11px">${ic('activity',18)}</span> Traffic map <span class="dim small" style="font-weight:400">how requests flow: Internet → Ingress → Service → pods → …</span></h3>
    <div class="row" style="gap:8px;align-items:center;flex-wrap:wrap"><select id="tmc" style="width:auto;max-width:220px"></select><select id="tmns" style="width:auto;max-width:200px"><option value="">all namespaces</option></select>
      <label class="toggle" style="margin:0" title="Real traffic from Cilium Hubble (or Prometheus)"><input type="checkbox" id="tmlive" ${TM.live?'checked':''}><span></span><div class="small">live traffic</div></label>
      <select id="tmmin" style="width:auto">${[1,5,15,60].map(m=>`<option value="${m}" ${TM.min===m?'selected':''}>last ${m} min</option>`).join('')}</select>
      <div class="lxq" style="max-width:240px;min-width:160px"><span class="lxqi">${ic('search',13)}</span><input id="tmq" placeholder="Find…" value="${esc(TM.q)}" autocomplete="off"></div>
      <span class="grow"></span><button class="btn sm ghost" id="tmfit" title="Fit to screen">${ic('max',13)}</button><button class="btn sm" id="tmgo">${ic('restart',13)} Refresh</button></div>
    <div class="tmwrap"><div id="tmc2" class="tmcanvas"><div class="dim" style="padding:30px;text-align:center"><span class="spin"></span> reading the cluster…</div></div><aside id="tmside" class="tmside hidden"></aside></div>
    <div class="row" style="gap:10px;margin-top:8px;align-items:center;flex-wrap:wrap"><span class="small dim grow" id="tmsum"></span>
      <span class="tmleg small dim"><i class="l-route"></i>route <i class="l-sel"></i>service → pods <i class="l-inf"></i>found in config <i class="l-live"></i>live traffic <i class="l-bad"></i>errors / drops</span>
      <button class="btn ghost" id="mno">Close</button></div></div>`,'xwide');
  $('#mno').onclick=closeModal;$('#tmgo').onclick=()=>tmLoad();$('#tmfit').onclick=()=>{tmFit();tmXf()};
  $('#tmlive').onchange=e=>{TM.live=e.target.checked;tmLoad()};$('#tmmin').onchange=e=>{TM.min=+e.target.value;tmLoad()};
  $('#tmq').oninput=e=>{TM.q=e.target.value.trim().toLowerCase();tmPaint()};
  try{const [k,i]=await Promise.all([api('/api/k8s_clusters').catch(()=>({clusters:[]})),api('/api/index',{}).catch(()=>null)]);
    TM.cl=(k.clusters||[]).filter(c=>!c.hidden);TM.dks=i?[...new Set(i.pages.docker||[])].sort(byName):[]}catch(_){TM.cl=[];TM.dks=[]}
  if(!$('#tmc'))return;const ids=[...TM.cl.map(c=>c.id),...TM.dks.map(s=>'dk:'+s),...(TM.dks.length>1?['dk:*']:[])];
  if(!TM.cid||!ids.includes(TM.cid))TM.cid=ids[0]||'';
  $('#tmc').innerHTML=(TM.cl.length?`<optgroup label="Kubernetes">${TM.cl.map(c=>`<option value="${esc(c.id)}" ${c.id===TM.cid?'selected':''}>${esc(kShort(c.name))}</option>`).join('')}</optgroup>`:'')
    +(TM.dks.length?`<optgroup label="Docker">${TM.dks.length>1?`<option value="dk:*" ${TM.cid==='dk:*'?'selected':''}>All Docker servers</option>`:''}${TM.dks.map(s=>`<option value="dk:${esc(s)}" ${'dk:'+s===TM.cid?'selected':''}>${esc(s)}</option>`).join('')}</optgroup>`:'')||'<option value="">nothing to map</option>';
  $('#tmc').onchange=e=>{TM.cid=e.target.value;TM.ns='';TM.res=null;tmNs();tmLoad()};$('#tmns').onchange=e=>{TM.ns=e.target.value;tmLoad()};
  if(!TM.cid){$('#tmc2').innerHTML='<div class="dim" style="padding:20px">No Kubernetes clusters or Docker servers.</div>';return}
  tmNs();if(TM.res)tmDraw();else tmLoad()}
async function tmNs(){const dk=tmDk();$('#tmns').classList.toggle('hidden',dk);$('#tmmin').classList.toggle('hidden',dk);
  $('#tmlive').closest('label').title=dk?'Connections open right now (read from each container over SSH)':'Real traffic from Cilium Hubble (or Prometheus)';if(dk)return;
  try{TM.nss=(await api('/api/k8s_ns',{cid:TM.cid})).namespaces}catch(_){TM.nss=[]}const s=$('#tmns');if(!s)return;
  s.innerHTML='<option value="">all namespaces</option>'+TM.nss.map(n=>`<option ${n===TM.ns?'selected':''}>${esc(n)}</option>`).join('')}
async function tmLoad(){const c=$('#tmc2');if(!c)return;c.innerHTML=`<div class="dim" style="padding:30px;text-align:center"><span class="spin"></span> reading Ingresses, Services and pods${TM.live?' and the last '+TM.min+' min of traffic from Hubble':''}…</div>`;
  $('#tmside').classList.add('hidden');TM.sel=null;
  if(tmDk())c.querySelector('.dim').innerHTML=`<span class="spin"></span> reading containers, ports, networks${TM.live?' and open connections':''}…`;
  try{TM.res=tmDk()?await api('/api/docker_map',{servers:TM.cid==='dk:*'?TM.dks:[TM.cid.slice(3)],live:TM.live})
      :await api('/api/k8s_map',{cid:TM.cid,ns:TM.ns,live:TM.live,minutes:TM.min})}catch(e){c.innerHTML=`<div class="err" style="margin:12px">${esc(e.message)}</div>`;return}
  TM.z=1;TM.x=20;TM.y=20;TM.fit=true;tmDraw()}
// layout: columns by longest path from the entry points; rows ordered to keep lines short
function tmLayout(N,E){const out={},inc={};N.forEach(n=>{out[n.id]=[];inc[n.id]=0});E.forEach(e=>{if(out[e.from]&&out[e.to]){out[e.from].push(e.to);inc[e.to]++}});
  const rank={},ord=N.slice().sort((a,b)=>(a.type==='internet'?-1:0)-(b.type==='internet'?-1:0));
  const visit=(id,r,stack)=>{if(stack.has(id))return;if((rank[id]??-1)>=r)return;rank[id]=r;stack.add(id);for(const t of out[id])visit(t,r+1,stack);stack.delete(id)};
  ord.filter(n=>!inc[n.id]||n.type==='internet').forEach(n=>visit(n.id,n.type==='internet'?0:1,new Set()));N.forEach(n=>{if(rank[n.id]==null)visit(n.id,1,new Set())});
  const mx=Math.max(0,...N.filter(n=>n.type!=='external'&&n.type!=='reserved').map(n=>rank[n.id]));N.forEach(n=>{if(n.type==='external'||n.type==='reserved')rank[n.id]=mx+1});
  const cols={};N.forEach(n=>(cols[rank[n.id]]=cols[rank[n.id]]||[]).push(n));
  const keys=Object.keys(cols).map(Number).sort((a,b)=>a-b),pos={},W=176,H=46,GX=64,GY=22;
  keys.forEach((k,ci)=>{let col=cols[k];
    if(ci){const y={};col.forEach(n=>{const ps=E.filter(e=>e.to===n.id&&pos[e.from]).map(e=>pos[e.from].y);y[n.id]=ps.length?ps.reduce((a,b)=>a+b,0)/ps.length:1e9});col.sort((a,b)=>y[a.id]-y[b.id]||byName(a.ns+a.name,b.ns+b.name))}
    else col.sort((a,b)=>byName(a.ns+a.name,b.ns+b.name));
    col.forEach((n,i)=>{pos[n.id]={x:ci*(W+GX),y:i*(H+GY),w:W,h:H,col:ci}})});
  return pos}
function tmEdges(){const r=TM.res,live={};((r.live||{}).edges||[]).forEach(e=>live[e.from+'>'+e.to]=e);
  const E=r.edges.map(e=>({...e,lv:live[e.from+'>'+e.to]}));const have=new Set(E.map(e=>e.from+'>'+e.to));
  ((r.live||{}).edges||[]).forEach(e=>{if(!have.has(e.from+'>'+e.to))E.push({from:e.from,to:e.to,kind:'live',labels:[],lv:e})});return E}
const tmVol=l=>l?(l.conns||0)+(l.udp||0)+(l.flows||0)+Object.values(l.http||{}).reduce((a,b)=>a+b,0)+Object.values(l.methods||{}).reduce((a,b)=>a+b,0):0;
const tmBad=l=>!!l&&(l.dropped>0||((l.http||{})['5xx']||0)>0);
function tmDraw(){const c=$('#tmc2'),r=TM.res;if(!c||!r)return;const N=r.nodes,E=tmEdges();
  if(!N.length){c.innerHTML=`<div class="empty ecard" style="margin:20px"><div class="bigic">${ic('activity',22)}</div><b>Nothing here</b><div class="emsg">No Services, Ingresses or pods${TM.ns?' in '+esc(TM.ns):''}.</div></div>`;tmSum();return}
  const P=tmLayout(N,E);TM.P=P;TM.E=E;
  const mxv=Math.max(1,...E.map(e=>tmVol(e.lv)));
  const path=(a,b)=>{const x1=a.x+a.w,y1=a.y+a.h/2,x2=b.x,y2=b.y+b.h/2;
    if(b.col>a.col){const dx=Math.max(40,(x2-x1)/2);return `M${x1},${y1} C${x1+dx},${y1} ${x2-dx},${y2} ${x2},${y2}`}
    const lo=Math.max(a.y+a.h,b.y+b.h)+30;return `M${a.x+a.w/2},${a.y+a.h} C${a.x+a.w/2},${lo} ${b.x+b.w/2},${lo} ${b.x+b.w/2},${b.y+b.h}`};
  const eh=E.map((e,i)=>{const a=P[e.from],b=P[e.to];if(!a||!b)return '';const l=e.lv,v=tmVol(l),w=l?1.5+Math.log2(1+v)/Math.log2(1+mxv)*5:1.4;
    const cls=['tme','k-'+e.kind,l?'live':'',tmBad(l)?'bad':''].join(' ');
    const tip=`${tmName(e.from)} → ${tmName(e.to)}${e.labels.length?'\n'+e.labels.join('\n'):''}${l?'\n'+tmStat(l):e.kind==='inferred'?'\n(found in the pod\'s settings — not seen in traffic)':''}`;
    return `<path class="${cls}" data-te="${i}" d="${path(a,b)}" style="stroke-width:${w.toFixed(1)}px" marker-end="url(#tmarr${tmBad(l)?'b':l?'l':''})"><title>${esc(tip)}</title></path>`}).join('');
  const nh=N.map(n=>{const p=P[n.id];if(!p)return '';const pods=n.pods||[],rd=pods.filter(x=>x.ready).length;
    const sub=n.type==='container'?`${n.status}${n.ports&&n.ports.length?' · '+n.ports.slice(0,2).join(' '):''}`:n.type==='workload'?`${n.kind||''}${pods.length?` · ${rd}/${pods.length} ready`:''}${n.seen_only?' · seen in traffic':''}`:n.type==='service'?`${n.svctype}${n.ports&&n.ports.length?' · '+n.ports.slice(0,2).join(' '):''}`:n.type==='ingress'?(n.hosts||[]).slice(0,2).join(' '):n.type==='internet'?'outside the cluster':n.type==='external'?'outside host':'';
    const st=n.type==='workload'||n.type==='container'?(n.health||'dim'):n.empty||n.missing?'warn':'ok';
    return `<g class="tmn t-${n.type} h-${st}" data-tn="${esc(n.id)}" transform="translate(${p.x},${p.y})"><rect width="${p.w}" height="${p.h}" rx="10"/>
      <foreignObject x="0" y="0" width="${p.w}" height="${p.h}"><div xmlns="http://www.w3.org/1999/xhtml" class="tmnb"><span class="tmni">${ic(TMI[n.type]||'box',13)}</span><div class="tmnt"><b>${esc(n.name)}</b><span>${n.ns&&!TM.ns?esc(n.ns)+' · ':''}${esc(sub)}</span></div>
        ${n.policies?`<span class="tmbadge" title="NetworkPolicy: ${esc(n.policies.map(x=>x.name).join(', '))}">${ic('lock',11)}</span>`:''}${n.empty?`<span class="tmbadge warn" title="selects no pods">!</span>`:''}${n.missing?`<span class="tmbadge warn" title="Service does not exist">?</span>`:''}</div></foreignObject></g>`}).join('');
  c.innerHTML=`<svg id="tmsvg" class="tmsvg"><defs>${[['', 'var(--line2)'],['l','var(--ok)'],['b','var(--bad)']].map(([k,col])=>`<marker id="tmarr${k}" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="9" markerHeight="9" markerUnits="userSpaceOnUse" orient="auto-start-reverse"><path d="M0,0 L10,5 L0,10 z" fill="${col}"/></marker>`).join('')}</defs>
    <g id="tmg">${eh}${nh}</g></svg>`;
  tmPan();if(TM.fit){TM.fit=false;tmFit()}tmXf();tmPaint();tmSum();
  c.onclick=e=>{const n=e.target.closest('[data-tn]'),ed=e.target.closest('[data-te]');if(TM.dragged)return;
    if(n){TM.sel=n.dataset.tn;tmSide();tmPaint();const p=TM.P[TM.sel],W=c.clientWidth-310;   // keep the chosen node in view, left of the panel
      if(p){const sx=TM.x+(p.x+p.w)*TM.z;if(sx>W-20||TM.x+p.x*TM.z<10){TM.x=W/2-(p.x+p.w/2)*TM.z;tmXf()}}}else if(ed){tmSideEdge(TM.E[+ed.dataset.te])}else{TM.sel=null;$('#tmside').classList.add('hidden');tmPaint()}}}
function tmName(id){const n=(TM.res.nodes||[]).find(x=>x.id===id);return n?(n.ns&&!TM.ns?n.ns+'/':'')+n.name:id}
function tmStat(l){const h=l.http||{},m=l.methods||{},parts=[];if(l.conns)parts.push(`${l.conns} ${TM.res.minutes?'new':'open'} connection${l.conns>1?'s':''}`);if(l.flows)parts.push(`${l.flows} flows`);if(l.udp)parts.push(`${l.udp} udp`);
  const req=Object.values(m).reduce((a,b)=>a+b,0);if(req)parts.push(`${req} HTTP requests (${Object.entries(m).map(([k,v])=>k+' '+v).join(', ')})`);
  const hs=Object.entries(h);if(hs.length)parts.push('responses '+hs.map(([k,v])=>k+' '+v).join(' · '));
  if(l.dropped)parts.push(`${l.dropped} DROPPED (${Object.keys(l.reasons||{}).join(', ')||'?'})`);if(l.ports&&l.ports.length)parts.push('ports '+l.ports.join(','));
  return parts.join(' · ')+(TM.res.minutes?` · last ${TM.res.minutes} min`:' · open now')}
function tmSum(){const r=TM.res,L=r.live;
  if(tmDk()){const nc=r.nodes.filter(x=>x.type==='container'),up=nc.filter(x=>x.status==='running').length,bad=(L&&L.edges||[]).length;
    $('#tmsum').innerHTML=`${r.counts.servers} server${r.counts.servers>1?'s':''} · ${nc.length} containers (${up} running) · ${L?`<b style="color:var(--ok)">live: ${bad} open connection link${bad===1?'':'s'}</b>`:'live off'}${r.notes&&r.notes.length?` · <a class="tmnotes" title="${esc(r.notes.join('\n'))}">notes</a>`:''}`;
    const a=$('.tmnotes');if(a)a.onclick=()=>toast(r.notes.map(esc).join('<br>'),'info',12000);return}const n=r.nodes.filter(x=>x.type==='workload').length,s=r.nodes.filter(x=>x.type==='service').length,i=r.nodes.filter(x=>x.type==='ingress').length;
  const bad=(L&&L.edges||[]).filter(tmBad).length;
  $('#tmsum').innerHTML=`${i} ingress · ${s} services · ${n} workloads · ${L?`<b style="color:var(--ok)">live from ${L.source==='hubble'?'Cilium Hubble':'Prometheus'}</b> (${L.edges.length} links${bad?`, <b style="color:var(--bad)">${bad} with errors / drops</b>`:''})`:TM.live?'<span class="kc-warn">no live traffic data</span>':'live traffic off'}
    ${r.notes&&r.notes.length?` · <a class="tmnotes" title="${esc(r.notes.join('\n'))}">why?</a>`:''}`;
  const a=$('.tmnotes');if(a)a.onclick=()=>toast(r.notes.map(esc).join('<br>'),'info',12000)}
function tmPaint(){const g=$('#tmg');if(!g)return;const q=TM.q,sel=TM.sel,E=TM.E||[];let hot=null;
  if(sel){hot=new Set([sel]);let grew=true,fw=new Set([sel]),bw=new Set([sel]);           // everything upstream and downstream of the selection
    while(grew){grew=false;E.forEach(e=>{if(fw.has(e.from)&&!fw.has(e.to)){fw.add(e.to);grew=true}if(bw.has(e.to)&&!bw.has(e.from)){bw.add(e.from);grew=true}})}
    hot=new Set([...fw,...bw])}
  g.querySelectorAll('[data-tn]').forEach(el=>{const id=el.dataset.tn,n=TM.res.nodes.find(x=>x.id===id);const mq=!q||(n.name+' '+(n.ns||'')+' '+(n.hosts||[]).join(' ')).toLowerCase().includes(q);
    el.classList.toggle('dim',(hot&&!hot.has(id))||!mq);el.classList.toggle('sel',id===sel);el.classList.toggle('hit',!!q&&mq)});
  g.querySelectorAll('[data-te]').forEach(el=>{const e=E[+el.dataset.te];el.classList.toggle('dim',!!hot&&!(hot.has(e.from)&&hot.has(e.to)))})}
function tmSide(){const s=$('#tmside'),n=TM.res.nodes.find(x=>x.id===TM.sel);if(!n)return;s.classList.remove('hidden');const E=TM.E;
  const io=(list,dir)=>list.length?list.map(e=>`<div class="tmio ${tmBad(e.lv)?'bad':''}"><span>${dir==='in'?'← ':'→ '}<b>${esc(tmName(dir==='in'?e.from:e.to))}</b></span><span class="dim small">${e.lv?esc(tmStat(e.lv)):esc(e.kind==='inferred'?'from settings, no traffic seen':e.labels.join(' · ')||e.kind)}</span></div>`).join(''):'<div class="dim small">—</div>';
  s.innerHTML=`<div class="row" style="gap:6px;align-items:center"><span class="tmni">${ic(TMI[n.type]||'box',14)}</span><b style="flex:1;min-width:0;overflow:hidden;text-overflow:ellipsis">${esc(n.name)}</b><button class="icon-btn sm" id="tmsx">${ic('x',13)}</button></div>
    <div class="dim small">${esc(n.type)}${n.ns?' · '+esc(n.ns):''}${n.kind?' · '+esc(n.kind):''}${n.svctype?' · '+esc(n.svctype):''}</div>
    ${n.type==='service'?`<div class="small">${n.ip&&n.ip!=='None'?`IP <code>${esc(n.ip)}</code> · `:''}${(n.ports||[]).map(esc).join(', ')||'no ports'}${n.external?` · → ${esc(n.external)}`:''}</div>${n.empty?'<div class="note warn small">This Service selects no pods — requests to it fail.</div>':''}${n.missing?'<div class="note warn small">The Ingress points to this Service, but it does not exist.</div>':''}`:''}
    ${n.type==='container'?`<div class="small">${esc(n.image||'')}${n.server&&TM.cid==='dk:*'?' · '+esc(n.server):''}</div><div class="small">${esc(n.status||'')}${n.netmode&&n.netmode!=='default'&&!Object.keys(n.networks||{}).includes(n.netmode)?' · network '+esc(n.netmode):''}</div>
      ${Object.keys(n.networks||{}).length?`<div class="small dim">networks: ${Object.entries(n.networks).map(([k,v])=>esc(k)+(v?' <code>'+esc(v)+'</code>':'')).join(', ')}</div>`:''}${(n.ports||[]).length?`<div class="small">published: ${n.ports.map(esc).join(', ')}</div>`:''}`:''}
    ${n.type==='ingress'?`<div class="small">${(n.hosts||[]).map(esc).join(', ')}${n.cls?' · class '+esc(n.cls):''}${n.tls?' · TLS':''}</div>`:''}
    ${n.policies?`<div class="small">${ic('lock',11)} NetworkPolicy: ${n.policies.map(p=>esc(p.name)+' ('+esc(p.types.join('/'))+')').join(', ')}</div>`:''}
    ${(n.pods||[]).length?`<h4>Pods</h4>${n.pods.map(p=>`<div class="tmpod"><span class="ddot ${p.ready?'ok':p.why?'bad':'warn'}"></span><span class="mono small" style="flex:1;min-width:0;overflow:hidden;text-overflow:ellipsis">${esc(p.name)}</span><span class="dim small">${esc(p.why||p.phase||'')}${p.restarts?' ↻'+p.restarts:''}</span></div>`).join('')}`:''}
    <h4>Comes from</h4>${io(E.filter(e=>e.to===n.id),'in')}<h4>Goes to</h4>${io(E.filter(e=>e.from===n.id),'out')}
    ${n.type==='container'?`<div class="row" style="gap:6px;margin-top:10px;flex-wrap:wrap"><button class="btn sm" id="tmclogs">${ic('logs',12)} Logs</button><button class="btn sm" id="tmcopen">${ic('box',12)} Open container</button></div>`:''}
    ${n.type==='workload'&&!n.seen_only?`<div class="row" style="gap:6px;margin-top:10px;flex-wrap:wrap"><button class="btn sm" id="tmlogs">${ic('logs',12)} Logs</button>${n.health!=='ok'?`<button class="btn sm" id="tmdoc">${ic('alert',12)} Troubleshoot</button>`:''}</div>`:''}`;
  $('#tmsx').onclick=()=>{TM.sel=null;s.classList.add('hidden');tmPaint()};
  if($('#tmclogs'))$('#tmclogs').onclick=()=>openLogs({src:new Set(['docker']),srv:new Set([n.server]),name:n.cname,q:'',level:'all',since:60,res:null});
  if($('#tmcopen'))$('#tmcopen').onclick=()=>{closeModal();setPage('docker');wtOpen(n.server,'docker',true,{c:n.cname})};
  if($('#tmlogs'))$('#tmlogs').onclick=()=>openLogs({src:new Set(['k8s']),cid:TM.cid,ns:n.ns,name:n.name,q:'',level:'all',since:60,res:null});
  if($('#tmdoc'))$('#tmdoc').onclick=()=>openPodDoctor(TM.cid,n.ns)}
function tmSideEdge(e){const s=$('#tmside');s.classList.remove('hidden');
  s.innerHTML=`<div class="row" style="gap:6px;align-items:center"><b style="flex:1">Link</b><button class="icon-btn sm" id="tmsx">${ic('x',13)}</button></div>
    <div class="small"><b>${esc(tmName(e.from))}</b> → <b>${esc(tmName(e.to))}</b></div>
    <div class="small dim">${esc({entry:'reachable from outside',routes:'Ingress rule',selects:'Service sends to these pods',inferred:tmDk()?'found in the container\'s environment':'found in the pod\'s environment / ConfigMap',depends:'compose depends_on',external:'ExternalName',live:'seen only in traffic'}[e.kind]||e.kind)}</div>
    ${e.labels.length?`<div class="small mono">${e.labels.map(esc).join('<br>')}</div>`:''}
    ${e.lv?`<h4>Traffic</h4><div class="small ${tmBad(e.lv)?'bad':''}">${esc(tmStat(e.lv)).replace(/ · /g,'<br>')}</div>`:`<div class="note small" style="margin-top:8px">${TM.res.live?'No traffic seen on this link in the last '+TM.res.minutes+' min.':'Turn on live traffic to see requests on this link.'}</div>`}`;
  $('#tmsx').onclick=()=>s.classList.add('hidden')}
function tmXf(){const g=$('#tmg');if(g)g.setAttribute('transform',`translate(${TM.x},${TM.y}) scale(${TM.z})`)}
function tmFit(){const P=Object.values(TM.P||{});const c=$('#tmc2');if(!P.length||!c)return;const w=Math.max(...P.map(p=>p.x+p.w))+40,h=Math.max(...P.map(p=>p.y+p.h))+60;
  const side=$('#tmside')&&!$('#tmside').classList.contains('hidden')?310:0,W=(c.clientWidth||900)-side,H=c.clientHeight||500;
  TM.z=Math.max(0.62,Math.min(1.1,Math.min(W/w,H/h)));TM.x=Math.max(14,(W-w*TM.z)/2);TM.y=Math.max(16,(H-h*TM.z)/2)}   // never so small it can't be read: drag / scroll to move
function tmPan(){const svg=$('#tmsvg');if(!svg)return;let d=null;
  svg.onwheel=e=>{e.preventDefault();const r=svg.getBoundingClientRect(),mx=e.clientX-r.left,my=e.clientY-r.top,z0=TM.z;TM.z=Math.max(0.2,Math.min(2.5,TM.z*(e.deltaY<0?1.12:0.89)));
    TM.x=mx-(mx-TM.x)*TM.z/z0;TM.y=my-(my-TM.y)*TM.z/z0;tmXf()};
  svg.onmousedown=e=>{if(e.button)return;d={x:e.clientX,y:e.clientY,ox:TM.x,oy:TM.y};TM.dragged=false};
  svg.onmousemove=e=>{if(!d)return;const dx=e.clientX-d.x,dy=e.clientY-d.y;if(Math.abs(dx)+Math.abs(dy)>4)TM.dragged=true;TM.x=d.ox+dx;TM.y=d.oy+dy;tmXf()};
  svg.onmouseup=svg.onmouseleave=()=>{d=null;setTimeout(()=>TM.dragged=false,0)}}
