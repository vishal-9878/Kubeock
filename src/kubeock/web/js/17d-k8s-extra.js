// ---------- Kubernetes extras: diff before saving YAML, deployment revisions (rollback to any, set image, pause), merged workload logs ----------
// show what kubectl would change (server-side dry run); resolves true when the user confirms
async function kDiffConfirm(yaml,ns,title){let j;
  try{j=await api('/api/k8s_apply',{cid:K.cid,yaml,op:'diff',ns:ns||''})}
  catch(e){return await confirmBox(`Could not compute the diff (${esc(e.message)}). Save anyway?`,'Save anyway',true)}
  if(j.same){toast('No changes compared to the cluster','info',2500);return false}
  return new Promise(res=>{dlg2(`<h3>${ic('layers',18)} ${esc(title||'Review changes')} <span class="dim small">what changes in the cluster</span></h3>
    <pre class="term chrome diff" style="max-height:60vh;overflow:auto">${diffHtml(j.diff)}</pre>
    <div class="row end" style="margin-top:8px"><button class="btn ghost" id="kdfno">Back to editing</button><button class="btn primary" id="kdfok">${ic('check',14)} Apply these changes</button></div>`);
    $('#kdfno').onclick=()=>{closeDlg2();res(false)};$('#kdfok').onclick=()=>{closeDlg2();res(true)}})}
// deployment revisions
async function kRevs(s,body){body.innerHTML='<div class="mut" style="padding:30px;text-align:center"><span class="spin"></span></div>';
  let j;try{j=await api('/api/k8s_rollouts',{cid:K.cid,ns:s.ns,name:s.name})}catch(e){body.innerHTML=`<div class="note bad">${esc(e.message)}</div>`;return}
  if(K.sel!==s||s.tab!=='revs')return;
  const base={cid:K.cid,kind:'deployments',namespaced:true,ns:s.ns,name:s.name};
  body.innerHTML=`<div class="row" style="gap:8px;margin-bottom:10px;flex-wrap:wrap">
      <select id="krimc" style="width:auto">${j.containers.map(c=>`<option>${esc(c)}</option>`).join('')}</select><input id="krimg" class="mono" placeholder="new image, e.g. nginx:1.27" style="flex:1;min-width:200px"><button class="btn sm primary" id="krset">${ic('upload',13)} Set image</button>
      <button class="btn sm" id="krpause">${j.paused?`${ic('play',13)} Resume rollout`:`${ic('stop',13)} Pause rollout`}</button></div>
    ${j.paused?'<div class="note warn" style="margin-bottom:8px">Rollout is <b>paused</b>: changes to the pod template wait until you resume.</div>':''}
    <table class="kt"><thead><tr><th>Revision</th><th>Images</th><th>Pods</th><th>Created</th><th>Change cause</th><th></th></tr></thead><tbody>
    ${j.revisions.map(r=>`<tr${r.current?' class="on"':''}><td><b>#${r.revision}</b>${r.current?' <span class="gst ok">current</span>':''}</td><td class="mono small">${r.images.map(esc).join('<br>')}</td><td>${r.pods}</td><td class="nowrap">${r.created?kAgo(Date.parse(r.created)/1000):''}</td><td class="small">${esc(r.cause||'—')}</td>
      <td>${r.current?'':`<button class="btn sm" data-krb="${r.revision}">${ic('restart',12)} Roll back to #${r.revision}</button>`}</td></tr>`).join('')||'<tr><td colspan="6" class="dim">No revisions found</td></tr>'}</tbody></table>`;
  const sel=$('#krimc'),cur=()=>{const r=j.revisions.find(x=>x.current);return r?r.images[j.containers.indexOf(sel.value)]||'':''};$('#krimg').value=cur();sel.onchange=()=>{$('#krimg').value=cur()};
  $('#krset').onclick=()=>busy($('#krset'),async()=>{const img=$('#krimg').value.trim();if(!img||img===cur())return toast('Type a different image','info');
    if(!await confirmBox(`Change the image of <b>${esc(sel.value)}</b> in <b>${esc(s.name)}</b> to<br><code>${esc(img)}</code>?<br><span class="small">A new rollout starts; you can roll back from this tab.</span>`,'Set image'))return;
    try{await api('/api/k8s_action',{...base,op:'image',container:sel.value,image:img});toast('Image changed — rolling out','ok');setTimeout(()=>{if(K.sel===s&&s.tab==='revs')kRevs(s,body)},1500)}catch(e){toast(esc(e.message),'bad',8000)}});
  $('#krpause').onclick=()=>busy($('#krpause'),async()=>{try{await api('/api/k8s_action',{...base,op:j.paused?'resume_rollout':'pause_rollout'});kRevs(s,body)}catch(e){toast(esc(e.message),'bad')}});
  body.onclick=async e=>{const b=e.target.closest('[data-krb]');if(!b||body.dataset.tab!=='revs')return;const rev=+b.dataset.krb,r=j.revisions.find(x=>x.revision===rev);
    if(!await confirmBox(`Roll <b>${esc(s.name)}</b> back to revision <b>#${rev}</b>?<br><span class="small mono">${r.images.map(esc).join('<br>')}</span>`,'Roll back',true))return;
    try{await api('/api/k8s_action',{...base,op:'undo',revision:rev});toast(`Rolling back to #${rev}`,'ok');setTimeout(()=>{if(K.sel===s&&s.tab==='revs')kRevs(s,body)},1500)}catch(er){toast(esc(er.message),'bad',8000)}}}
// logs of every pod of a deployment / statefulset / daemonset / job, merged
async function kWLogs(s,body){const st=s.wl||(s.wl={tail:1000,since:'',ts:false,q:'',follow:false});
  body.innerHTML=`<div class="row" style="gap:8px;margin-bottom:8px;flex-wrap:wrap"><span class="dim small">All pods, merged</span>
    <select id="kwlt" style="width:auto">${[200,1000,5000].map(n=>`<option ${st.tail==n?'selected':''} value="${n}">last ${n}</option>`).join('')}</select>
    <select id="kwls" style="width:auto">${[['','any time'],['5m','5 min'],['30m','30 min'],['1h','1 hour'],['6h','6 hours'],['24h','24 hours']].map(([v,l])=>`<option value="${v}" ${st.since===v?'selected':''}>${l}</option>`).join('')}</select>
    <label class="small" style="display:flex;gap:5px;align-items:center;margin:0"><input type="checkbox" id="kwlts" ${st.ts?'checked':''}> time order</label>
    <label class="toggle"><input type="checkbox" id="kwlf" ${st.follow?'checked':''}><span></span>Follow</label>
    <div class="search" style="flex:1;min-width:160px"><span>${ic('search',13)}</span><input id="kwlq" placeholder="Filter / highlight" value="${esc(st.q)}"></div>
    <button class="btn sm ghost" id="kwldl" title="Download">${ic('download',13)}</button></div>
    <pre class="kpre klog" id="kwlo"><span class="spin"></span></pre>`;
  let text='';const out=$('#kwlo');
  const show=()=>{const q=st.q.toLowerCase(),at=out.scrollHeight-out.scrollTop-out.clientHeight<40;const ls=text.split('\n').filter(l=>!q||l.toLowerCase().includes(q));
    const re=q?new RegExp(q.replace(/[.*+?^${}()|[\]\\]/g,'\\$&'),'gi'):null;
    out.innerHTML=ls.slice(-5000).map(l=>{let h=esc(l).replace(/^(\[pod\/[^\]]+\])/,'<span class="kwlp">$1</span>');if(re)h=h.replace(re,m=>`<mark>${m}</mark>`);return h}).join('\n')||'<span class="dim">No log lines</span>';if(at)out.scrollTop=out.scrollHeight};
  const load=async()=>{try{const j=await api('/api/k8s_logs',{cid:K.cid,ns:s.ns,name:s.name,workload:s.kind,tail:st.tail,since:st.since,timestamps:st.ts});if(K.sel!==s||s.tab!=='wlogs')return;text=j.text;show()}
    catch(e){if(K.sel===s)out.textContent=e.message;clearInterval(K.logT);K.logT=null}};
  const follow=()=>{clearInterval(K.logT);K.logT=st.follow?setInterval(()=>{if(!document.hidden)load()},4000):null};
  $('#kwlt').onchange=e=>{st.tail=+e.target.value;load()};$('#kwls').onchange=e=>{st.since=e.target.value;load()};$('#kwlts').onchange=e=>{st.ts=e.target.checked;load()};
  $('#kwlf').onchange=e=>{st.follow=e.target.checked;follow()};$('#kwlq').oninput=e=>{st.q=e.target.value;show()};
  $('#kwldl').onclick=()=>{const a=document.createElement('a');a.href=URL.createObjectURL(new Blob([text],{type:'text/plain'}));a.download=`${s.name}-all-pods.log`;document.body.appendChild(a);a.click();a.remove()};
  await load();follow()}
