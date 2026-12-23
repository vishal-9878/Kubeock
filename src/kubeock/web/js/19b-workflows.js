// ---------- workflows: saved steps run one after another with one click ----------
const WFX={list:[],runs:[],srv:[],ctr:[],cl:[]};
const WFT={cmd:['Run a command','play'],docker:['Container action','box'],k8s:['Kubernetes workload','k8s'],wait:['Wait','clock']};
async function wfRefs(){try{const [i,k]=await Promise.all([api('/api/index',{}),api('/api/k8s_clusters').catch(()=>({clusters:[]}))]);
  WFX.srv=(i.servers||[]).map(s=>s.name);WFX.ctr=i.containers||[];WFX.cl=(k.clusters||[]).filter(c=>!c.hidden)}catch(_){}}
async function openWorkflows(){
  modal(`<div class="form wfm"><h3><span class="bigic" style="width:36px;height:36px;border-radius:11px">${ic('layers',18)}</span> Workflows <span class="dim small" style="font-weight:400">several steps, one click — deploy, restart, maintenance</span></h3>
   <div id="wfl"><div class="uisk"><i></i><i></i><i></i><i></i><span class="dim small"><span class="spin"></span> loading…</span></div></div>
   <div class="row end" style="gap:8px;margin-top:12px"><button class="btn ghost" id="mno">Close</button><button class="btn primary" id="wfnew">${ic('plus',14)} New workflow</button></div></div>`,'xwide');
  $('#mno').onclick=closeModal;$('#wfnew').onclick=()=>wfEdit(null);wfList()}
async function wfList(){let j;try{j=await api('/api/workflow',{op:'list'})}catch(e){$('#wfl')&&($('#wfl').innerHTML=`<div class="err">${esc(e.message)}</div>`);return}
  WFX.list=j.workflows;WFX.runs=j.runs;const el=$('#wfl');if(!el)return;
  el.innerHTML=j.workflows.length?`<div class="wfcards">${j.workflows.map(w=>{const r=j.runs.find(x=>x.wid===w.id);
      return `<div class="wfc"><div class="wfch"><b>${esc(w.name)}</b>${r?`<span class="gst ${r.status==='ok'?'ok':r.status==='running'?'warn':'bad'}" title="${esc(new Date(r.t0*1000).toLocaleString())}">${(r.status==='running'?'running…':r.status==='ok'?'last run ok':'last run '+r.status)+(r.trigger==='schedule'?' (scheduled)':'')}</span>`:''}</div>
        ${w.schedule&&w.schedule.on?`<div class="wfsch">${ic('clock',12)} ${esc(wfSchedText(w.schedule))}${w.next?` · <span class="dim">next ${esc(wfIn(w.next))}</span>`:''}${w.missed?` <span class="gst warn" title="Kubeock was closed or the computer was asleep">missed ${esc(new Date(w.missed*1000).toLocaleString([],{month:'short',day:'numeric',hour:'2-digit',minute:'2-digit'}))}</span>`:''}</div>`:''}
        ${w.note?`<div class="dim small">${esc(w.note)}</div>`:''}
        <ol class="wfsteps">${w.steps.slice(0,6).map(s=>`<li>${ic(WFT[s.type][1],12)} ${esc(wfDesc(s))}</li>`).join('')}${w.steps.length>6?`<li class="dim">…${w.steps.length-6} more</li>`:''}</ol>
        <div class="row" style="gap:6px;margin-top:auto"><button class="btn primary sm" data-wfrun="${esc(w.id)}">${ic('play',12)} Run</button>${r?`<button class="btn ghost sm" data-wfsee="${esc(r.id)}">Last run</button>`:''}<span class="grow"></span>
          <button class="icon-btn sm" data-wfed="${esc(w.id)}" title="Edit">${ic('edit',14)}</button><button class="icon-btn sm" data-wfdup="${esc(w.id)}" title="Duplicate">${ic('copy',14)}</button><button class="icon-btn sm" data-wfdel="${esc(w.id)}" title="Delete">${ic('trash',14)}</button></div></div>`}).join('')}</div>`
    :`<div class="empty ecard"><div class="bigic">${ic('layers',22)}</div><b>No workflows yet</b><div class="emsg">A workflow is a list of steps — e.g. <i>git pull on 3 servers → restart the api container → rollout restart a deployment</i> — that runs with one click and stops at the first failure.</div></div>`;
  el.onclick=async e=>{const b=e.target.closest('button');if(!b)return;const w=WFX.list.find(x=>x.id===(b.dataset.wfrun||b.dataset.wfed||b.dataset.wfdup||b.dataset.wfdel));
    if(b.dataset.wfrun)return wfRun(w);if(b.dataset.wfsee)return wfWatch(b.dataset.wfsee);if(b.dataset.wfed)return wfEdit(w);
    if(b.dataset.wfdup)return wfEdit({...JSON.parse(JSON.stringify(w)),id:null,name:w.name+' (copy)'});
    if(b.dataset.wfdel){closeModal();if(await confirmBox(`Delete the workflow <b>${esc(w.name)}</b>? Its steps are not run.`,'Delete',true)){try{await api('/api/workflow',{op:'delete',id:w.id});toast('Workflow deleted','ok')}catch(er){toast(esc(er.message),'bad')}}openWorkflows()}}}
const WFD=['Mon','Tue','Wed','Thu','Fri','Sat','Sun'];
function wfSchedText(c){if(!c||!c.on)return '';if(c.kind==='interval'){const m=c.minutes;return m%1440===0?`every ${m/1440} day${m>1440?'s':''}`:m%60===0?`every ${m/60} h`:`every ${m} min`}
  const d=c.days||[];return `${d.length===7?'daily':d.join()==='0,1,2,3,4'?'weekdays':d.map(x=>WFD[x]).join(' ')} at ${c.time}`}
function wfIn(t){const s=Math.round(t-Date.now()/1000);if(s<60)return 'in <1 min';if(s<3600)return `in ${Math.round(s/60)} min`;if(s<86400){const m=Math.round(s/60);return `in ${Math.floor(m/60)} h${m%60?` ${m%60} min`:''}`}return new Date(t*1000).toLocaleString([],{weekday:'short',hour:'2-digit',minute:'2-digit'})}
function wfDesc(s){return s.type==='cmd'?`${s.servers.join(', ')}: ${s.cmd}`:s.type==='docker'?`${s.action} ${s.name} on ${s.server}`:s.type==='k8s'?`${s.op==='restart'?'rollout restart':'scale to '+s.replicas} ${s.ns}/${s.name} · ${kShort(String(s.cid).replace(/^(ctx|ssh):/,''))}`:`wait ${s.seconds} s`}
// ---- editor ----
async function wfEdit(w){w=w?JSON.parse(JSON.stringify(w)):{id:null,name:'',note:'',steps:[],stop_on_error:true};w.schedule=Object.assign({on:false,kind:'daily',time:'02:00',days:[0,1,2,3,4,5,6],minutes:60},w.schedule||{});
  modal(`<div class="form wfm"><h3>${ic('layers',18)} ${w.id?'Edit workflow':'New workflow'}</h3><div class="dim" style="padding:10px"><span class="spin"></span> loading servers and clusters…</div></div>`,'xwide');
  await wfRefs();
  const draw=()=>{$('#mbox').innerHTML=`<div class="form wfm"><h3>${ic('layers',18)} ${w.id?'Edit workflow':'New workflow'}</h3>
    <div class="row" style="gap:10px"><input id="wfn" placeholder="Name, e.g. Deploy api" value="${esc(w.name)}" style="flex:1"><input id="wfnote" placeholder="Note (optional)" value="${esc(w.note||'')}" style="flex:1.4"></div>
    <div id="wfs" class="wfedit">${w.steps.map((s,i)=>wfStepForm(s,i,w.steps.length)).join('')||'<div class="dim small" style="padding:14px">No steps yet — add one below.</div>'}</div>
    <div class="row" style="gap:6px;flex-wrap:wrap">${Object.entries(WFT).map(([k,[l,i]])=>`<button class="btn sm" data-wfadd="${k}">${ic(i,12)} ${l}</button>`).join('')}</div>
    <label class="toggle" style="margin-top:10px"><input type="checkbox" id="wfstop" ${w.stop_on_error!==false?'checked':''}><span></span>Stop at the first step that fails</label>
    ${wfSchedForm(w.schedule)}
    <div id="wferr" class="err"></div>
    <div class="row end" style="gap:8px;margin-top:8px"><button class="btn ghost" id="wfback">Back</button><button class="btn primary" id="wfsave">${ic('check',14)} Save</button></div></div>`;
    const sync=()=>{w.name=$('#wfn').value;w.note=$('#wfnote').value;w.stop_on_error=$('#wfstop').checked;
      const c=w.schedule;c.on=$('#wfson').checked;c.kind=$('#wfsk').value;c.time=$('#wfst').value||'02:00';c.minutes=Math.round((+$('#wfsm').value||1)*(+$('#wfsu').value));c.days=$$('[data-wday].on').map(b=>+b.dataset.wday);
      $$('#wfs [data-si]').forEach(el=>{const s=w.steps[+el.dataset.si],v=k=>{const x=el.querySelector(`[data-f="${k}"]`);return x?(x.type==='checkbox'?x.checked:x.value):undefined};
        if(s.type==='cmd'){s.servers=[...el.querySelectorAll('[data-srv]:checked')].map(x=>x.dataset.srv);s.cmd=v('cmd');s.sudo=v('sudo');s.timeout=+v('timeout')||300}
        else if(s.type==='docker'){s.server=v('server');s.name=v('name');s.action=v('action')}
        else if(s.type==='k8s'){s.cid=v('cid');s.kind=v('kind');s.ns=v('ns');s.name=v('name');s.op=v('op');s.replicas=+v('replicas')||0}
        else s.seconds=+v('seconds')||10})};
    $('#wfback').onclick=openWorkflows;
    $('#wfson').onchange=$('#wfsk').onchange=()=>{sync();draw()};
    $$('[data-wday]').forEach(b=>b.onclick=()=>{b.classList.toggle('on');if(!$$('[data-wday].on').length)b.classList.add('on')});
    $$('[data-wfadd]').forEach(b=>b.onclick=()=>{sync();const t=b.dataset.wfadd;
      w.steps.push(t==='cmd'?{type:t,servers:[],cmd:'',sudo:false,timeout:300}:t==='docker'?{type:t,server:WFX.srv[0]||'',name:'',action:'restart'}:t==='k8s'?{type:t,cid:(WFX.cl[0]||{}).id||'',kind:'deployments',ns:'default',name:'',op:'restart',replicas:1}:{type:'wait',seconds:10});draw()});
    $('#wfs').onclick=e=>{const b=e.target.closest('[data-sm]');if(!b)return;sync();const i=+b.dataset.i,m=b.dataset.sm;
      if(m==='up'&&i>0)[w.steps[i-1],w.steps[i]]=[w.steps[i],w.steps[i-1]];if(m==='down'&&i<w.steps.length-1)[w.steps[i+1],w.steps[i]]=[w.steps[i],w.steps[i+1]];if(m==='rm')w.steps.splice(i,1);draw()};
    $('#wfs').onchange=e=>{if(e.target.matches('[data-f="server"],[data-f="op"]')){sync();draw()}};
    $('#wfsave').onclick=async()=>{sync();try{const j=await api('/api/workflow',{op:'save',...w});toast(`Workflow <b>${esc(j.workflow.name)}</b> saved${j.workflow.schedule.on?' · runs '+esc(wfSchedText(j.workflow.schedule)):''}`,'ok');openWorkflows()}catch(e){$('#wferr').textContent=e.message}}};
  draw()}
function wfSchedForm(c){const u=c.minutes%1440===0?1440:c.minutes%60===0?60:1;
  return `<div class="wfsched ${c.on?'on':''}"><label class="toggle"><input type="checkbox" id="wfson" ${c.on?'checked':''}><span></span><div><b>Run on a schedule</b> <small class="dim">— e.g. nightly cleanup, hourly health check</small></div></label>
    <div class="row wfsrow" style="gap:8px;flex-wrap:wrap;align-items:center;${c.on?'':'display:none'}">
      <select id="wfsk" style="width:auto"><option value="daily" ${c.kind!=='interval'?'selected':''}>At a time of day</option><option value="interval" ${c.kind==='interval'?'selected':''}>Every…</option></select>
      <span class="${c.kind==='interval'?'hidden':''} row" style="gap:8px;align-items:center"><input id="wfst" type="time" value="${esc(c.time||'02:00')}" style="width:auto">
        <span class="wdays">${WFD.map((d,i)=>`<button type="button" class="wday ${(c.days||[]).includes(i)?'on':''}" data-wday="${i}">${d.slice(0,2)}</button>`).join('')}</span></span>
      <span class="${c.kind==='interval'?'':'hidden'} row" style="gap:6px;align-items:center"><input id="wfsm" type="number" min="1" value="${c.minutes/u}" style="width:80px!important">
        <select id="wfsu" style="width:auto"><option value="1" ${u===1?'selected':''}>minutes</option><option value="60" ${u===60?'selected':''}>hours</option><option value="1440" ${u===1440?'selected':''}>days</option></select></span>
    </div>
    ${c.on?`<div class="dim small" style="margin-top:6px">${ic('info',12)} Runs only while Kubeock is open, in this computer's time. A run missed by more than 15 min (Kubeock closed, computer asleep) is skipped. Protected servers and risky commands are asked about now, on Save — that answer is used for the scheduled runs.</div>`:''}</div>`}
function wfStepForm(s,i,n){const opt=(v,l,cur)=>`<option value="${esc(v)}" ${v===cur?'selected':''}>${esc(l)}</option>`;let body;
  if(s.type==='cmd')body=`<div class="wfsrv">${WFX.srv.map(x=>`<label><input type="checkbox" data-srv="${esc(x)}" ${s.servers.includes(x)?'checked':''}>${esc(x)}</label>`).join('')||'<span class="dim small">No servers</span>'}</div>
      <textarea data-f="cmd" class="mono" rows="2" spellcheck="false" placeholder="e.g. cd /srv/api && git pull">${esc(s.cmd)}</textarea>
      <div class="row" style="gap:14px;align-items:center"><label class="toggle"><input type="checkbox" data-f="sudo" ${s.sudo?'checked':''}><span></span>with sudo</label><label class="small dim">timeout <input data-f="timeout" type="number" min="5" max="1800" value="${s.timeout||300}" style="width:80px!important"> s</label></div>`;
  else if(s.type==='docker'){const cs=WFX.ctr.filter(c=>c.server===s.server);
    body=`<div class="row" style="gap:8px"><select data-f="action" style="width:auto">${opt('restart','Restart',s.action)}${opt('stop','Stop',s.action)}${opt('start','Start',s.action)}</select>
      <select data-f="server" style="width:auto">${(WFX.srv.includes(s.server)||!s.server?[]:[s.server]).concat(WFX.srv).map(x=>opt(x,x,s.server)).join('')}</select>
      <input data-f="name" list="wfdl${i}" placeholder="container name" value="${esc(s.name)}" style="flex:1"><datalist id="wfdl${i}">${cs.map(c=>`<option value="${esc(c.name)}">`).join('')}</datalist></div>`}
  else if(s.type==='k8s')body=`<div class="row" style="gap:8px;flex-wrap:wrap"><select data-f="op" style="width:auto">${opt('restart','Rollout restart',s.op)}${opt('scale','Scale',s.op)}</select>
      <select data-f="kind" style="width:auto">${opt('deployments','Deployment',s.kind)}${opt('statefulsets','StatefulSet',s.kind)}${opt('daemonsets','DaemonSet',s.kind)}</select>
      <select data-f="cid" style="width:auto;max-width:220px">${(WFX.cl.some(c=>c.id===s.cid)||!s.cid?[]:[{id:s.cid,name:s.cid}]).concat(WFX.cl).map(c=>opt(c.id,kShort(c.name),s.cid)).join('')}</select>
      <input data-f="ns" placeholder="namespace" value="${esc(s.ns)}" style="width:140px"><input data-f="name" placeholder="name" value="${esc(s.name)}" style="flex:1;min-width:140px">
      ${s.op==='scale'?`<label class="small dim">replicas <input data-f="replicas" type="number" min="0" max="1000" value="${s.replicas||0}" style="width:70px!important"></label>`:''}</div>`;
  else body=`<label class="small">Wait <input data-f="seconds" type="number" min="1" max="3600" value="${s.seconds}" style="width:80px!important"> seconds</label>`;
  return `<div class="wfst" data-si="${i}"><div class="wfsth"><span class="wfnum">${i+1}</span>${ic(WFT[s.type][1],13)} <b>${WFT[s.type][0]}</b><span class="grow"></span>
    <button class="icon-btn sm" data-sm="up" data-i="${i}" ${i?'':'disabled'} title="Move up">${ic('up',13)}</button><button class="icon-btn sm" data-sm="down" data-i="${i}" ${i<n-1?'':'disabled'} title="Move down" style="transform:rotate(180deg)">${ic('up',13)}</button><button class="icon-btn sm" data-sm="rm" data-i="${i}" title="Remove step">${ic('x',13)}</button></div>${body}</div>`}
// ---- run ----
async function wfRun(w){closeModal();
  if(!await confirmBox(`Run the workflow <b>${esc(w.name)}</b>?<ol class="small" style="text-align:left;margin:8px 0 0 18px">${w.steps.map(s=>`<li>${esc(wfDesc(s))}</li>`).join('')}</ol>`,'Run'))return openWorkflows();
  try{const j=await api('/api/workflow',{op:'run',id:w.id});wfWatch(j.run)}catch(e){toast(esc(e.message),'bad');openWorkflows()}}
async function wfWatch(rid){let open=new Set();
  modal(`<div class="form wfm"><h3 id="wfrh">${ic('layers',18)} Workflow run</h3><div id="wfr"><span class="spin"></span></div>
    <div class="row end" style="gap:8px;margin-top:12px"><button class="btn ghost" id="wfrb">All workflows</button><button class="btn danger hidden" id="wfrs">${ic('stop',13)} Stop after this step</button></div></div>`,'xwide');
  $('#wfrb').onclick=openWorkflows;$('#wfrs').onclick=async()=>{try{await api('/api/workflow',{op:'stop',run:rid});toast('Stopping after the current step','info')}catch(e){toast(esc(e.message),'bad')}};
  let last=null;
  const tick=async()=>{if(!$('#wfr'))return;let r;try{r=(await api('/api/workflow',{op:'status',run:rid})).run}catch(e){$('#wfr').innerHTML=`<div class="err">${esc(e.message)}</div>`;return}
    if(!$('#wfr'))return;last=r;render(r);
    if(r.status==='running')setTimeout(tick,1000);else toast(`Workflow <b>${esc(r.name)}</b>: ${r.status==='ok'?'all steps done':r.status}`,r.status==='ok'?'ok':'bad')};
  const render=r=>{
    $('#wfrh').innerHTML=`${ic('layers',18)} ${esc(r.name)} <span class="gst ${r.status==='ok'?'ok':r.status==='running'?'warn':'bad'}">${r.status==='running'?'running…':r.status==='ok'?'done':r.status}</span>`;
    $('#wfrs').classList.toggle('hidden',r.status!=='running');
    $('#wfr').innerHTML=`<div class="wfrun">${r.steps.map((s,i)=>`<div class="wfrs ${s.status}"><div class="wfrsh" data-wo="${i}"><span class="wfri">${s.status==='running'?'<span class="spin"></span>':ic(s.status==='ok'?'check':s.status==='failed'?'alert':s.status==='skipped'?'x':'clock',13)}</span>
      <b>${i+1}.</b> <span class="grow">${esc(s.text)}</span>${s.ms!=null?`<span class="dim small">${(s.ms/1000).toFixed(1)} s</span>`:''}</div>
      ${s.output&&(open.has(i)||s.status==='failed')?`<pre class="wfout">${esc(s.output)}</pre>`:''}</div>`).join('')}</div>`;
    $('#wfr').onclick=e=>{const h=e.target.closest('[data-wo]');if(!h)return;const i=+h.dataset.wo;open.has(i)?open.delete(i):open.add(i);render(last)}};
  tick()}

// ---- tell about finished scheduled runs (main window only) ----
async function wfSchedWatch(){if(EMBED||LOCKUI)return;let j;try{j=await raw('/api/workflow',{op:'list'})}catch(_){return}if(!j||!j.runs)return;
  let seen=null;try{const v=localStorage.getItem('kubeock.wfseen');seen=v==null?null:+v}catch(_){}
  const done=j.runs.filter(r=>r.trigger==='schedule'&&r.status!=='running'&&r.t1),top=Math.max(seen||0,Date.now()/1000-1,...done.map(r=>r.t1));
  try{localStorage.setItem('kubeock.wfseen',String(top))}catch(_){}
  if(seen==null)return;                                    // the first look only learns what is there
  for(const r of done.filter(r=>r.t1>seen).reverse()){const ok=r.status==='ok';
    toast(`${ic('clock',14)} Scheduled workflow <b>${esc(r.name)}</b>: ${ok?'all steps done':esc(r.status)}`,ok?'ok':'bad',8000);
    if(!ok&&alCfg().notify&&window.Notification&&Notification.permission==='granted'){try{const n=new Notification('⛔ Scheduled workflow failed',{body:r.name,tag:'vx-wf-'+r.id,icon:'/logo.svg'});n.onclick=()=>{window.focus();wfWatch(r.id);n.close()}}catch(_){}}}}
if(!EMBED){setTimeout(wfSchedWatch,8000);setInterval(wfSchedWatch,60000)}
