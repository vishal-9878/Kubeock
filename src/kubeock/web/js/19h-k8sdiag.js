// ---------- pod troubleshooter: unhealthy pods, why, and what to do ----------
const PD={cid:'',ns:'',res:null,cl:[]};
async function openPodDoctor(cid,ns){if(cid)PD.cid=cid;if(ns!=null)PD.ns=ns;
  modal(`<div class="form pdm"><h3><span class="bigic" style="width:36px;height:36px;border-radius:11px">${ic('k8s',18)}</span> Pod troubleshooter <span class="dim small" style="font-weight:400">why pods are not healthy, and what to do</span></h3>
    <div class="row" style="gap:8px;align-items:center;flex-wrap:wrap"><select id="pdc" style="width:auto;max-width:260px"></select><input id="pdns" placeholder="namespace (all)" value="${esc(PD.ns)}" style="width:160px">
      <button class="btn primary" id="pdgo">${ic('search',14)} Check</button><span class="grow"></span><span id="pdsum" class="small dim"></span></div>
    <div id="pdb" style="margin-top:12px"></div>
    <div class="row end" style="margin-top:12px"><button class="btn ghost" id="mno">Close</button></div></div>`,'xwide');
  $('#mno').onclick=closeModal;$('#pdgo').onclick=pdScan;$('#pdns').onkeydown=e=>{if(e.key==='Enter')pdScan()};
  try{PD.cl=((await api('/api/k8s_clusters')).clusters||[]).filter(c=>!c.hidden)}catch(_){PD.cl=[]}
  if(!$('#pdc'))return;
  if(!PD.cid||!PD.cl.some(c=>c.id===PD.cid))PD.cid=(PD.cl[0]||{}).id||'';
  $('#pdc').innerHTML=PD.cl.length?PD.cl.map(c=>`<option value="${esc(c.id)}" ${c.id===PD.cid?'selected':''}>${esc(kShort(c.name))}</option>`).join(''):'<option value="">no clusters</option>';
  $('#pdc').onchange=pdScan;
  if(PD.cid)pdScan();else $('#pdb').innerHTML='<div class="dim" style="padding:20px">No Kubernetes clusters found.</div>'}
async function pdScan(){PD.cid=$('#pdc').value;PD.ns=$('#pdns').value.trim();if(!PD.cid)return;
  $('#pdb').innerHTML=`<div class="dim" style="padding:30px;text-align:center"><span class="spin"></span> Checking pods${PD.ns?' in '+esc(PD.ns):''}…</div>`;$('#pdsum').textContent='';
  try{PD.res=await api('/api/k8s_diag',{cid:PD.cid,ns:PD.ns})}catch(e){$('#pdb').innerHTML=`<div class="err">${esc(e.message)}</div>`;return}
  pdList()}
function pdList(){const r=PD.res,b=$('#pdb');if(!b||!r)return;
  $('#pdsum').innerHTML=`${r.total} pods checked · ${r.pods.length?`<b style="color:var(--bad)">${r.pods.length} need attention</b>`:'<b style="color:var(--ok)">all healthy</b>'}`;
  if(!r.pods.length){b.innerHTML=`<div class="empty ecard"><div class="bigic">${ic('check',22)}</div><b>All ${r.total} pods look healthy</b><div class="emsg">No crash loops, out-of-memory kills, image or scheduling problems${PD.ns?' in '+esc(PD.ns):''}.</div></div>`;return}
  b.innerHTML=`<div class="pdlist">${r.pods.map((p,i)=>{const pr=p.problems[0];return `<div class="pdc ${pr.sev}" data-pdi="${i}">
      <div class="pdch"><span class="ddot ${pr.sev}"></span><b>${esc(pr.title)}</b><span class="grow"></span><span class="dim small mono">${esc(p.ns)}/${esc(p.name)}</span>${p.restarts?`<span class="gst warn">↻ ${p.restarts}</span>`:''}</div>
      <div class="small">${esc(pr.why)}</div>${p.problems.length>1?`<div class="dim small">+ ${p.problems.slice(1).map(x=>esc(x.title)).join(', ')}</div>`:''}
      <div class="pdfix small">${ic('info',12)} ${esc(pr.fixes[0])}</div></div>`}).join('')}</div>`;
  b.onclick=e=>{const c=e.target.closest('[data-pdi]');if(c)pdOne(r.pods[+c.dataset.pdi])}}
async function pdOne(p){const b=$('#pdb');b.innerHTML=`<div class="dim" style="padding:30px;text-align:center"><span class="spin"></span> Reading events and logs of ${esc(p.name)}…</div>`;
  let d;try{d=await api('/api/k8s_diag',{cid:PD.cid,ns:p.ns,name:p.name})}catch(e){b.innerHTML=`<div class="err">${esc(e.message)}</div>`;return}
  if(!$('#pdb'))return;const o=d.pod.owner;
  b.innerHTML=`<div class="row" style="gap:8px;align-items:center;margin-bottom:10px"><button class="btn sm ghost" id="pdback">${ic('back',13)} All problems</button>
      <b class="mono">${esc(p.ns)}/${esc(p.name)}</b><span class="dim small">${esc(d.pod.phase||'')}${d.pod.node?' · node '+esc(d.pod.node):''}${o?` · ${esc(o.kind.slice(0,-1))} ${esc(o.name)}`:''}</span><span class="grow"></span>
      ${o&&['deployments','statefulsets','daemonsets'].includes(o.kind)?`<button class="btn sm" id="pdrs">${ic('restart',12)} Restart ${esc(o.kind.slice(0,-1))}</button>`:''}
      <button class="btn sm" id="pddel" title="The pod is created again by its ${o?esc(o.kind.slice(0,-1)):'owner'}">${ic('trash',12)} Delete pod</button>
      <button class="btn sm ghost" id="pdlogs">${ic('logs',12)} Search logs</button></div>
    ${d.problems.length?d.problems.map(x=>`<div class="pdprob ${x.sev}"><div class="pdch"><span class="ddot ${x.sev}"></span><b>${esc(x.title)}</b>${x.ctr?`<span class="dim small">container ${esc(x.ctr)}</span>`:''}</div>
        <div>${esc(x.why)}</div><div class="pdfixh">What to do</div><ul>${x.fixes.map(f=>`<li>${esc(f)}</li>`).join('')}</ul>${x.evidence?`<div class="pdev mono small">${esc(x.evidence)}</div>`:''}</div>`).join('')
      :`<div class="note small">${ic('check',13)} This pod looks healthy now.</div>`}
    <div class="pdgrid"><section><h4>${ic('logs',13)} Logs</h4><pre class="wfout pdlog">${d.logs?pdLogHi(d.logs):'<span class="dim">no logs</span>'}</pre></section>
      <section><h4>${ic('activity',13)} Events</h4>${d.events.length?`<div class="pdevs">${d.events.map(e=>`<div class="pde ${e.type==='Warning'?'warn':''}"><b>${esc(e.reason||'')}</b>${e.count>1?` <span class="dim">×${e.count}</span>`:''} <span class="dim small">${e.t?ago(e.t*1000):''}</span><div class="small">${esc(e.message)}</div></div>`).join('')}</div>`:'<div class="dim small">No recent events.</div>'}</section></div>`;
  $('#pdback').onclick=pdList;
  $('#pdlogs').onclick=()=>openLogs({src:new Set(['k8s']),cid:PD.cid,ns:p.ns,name:p.name,q:'',level:'all',since:60,res:null});
  const act=async(msg,danger,body,done)=>{closeModal();if(await confirmBox(msg,'Yes',danger)){try{await api('/api/k8s_action',body);toast(done,'ok')}catch(e){toast(esc(e.message),'bad')}}openPodDoctor();setTimeout(pdScan,1500)};
  if($('#pdrs'))$('#pdrs').onclick=()=>act(`Rollout restart <b>${esc(o.kind.slice(0,-1))} ${esc(p.ns)}/${esc(o.name)}</b>? Its pods are replaced one by one.`,false,{cid:PD.cid,kind:o.kind,op:'restart',items:[{ns:p.ns,name:o.name}]},`Restarting ${esc(o.name)}`);
  $('#pddel').onclick=()=>act(`Delete pod <b>${esc(p.ns)}/${esc(p.name)}</b>?${o?` Its ${esc(o.kind.slice(0,-1))} creates a new one.`:' <b>It has no owner, so it will not come back.</b>'}`,!o,{cid:PD.cid,kind:'pods',op:'delete',items:[{ns:p.ns,name:p.name}]},`Pod ${esc(p.name)} deleted`)}
function pdLogHi(t){return esc(t).split('\n').map(l=>/error|exception|traceback|fatal|panic|not set|denied|refused/i.test(l)?`<span class="pdle">${l}</span>`:l).join('\n')}
