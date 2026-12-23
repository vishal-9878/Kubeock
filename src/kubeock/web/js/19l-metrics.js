// ---------- metrics history + disk forecast ----------
const MX={res:null,sel:null,range:'24h'};
const MXC=[['cpu','CPU',1,'#38bdf8'],['mem','Memory',2,'#a78bfa'],['disk','Disk',3,'#34d399']];
async function openMetrics(server){
  modal(`<div class="form mxm"><h3><span class="bigic" style="width:36px;height:36px;border-radius:11px">${ic('activity',18)}</span> Metrics <span class="dim small" style="font-weight:400">CPU, memory and disk over time · disk forecast</span></h3>
    <div id="mxb"><div class="uisk"><i></i><i></i><i></i><i></i><span class="dim small"><span class="spin"></span> loading…</span></div></div>
    <div class="row" style="gap:8px;margin-top:12px;align-items:center;flex-wrap:wrap"><label class="toggle" style="margin:0"><input type="checkbox" id="mxon"><span></span><div class="small">collect every</div></label><input id="mxev" type="number" min="1" max="60" style="width:60px!important"><span class="small">min</span>
      <span class="small dim grow">sampled over SSH while Kubeock runs, only on servers the dashboard checks · kept 7 days</span>
      <button class="btn ghost" id="mxnow">${ic('restart',14)} Sample now</button><button class="btn ghost" id="mno">Close</button></div></div>`,'xwide');
  $('#mno').onclick=closeModal;
  $('#mxnow').onclick=async()=>{$('#mxnow').disabled=true;try{await api('/api/metrics',{op:'now'})}catch(e){toast(esc(e.message),'bad')}$('#mxnow').disabled=false;MX.sel?mxOne(MX.sel):mxLoad()};
  const sv=async()=>{try{await api('/api/metrics',{op:'cfg',on:$('#mxon').checked,every:+$('#mxev').value||5});toast('Saved','ok',1500)}catch(e){toast(esc(e.message),'bad')}};
  $('#mxon').onchange=sv;$('#mxev').onchange=sv;
  await mxLoad();if(server)mxOne(server)}
async function mxLoad(){try{MX.res=await api('/api/metrics',{op:'summary'})}catch(e){$('#mxb')&&($('#mxb').innerHTML=`<div class="err">${esc(e.message)}</div>`);return}
  if(!$('#mxb'))return;$('#mxon').checked=MX.res.cfg.on;$('#mxev').value=MX.res.cfg.every;MX.sel=null;mxList()}
function mxSpark(pts,i,col){const v=pts.map(p=>p[i]);if(!v.some(x=>x!=null))return '<span class="dim small">—</span>';const w=120,h=26,n=v.length;
  const xy=v.map((y,k)=>y==null?null:`${(k/(Math.max(n-1,1))*w).toFixed(1)},${(h-Math.min(100,y)/100*h).toFixed(1)}`).filter(Boolean).join(' ');
  return `<svg class="mxsp" viewBox="0 0 ${w} ${h}" preserveAspectRatio="none"><polyline points="${xy}" fill="none" stroke="${col}" stroke-width="1.6" vector-effect="non-scaling-stroke"/></svg>`}
const mxFc=s=>s.full_in==null?'<span class="dim small">not growing</span>':`<span class="gst ${s.full_in<3?'bad':s.full_in<14?'warn':'ok'}">full in ~${s.full_in<1?'<1':Math.round(s.full_in)} day${Math.round(s.full_in)===1?'':'s'}</span>`;
function mxList(){const b=$('#mxb'),S=MX.res.servers;
  if(!S.length){b.innerHTML=`<div class="empty ecard"><div class="bigic">${ic('activity',22)}</div><b>No history yet</b><div class="emsg">Kubeock samples your servers every few minutes while it runs. Press <b>Sample now</b> to take the first one — charts fill in over time.</div></div>`;return}
  b.innerHTML=`<div class="fcwrap" style="margin-top:0"><table class="fct mxt"><thead><tr><th>Server</th>${MXC.map(c=>`<th>${c[1]} · 24h</th>`).join('')}<th>Now</th><th>Disk forecast</th></tr></thead><tbody>
    ${S.map(s=>{const l=s.last||[];return `<tr class="click" data-mxs="${esc(s.server)}"><td><b>${esc(s.server)}</b><div class="dim small">${s.points} samples</div></td>
      ${MXC.map(c=>`<td>${mxSpark(s.spark,c[2],c[3])}${c[0]!=='disk'&&s[c[0]+'24']?`<div class="dim small">avg ${s[c[0]+'24'][0]}% · max ${s[c[0]+'24'][1]}%</div>`:''}</td>`).join('')}
      <td class="small mono">${l.length?`${l[1]!=null?Math.round(l[1]):'—'}% · ${l[2]??'—'}% · <b>${l[3]??'—'}%</b>`:'—'}</td><td>${mxFc(s)}${s.slope!=null&&s.slope>0?`<div class="dim small">+${s.slope}%/day</div>`:''}</td></tr>`}).join('')}
    </tbody></table></div><div class="dim small" style="margin-top:6px">CPU · memory · disk. Click a server for the full charts.</div>`;
  b.onclick=e=>{const r=e.target.closest('[data-mxs]');if(r)mxOne(r.dataset.mxs)}}
async function mxOne(sv){MX.sel=sv;const b=$('#mxb');let j;try{j=await api('/api/metrics',{op:'get',server:sv,range:MX.range})}catch(e){b.innerHTML=`<div class="err">${esc(e.message)}</div>`;return}
  if(!$('#mxb'))return;const P=j.points,s=j.summary;
  b.innerHTML=`<div class="row" style="gap:8px;align-items:center;margin-bottom:10px"><button class="btn sm ghost" id="mxback">${ic('back',13)} All servers</button><b>${esc(sv)}</b><span class="grow"></span>
      <nav class="ksub" style="margin:0">${['1h','6h','24h','7d'].map(r=>`<a data-mxr="${r}" class="${MX.range===r?'on':''}">${r}</a>`).join('')}</nav></div>
    ${P.length<2?'<div class="dim" style="padding:20px">Not enough samples in this range yet.</div>':MXC.map(c=>`<section class="mxch"><div class="mxchh"><b style="color:${c[3]}">${c[1]}</b><span class="dim small" data-mxv="${c[0]}"></span>${c[0]==='disk'&&s?`<span class="grow"></span>${mxFc(s)}`:''}</div>${mxChart(P,c[2],c[3],c[0])}</section>`).join('')}`;
  $('#mxback').onclick=()=>{MX.sel=null;mxList()};
  b.querySelectorAll('[data-mxr]').forEach(a=>a.onclick=()=>{MX.range=a.dataset.mxr;mxOne(sv)});
  b.querySelectorAll('.mxsvg').forEach(svg=>{const k=svg.dataset.k,i=MXC.find(c=>c[0]===k)[2],lab=b.querySelector(`[data-mxv="${k}"]`),cur=svg.querySelector('.mxcur');
    const show=p=>{lab.textContent=p?`${new Date(p[0]*1000).toLocaleString([],{weekday:'short',hour:'2-digit',minute:'2-digit'})} · ${p[i]!=null?Math.round(p[i])+'%':'—'}`:''};show(P[P.length-1]);
    svg.onmousemove=e=>{const r=svg.getBoundingClientRect(),x=(e.clientX-r.left)/r.width,t0=P[0][0],t1=P[P.length-1][0],t=t0+x*(t1-t0);
      let best=P[0];for(const p of P)if(Math.abs(p[0]-t)<Math.abs(best[0]-t))best=p;show(best);cur.setAttribute('x1',x*600);cur.setAttribute('x2',x*600);cur.style.opacity=1};
    svg.onmouseleave=()=>{show(P[P.length-1]);cur.style.opacity=0}})}
function mxChart(P,i,col,k){const w=600,h=110,t0=P[0][0],t1=P[P.length-1][0]||t0+1,X=t=>((t-t0)/(t1-t0||1)*w).toFixed(1),Y=v=>(h-Math.min(100,v)/100*h).toFixed(1);
  let d='',seg=false,prev=null;for(const p of P){if(p[i]==null||(prev&&p[0]-prev>1800)){seg=false}if(p[i]!=null){d+=(seg?'L':'M')+X(p[0])+' '+Y(p[i]);seg=true}prev=p[0]}
  const fmt=t=>new Date(t*1000).toLocaleString([],t1-t0>2*86400?{weekday:'short',hour:'2-digit'}:{hour:'2-digit',minute:'2-digit'});
  return `<div class="mxcw"><div class="mxy"><span>100%</span><span>50%</span><span>0%</span></div><svg class="mxsvg" data-k="${k}" viewBox="0 0 ${w} ${h}" preserveAspectRatio="none">
    ${[0,50,100].map(g=>`<line x1="0" x2="${w}" y1="${Y(g)}" y2="${Y(g)}" class="mxg"/>`).join('')}
    <path d="${d}" fill="none" stroke="${col}" stroke-width="1.8" vector-effect="non-scaling-stroke"/>
    <line class="mxcur" x1="0" x2="0" y1="0" y2="${h}" style="opacity:0"/></svg></div>
    <div class="mxx"><span>${esc(fmt(t0))}</span><span>${esc(fmt(t1))}</span></div>`}
