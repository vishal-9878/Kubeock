// ---------- infrastructure map: servers -> compose projects -> containers, PM2, clusters -> nodes -> namespaces ----------
const IM={q:'',show:new Set(['docker','pm2','k8s']),bad:false,idx:null,k8:{},cl:[]};
async function openMap(){
  modal(`<div class="form imm"><h3><span class="bigic" style="width:36px;height:36px;border-radius:11px">${ic('grid',18)}</span> Infrastructure map <span class="dim small" style="font-weight:400">everything you run, and where</span></h3>
    <div class="row" style="gap:8px;align-items:center;flex-wrap:wrap"><div class="lxq" style="max-width:340px"><span class="lxqi">${ic('search',14)}</span><input id="imq" placeholder="Find a server, container, image, port, pod…" value="${esc(IM.q)}" autocomplete="off"></div>
      ${[['docker','box','Docker'],['pm2','bolt','PM2'],['k8s','k8s','Kubernetes']].map(([k,i,l])=>`<button class="fccat ${IM.show.has(k)?'on':''}" data-ims="${k}">${ic(i,12)} ${l}</button>`).join('')}
      <label class="toggle" style="margin:0"><input type="checkbox" id="imbad" ${IM.bad?'checked':''}><span></span><div class="small">only problems</div></label>
      <span class="grow"></span><span class="imleg small dim"><i class="ok"></i>running <i class="warn"></i>unhealthy / pending <i class="bad"></i>crashed / down <i class="dim"></i>stopped</span>
      <button class="btn sm ghost" id="imre">${ic('restart',13)}</button></div>
    <div id="imb" class="imb"><div class="dim" style="padding:30px;text-align:center"><span class="spin"></span> collecting servers, containers and clusters…</div></div>
    <div class="row end" style="margin-top:10px"><span class="small dim grow" id="imsum"></span><button class="btn ghost" id="mno">Close</button></div></div>`,'xwide');
  $('#mno').onclick=closeModal;$('#imre').onclick=()=>imLoad(true);
  $('#imq').oninput=e=>{IM.q=e.target.value;imDraw()};$('#imbad').onchange=e=>{IM.bad=e.target.checked;imDraw()};
  $$('[data-ims]').forEach(b=>b.onclick=()=>{const k=b.dataset.ims;IM.show.has(k)?IM.show.delete(k):IM.show.add(k);b.classList.toggle('on',IM.show.has(k));imDraw()});
  imLoad(false)}
async function imLoad(force){try{const [i,k]=await Promise.all([api('/api/index',{force:!!force}),api('/api/k8s_clusters').catch(()=>({clusters:[]}))]);IM.idx=i;IM.cl=(k.clusters||[]).filter(c=>!c.hidden)}
  catch(e){$('#imb')&&($('#imb').innerHTML=`<div class="err">${esc(e.message)}</div>`);return}
  if(force)IM.k8={};imDraw();
  let n=0;const todo=IM.cl.filter(c=>!IM.k8[c.id]).slice(0,8);
  await Promise.all(todo.map(async c=>{try{const j=await raw('/api/k8s_overview',{cid:c.id,ns:''});IM.k8[c.id]=j.ok?j:{error:j.error||(j.need_sudo?'sudo password needed':'not reachable')}}catch(e){IM.k8[c.id]={error:e.message}}if(++n&&$('#imb'))imDraw()}))}
function imCst(c){const s=c.status||'';if(/^Restarting/i.test(s)||(/^Exited \((?!0\))/i.test(s)))return 'bad';if(/unhealthy/i.test(s))return 'warn';return c.running?'ok':'dim'}
function imPorts(p){return [...new Set(String(p||'').split(',').map(x=>x.trim()).map(x=>{const m=x.match(/:(\d+)->(\d+)\/(\w+)/);return m?(m[1]===m[2]?':'+m[1]:`:${m[1]}→${m[2]}`)+(m[3]==='udp'?'/udp':''):''}).filter(Boolean))]}
function imDraw(){const b=$('#imb');if(!b||!IM.idx)return;const q=IM.q.trim().toLowerCase(),hit=s=>!q||String(s).toLowerCase().includes(q);
  const I=IM.idx,on=new Set([...(I.pages.docker||[]),...(I.pages.pm2||[])]),SV=I.servers.filter(s=>on.has(s.name)).sort((a,b)=>byName(a.name,b.name));
  let nC=0,nP=0,nBad=0;const cards=[];
  for(const s of SV){const cs=(IM.show.has('docker')?I.containers.filter(c=>c.server===s.name&&!/^k8s_/.test(c.name)):[]),ps=(IM.show.has('pm2')?I.pm2.filter(p=>p.server===s.name):[]);
    const sOff=OFF.includes(s.state),sHit=hit(s.name);
    let C=cs.filter(c=>sHit||hit(c.name+' '+c.image+' '+c.project+' '+c.ports)),P=ps.filter(p=>sHit||hit(p.name+' '+p.script));
    if(IM.bad){C=C.filter(c=>imCst(c)!=='ok');P=P.filter(p=>p.status!=='online'||p.unstable>0)}
    if(!sHit&&!C.length&&!P.length)continue;if(IM.bad&&!sOff&&!C.length&&!P.length)continue;
    nC+=C.length;nP+=P.length;nBad+=C.filter(c=>imCst(c)==='bad').length+P.filter(p=>/err/.test(p.status||'')).length+(sOff?1:0);
    const proj={};C.forEach(c=>{(proj[c.project||'']=proj[c.project||'']||[]).push(c)});
    const m=s.m||{},cpu=cpuPct(m);
    cards.push(`<div class="imc ${sOff?'off':''}"><div class="imh" data-imsv="${esc(s.name)}"><span class="ddot ${sOff?'bad':s.state==='unknown'?'dim':'ok'}"></span><b>${esc(s.name)}</b>
        <span class="grow"></span>${sOff?`<span class="gst bad">${esc(offWhy(s)[0])}</span>`:m.mem!=null?`<span class="dim small mono">cpu ${cpu!=null?Math.round(cpu):'–'}% · mem ${m.mem}% · disk ${m.disk}%</span>`:''}</div>
      ${Object.entries(proj).sort((a,b)=>(a[0]?0:1)-(b[0]?0:1)||byName(a[0],b[0])).map(([pj,arr])=>`<div class="imp"><div class="impn">${ic(pj?'layers':'box',11)} ${pj?esc(pj):'<span class="dim">standalone</span>'} <span class="dim">${arr.filter(c=>c.running).length}/${arr.length}</span></div>
        <div class="impl">${arr.sort((a,b)=>byName(a.name,b.name)).map(c=>{const st=imCst(c),pt=imPorts(c.ports);return `<span class="imi ${st}" data-imc="${esc(s.name)}|${esc(c.name)}" title="${esc(c.image)} · ${esc(c.status)}"><i></i>${esc(c.service||c.name)}${pt.length?`<em>${pt.slice(0,3).map(esc).join(' ')}${pt.length>3?' …':''}</em>`:''}</span>`}).join('')}</div></div>`).join('')}
      ${P.length?`<div class="imp"><div class="impn">${ic('bolt',11)} PM2 <span class="dim">${P.filter(p=>p.status==='online').length}/${P.length}</span></div><div class="impl">${P.map(p=>{const st=p.status==='online'?(p.unstable>0||p.restarts>=10?'warn':'ok'):/err/.test(p.status||'')?'bad':'dim';
          return `<span class="imi ${st}" data-imp="${esc(s.name)}|${esc(p.user)}|${esc(p.name)}" title="${esc(p.status)} · ${esc(p.user)} · ↻ ${p.restarts}"><i></i>${esc(p.name)}</span>`}).join('')}</div></div>`:''}
      ${!C.length&&!P.length&&!sOff?'<div class="dim small" style="padding:4px 2px">nothing running here</div>':''}</div>`)}
  if(IM.show.has('k8s'))for(const c of IM.cl){const o=IM.k8[c.id],cHit=hit(c.name);
    if(!o){cards.push(`<div class="imc"><div class="imh"><span class="ddot dim"></span><b>${ic('k8s',12)} ${esc(kShort(c.name))}</b><span class="grow"></span><span class="spin" style="width:10px;height:10px"></span></div></div>`);continue}
    if(o.error){if(cHit)cards.push(`<div class="imc off"><div class="imh" data-imk="${esc(c.id)}"><span class="ddot bad"></span><b>${ic('k8s',12)} ${esc(kShort(c.name))}</b><span class="grow"></span><span class="gst bad">${esc(kWhy(o.error))}</span></div></div>`);nBad++;continue}
    let N=(o.nodelist||[]).filter(n=>cHit||hit(n.name)),NS=(o.namespaces||[]).filter(n=>cHit||hit(n.name));
    if(IM.bad){N=N.filter(n=>!n.ready||(n.pressure&&n.pressure.length));NS=NS.filter(n=>n.bad||n.warn)}
    if(!cHit&&!N.length&&!NS.length)continue;if(IM.bad&&!N.length&&!NS.length)continue;
    nBad+=NS.reduce((a,n)=>a+(n.bad||0),0);
    cards.push(`<div class="imc"><div class="imh" data-imk="${esc(c.id)}"><span class="ddot ${o.ready<o.nodes?'warn':'ok'}"></span><b>${ic('k8s',12)} ${esc(kShort(c.name))}</b><span class="grow"></span><span class="dim small">${o.ready}/${o.nodes} nodes · ${o.pods} pods</span></div>
      <div class="imp"><div class="impn">${ic('server',11)} nodes</div><div class="impl">${N.map(n=>`<span class="imi ${n.ready?(n.pressure&&n.pressure.length?'warn':'ok'):'bad'}" title="${esc((n.roles||'')+' · '+(n.ver||''))}"><i></i>${esc(n.name)}<em>${n.ucpu!=null?Math.round(n.ucpu)+'% cpu':''}</em></span>`).join('')}</div></div>
      <div class="imp"><div class="impn">${ic('folder',11)} namespaces</div><div class="impl">${NS.map(n=>`<span class="imi ${n.bad?'bad':n.warn?'warn':n.ok?'ok':'dim'}" data-imns="${esc(c.id)}|${esc(n.name)}" title="${n.ok} ok · ${n.warn} warn · ${n.bad} failing"><i></i>${esc(n.name)}<em>${n.ok+n.warn+n.bad+n.dim} pods${n.bad?` · ${n.bad} bad`:''}</em></span>`).join('')}</div></div></div>`)}
  $('#imsum').innerHTML=`${SV.length} server${SV.length===1?'':'s'} · ${nC} container${nC===1?'':'s'} · ${nP} PM2 · ${IM.cl.length} cluster${IM.cl.length===1?'':'s'}${nBad?` · <b style="color:var(--bad)">${nBad} problem${nBad>1?'s':''}</b>`:''}`;
  b.innerHTML=cards.length?`<div class="imgrid">${cards.join('')}</div>`:`<div class="empty ecard"><div class="bigic">${ic(IM.bad?'check':'search',22)}</div><b>${IM.bad?'No problems':'Nothing matches'}</b></div>`;
  b.onclick=e=>{const t=e.target.closest('[data-imc],[data-imp],[data-imsv],[data-imk],[data-imns]');if(!t)return;closeModal();
    if(t.dataset.imc){const [s,c]=t.dataset.imc.split('|');setPage('docker');wtOpen(s,'docker',true,{c})}
    else if(t.dataset.imp){const [s,u,n]=t.dataset.imp.split('|');setPage('pm2');wtOpen(s,'pm2',true,{pu:u,pn:n})}
    else if(t.dataset.imsv)wtOpen(t.dataset.imsv,srvPage(t.dataset.imsv));
    else if(t.dataset.imk)wtOpen(t.dataset.imk,'k8s');
    else if(t.dataset.imns){const [cid,ns]=t.dataset.imns.split('|');try{localStorage.setItem('k8ns:'+cid,ns)}catch(_){}wtOpen(cid,'k8s')}}}
