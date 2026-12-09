// ---------- app shell: sidebar, top bar, dashboard ----------
// The sidebar drives the same page switch as before (the hidden #ptabs), plus the dashboard view.
// The dashboard only shows real data: /api/index (servers, containers, PM2), the cluster info the
// Kubernetes page already uses, a small history kept in this browser (sparklines, the CPU chart),
// what you did in Kubeock (activity) and alerts worked out from all of it.
const D={idx:null,me:null,loading:false,t:null,alerts:[]};
$$('#sb .mi,.top .mi').forEach(x=>x.innerHTML=ic(x.dataset.i,x.closest('.top')?17:18));
$$('#sb [data-nav]').forEach(a=>{const l=a.querySelector('.sb-l');if(l&&!a.title)a.title=l.textContent.trim()});   // tooltips when the sidebar is folded to icons

// ---- sidebar ----
function sbSync(){const cur=!EMBED&&WT.cur?null:S.view==='dash'?'dash':S.page;$$('#sbnav [data-nav]').forEach(a=>a.classList.toggle('on',a.dataset.nav===cur))}
function sbMin(on){document.body.classList.toggle('sbmin',on);try{localStorage.setItem('kubeock.sbmin',on?'1':'0')}catch(_){}
  $('#sbmin').innerHTML=ic('side',16)+'<span class="sb-l">Collapse</span>';$('#sbmin').title=on?'Expand the sidebar':'Collapse the sidebar'}
if(!EMBED){
  sbMin((()=>{try{const v=localStorage.getItem('kubeock.sbmin');return v?v==='1':innerWidth<1100}catch(_){return false}})());
  $('#sbmin').onclick=()=>sbMin(!document.body.classList.contains('sbmin'));
  // drag the right edge to resize (200-380 px); drag it narrow to collapse to icons; double-click: default width
  const sbW=w=>{document.documentElement.style.setProperty('--sbw',w+'px');try{localStorage.setItem('kubeock.sbw',w)}catch(_){}};
  {const w=+(()=>{try{return localStorage.getItem('kubeock.sbw')}catch(_){return 0}})();if(w>=200&&w<=380)document.documentElement.style.setProperty('--sbw',w+'px')}
  $('#sbrs').onpointerdown=e=>{e.preventDefault();const rs=e.currentTarget;rs.setPointerCapture(e.pointerId);document.body.classList.add('sbdrag');
    rs.onpointermove=ev=>{const x=ev.clientX;if(x<140){if(!document.body.classList.contains('sbmin'))sbMin(true)}
      else{if(document.body.classList.contains('sbmin'))sbMin(false);sbW(Math.round(Math.max(200,Math.min(380,x))))}};
    rs.onpointerup=rs.onpointercancel=()=>{rs.onpointermove=null;document.body.classList.remove('sbdrag');dispatchEvent(new Event('resize'))}};
  $('#sbrs').ondblclick=()=>{sbMin(false);sbW(248)};
  $('#sb').addEventListener('click',e=>{const a=e.target.closest('[data-nav]');if(!a)return;const n=a.dataset.nav;
    if(n==='dash')return openDash();if(n==='keys')return openKeys();if(n==='activity')return openActivity();if(n==='workflows')return openWorkflows();if(n==='deploy')return openDeploy();if(n==='vault')return openVault();if(n==='cleanup')return openFleetClean();if(n==='logs')return openLogs();if(n==='alerts')return alSettings();if(n==='monitors')return openMonitors();if(n==='security')return openSecurity();if(n==='metrics')return openMetrics();if(n==='backups')return openBackups();if(n==='map')return openMap();if(n==='traffic')return openTrafficMap();if(n==='assistant')return openAssistant();if(n==='kubeconfig')return openKubeconfig();if(n==='new')return openWhatsNew(WHATSNEW.slice(0,4),true);
    if(!EMBED&&WT.cur)wtShow(null);const t=document.querySelector(`#ptabs [data-pg="${n}"]`);if(t)t.click()});
  $('#logo').onclick=()=>openDash();
  $('#sbme').onclick=openSettings;
  $('#topbell').onclick=e=>{e.stopPropagation();bellOpen()};
  $('#toptheme').onclick=async()=>{const cur=document.documentElement.dataset.theme,light=/light/.test(cur)||cur==='system'&&matchMedia('(prefers-color-scheme: light)').matches;
    const nt=light?'dark':'light';applyLook(nt);themeIcon();try{await api('/api/settings',{set:{theme:nt}})}catch(_){}};
  $('#topfull').onclick=()=>{try{document.fullscreenElement?document.exitFullscreen():document.documentElement.requestFullscreen()}catch(_){}};
  api('/api/settings',{}).then(j=>{D.me=j;$('#sbname').textContent=j.user||'You';$('#sbhost').textContent=(j.host||'')+' · v'+(j.version||'');$('#sbav').textContent=initials(j.user||'?');
    $('#sbav').style.setProperty('--av',avColor(j.user||'x'))}).catch(()=>{});
}
function themeIcon(){const t=document.documentElement.dataset.theme;$('#toptheme').innerHTML=ic(/light/.test(t)?'moon':'sun',17)}
themeIcon();
// keep the sidebar in step with every page / view change
{const sv=setView;setView=v=>{sv(v);$('#dash').classList.toggle('hidden',v!=='dash');sbSync();if(!EMBED)try{localStorage.setItem('kubeock.view',v==='dash'?'dash':'page')}catch(_){}};
 const rp=renderPTabs;renderPTabs=()=>{rp();sbSync()};
 const ws=wtShow;wtShow=id=>{ws(id);sbSync()}}

// ---- activity: what you did in Kubeock (successful actions), kept in this browser ----
const ACT=(()=>{try{return JSON.parse(localStorage.getItem('kubeock.activity')||'[]')}catch(_){return[]}})();
{const t0=toast;toast=(msg,type,...r)=>{if(type==='ok'&&!EMBED){const txt=String(msg).replace(/<[^>]+>/g,'').replace(/&[a-z]+;/g,' ').trim();
    if(txt){ACT.unshift({t:Date.now(),m:txt});ACT.length=Math.min(ACT.length,60);try{localStorage.setItem('kubeock.activity',JSON.stringify(ACT))}catch(_){}}}
  if(EMBED){try{parent.toastLog&&type==='ok'&&parent.toastLog(msg)}catch(_){}}
  return t0(msg,type,...r)}}
window.toastLog=m=>{const txt=String(m).replace(/<[^>]+>/g,'').trim();if(txt){ACT.unshift({t:Date.now(),m:txt});ACT.length=Math.min(ACT.length,60);try{localStorage.setItem('kubeock.activity',JSON.stringify(ACT))}catch(_){}}};

// ---- history for sparklines / the CPU chart ----
const DH=(()=>{try{return JSON.parse(localStorage.getItem('kubeock.dhist')||'[]')}catch(_){return[]}})();
function dhPush(x){const last=DH[DH.length-1];if(last&&Date.now()-last.t<30000)DH[DH.length-1]={...x,t:last.t};else DH.push({...x,t:Date.now()});
  while(DH.length>240||(DH.length&&Date.now()-DH[0].t>6*3600e3))DH.shift();try{localStorage.setItem('kubeock.dhist',JSON.stringify(DH))}catch(_){}}
const ago=t=>{const s=Math.max(1,Math.round((Date.now()-t)/1000));return s<60?s+'s ago':s<3600?Math.round(s/60)+'m ago':s<86400?Math.round(s/3600)+'h ago':Math.round(s/86400)+'d ago'};
let SPK=0;
function spark(vals,col){vals=vals.filter(v=>v!=null);if(vals.length<2)vals=[vals[0]||0,vals[0]||0];const W=120,H=38,mx=Math.max(...vals),mn=Math.min(...vals),r=mx-mn||1;
  const pts=vals.map((v,i)=>[i/(vals.length-1)*W,H-4-(v-mn)/r*(H-10)]),d=pts.map((p,i)=>(i?'L':'M')+p[0].toFixed(1)+' '+p[1].toFixed(1)).join(' '),id='sg'+(SPK++);
  return `<svg class="spark" viewBox="0 0 ${W} ${H}" preserveAspectRatio="none"><defs><linearGradient id="${id}" x1="0" y1="0" x2="0" y2="1"><stop offset="0" stop-color="${col}" stop-opacity=".35"/><stop offset="1" stop-color="${col}" stop-opacity="0"/></linearGradient></defs><path d="${d} L${W} ${H} L0 ${H} Z" fill="url(#${id})"/><path d="${d}" fill="none" stroke="${col}" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"/></svg>`}
function dRing(p,label,col,sub){const v=p==null?null:clamp(p),R=34,C=2*Math.PI*R;
  return `<div class="dring" title="${label}${v==null?'':' '+v+'%'}"><svg viewBox="0 0 80 80"><circle cx="40" cy="40" r="${R}" class="rt"/><circle cx="40" cy="40" r="${R}" class="rv" style="stroke:${col};stroke-dasharray:${C};stroke-dashoffset:${v==null?C:C*(1-v/100)}"/></svg>
    <div class="drv"><b>${v==null?'—':v}<small>${v==null?'':'%'}</small></b><span>${label}</span></div>${sub?`<em>${sub}</em>`:''}</div>`}
function chart(){const pts=DH.filter(x=>Date.now()-x.t<3600e3&&(x.cpu!=null||x.mem!=null)).sort((a,b)=>a.t-b.t);const W=520,H=150;
  if(pts.length<2)return `<div class="dchart empty"><span>${ic('activity',16)} The chart fills in while Kubeock stays open (one point every 30 s).</span></div>`;
  const t0=pts[0].t,t1=pts[pts.length-1].t,span=t1-t0||1,X=t=>(t-t0)/span*W,Y=v=>H-8-clamp(v)/100*(H-16);
  const line=k=>pts.filter(p=>p[k]!=null).map((p,i)=>(i?'L':'M')+X(p.t).toFixed(1)+' '+Y(p[k]).toFixed(1)).join(' ');
  const area=k=>{const l=line(k);return l?`${l} L${X(t1).toFixed(1)} ${H} L0 ${H} Z`:''};
  const tick=[0,.25,.5,.75,1].map(f=>{const t=new Date(t0+span*f);return `<text x="${(f*W).toFixed(0)}" y="${H+16}" text-anchor="${f===0?'start':f===1?'end':'middle'}">${t.toTimeString().slice(0,5)}</text>`}).join('');
  const grid=[25,50,75].map(v=>`<line x1="0" x2="${W}" y1="${Y(v)}" y2="${Y(v)}"/>`).join('');
  return `<div class="dchart"><svg viewBox="0 0 ${W} ${H+20}" preserveAspectRatio="none"><defs><linearGradient id="dcg1" x1="0" y1="0" x2="0" y2="1"><stop offset="0" stop-color="#1ea7ff" stop-opacity=".35"/><stop offset="1" stop-color="#1ea7ff" stop-opacity="0"/></linearGradient>
    <linearGradient id="dcg2" x1="0" y1="0" x2="0" y2="1"><stop offset="0" stop-color="#8b5cf6" stop-opacity=".25"/><stop offset="1" stop-color="#8b5cf6" stop-opacity="0"/></linearGradient></defs>
    <g class="dgrid">${grid}</g><path d="${area('mem')}" fill="url(#dcg2)"/><path d="${line('mem')}" class="dl" stroke="#8b5cf6"/><path d="${area('cpu')}" fill="url(#dcg1)"/><path d="${line('cpu')}" class="dl" stroke="#1ea7ff"/><g class="dtick">${tick}</g></svg></div>`}

// ---- the numbers ----
const dWatch=()=>{try{const w=JSON.parse(localStorage.getItem('kubeock.watch')||'[]');return Array.isArray(w)?w:[]}catch(_){return []}};
function dWatchSet(w){try{localStorage.setItem('kubeock.watch',JSON.stringify(w))}catch(_){}}
// numbers of a set of servers from the last check (dashboard): online, CPU/RAM averages, fullest disk, containers, PM2
function dStats(names){const j=D.idx||{servers:[],containers:[],pm2:[]},set=new Set(names),ss=j.servers.filter(s=>set.has(s.name));
  const up=ss.filter(s=>!OFF.includes(s.state)&&s.state!=='unknown'),off=ss.filter(s=>OFF.includes(s.state));
  const avg=f=>{const v=up.map(s=>f(s.m||{})).filter(x=>x!=null);return v.length?v.reduce((a,b)=>a+b,0)/v.length:null};
  const disk=up.map(s=>[s,(s.m||{}).disk]).filter(x=>x[1]!=null).sort((a,b)=>b[1]-a[1])[0]||null;
  const hot=up.map(s=>[s,cpuPct(s.m)]).filter(x=>x[1]!=null).sort((a,b)=>b[1]-a[1])[0]||null;
  const cs=(j.containers||[]).filter(c=>set.has(c.server));let run=cs.filter(c=>c.running).length,tot=cs.length;
  if(!tot)for(const s of up){const m=s.m||{};if(m.all!=null){run+=m.run||0;tot+=m.all}}
  const pm=(j.pm2||[]).filter(x=>set.has(x.server));
  return {ss,n:names.length,up:up.length,off:off.length,unk:ss.length-up.length-off.length,cpu:avg(m=>cpuPct(m)),mem:avg(m=>m.mem),disk,hot,run,tot,
    pon:pm.filter(x=>x.status==='online').length,ptot:pm.length,perr:pm.filter(x=>/err/.test(x.status||'')).length}}
function dGroups(){const L=D.lay;if(!L||!L.groups||!L.groups.length)return'';const top=L.groups.filter(g=>!g.parent);if(!top.length)return'';
  let open=true;try{open=localStorage.getItem('kubeock.dgover')!=='0'}catch(_){}
  const rows=top.map(g=>[g,dStats(gAll(L,g))]);
  return `<details class="dc dgov" ${open?'open':''}><summary class="dch"><h3>${ic('chev',14)} ${ic('box',16)} Docker group overview <span class="gcount">${top.length}</span></h3><span class="dim small">combined numbers from the last check</span><a data-go="docker">Open ${ic('arrowr',13)}</a></summary>
   <div class="gotab"><table><thead><tr><th>Group</th><th>Online</th><th>Avg CPU</th><th>Avg RAM</th><th>Fullest disk</th><th>Containers running</th><th>Busiest</th></tr></thead><tbody>
   ${rows.map(([g,x])=>`<tr data-dgrp="${esc(g.name)}" title="Open ${esc(g.name)}"><td><span class="godot" style="background:${g.color?TAGC[g.color]:avColor(g.name)}"></span><b>${esc(g.name)}</b></td>
     <td><b style="color:${x.off?'var(--bad)':x.up?'var(--ok)':'var(--dim)'}">${x.up}</b><span class="dim"> / ${x.n}</span>${x.off?` <span class="gst bad">${x.off} off</span>`:''}${x.unk&&!x.up?` <span class="dim small">not checked</span>`:''}</td>
     <td>${gBar(x.cpu)}</td><td>${gBar(x.mem)}</td><td>${x.disk?gBar(x.disk[1]):'<span class="dim">—</span>'}</td>
     <td>${x.tot?`<b>${x.run}</b><span class="dim"> / ${x.tot}</span>${x.tot-x.run?` <span style="color:var(--warn)">· ${x.tot-x.run} stopped</span>`:''}`:'<span class="dim">—</span>'}</td>
     <td>${x.hot?`<span class="dim">${esc(x.hot[0].name)}</span> ${Math.round(clamp(x.hot[1]))}%`:'<span class="dim">—</span>'}</td></tr>`).join('')}</tbody></table></div></details>`}
function dWatched(){const w=dWatch(),j=D.idx||{servers:[]},by=Object.fromEntries(j.servers.map(s=>[s.name,s]));
  const head=`<div class="dch"><h3>${ic('activity',16)} Watched servers ${w.length?`<span class="gcount">${w.length}</span>`:''}</h3><a data-wpick>${ic('edit',13)} ${w.length?'Change':'Choose servers'}</a></div>`;
  if(!w.length)return `<div class="dc dwatch">${head}<div class="dempty">${ic('activity',22)}<br><b>Keep an eye on the servers that matter</b><br>Pick a few servers — they are checked every minute while the dashboard is open, even when the status check is off.<br><button class="btn primary sm" data-wpick style="margin-top:12px">${ic('plus',13)} Choose servers</button></div></div>`;
  const rows=w.map(n=>{const s=by[n];if(!s)return `<tr class="dwgone"><td colspan="6"><span class="ddot dim"></span> <b>${esc(n)}</b> <span class="dim small">— not in Kubeock any more</span></td><td class="dwa"><button class="icon-btn sm" data-wdel="${esc(n)}" title="Stop watching">${ic('x',13)}</button></td></tr>`;
    const x=dStats([n]),st=OFF.includes(s.state)?'bad':s.state==='unknown'?'dim':s.state==='need_password'?'warn':'ok',m=s.m||{};
    return `<tr data-wsrv="${esc(n)}" title="Open ${esc(n)}"><td><span class="ddot ${st}"></span> <b title="${esc(String(s.host||''))}">${esc(n)}</b>${st==='bad'?` <span class="gst bad">${esc(s.state==='no_access'?'no access':s.state)}</span>`:st==='dim'?' <span class="dim small">checking…</span>':''}</td>
      <td>${gBar(cpuPct(m))}</td><td>${gBar(m.mem)}</td><td>${gBar(m.disk)}</td>
      <td>${x.tot?`<b>${x.run}</b><span class="dim"> / ${x.tot}</span>${x.tot-x.run?` <span style="color:var(--warn)">· ${x.tot-x.run} stopped</span>`:''}`:'<span class="dim">—</span>'}</td>
      <td>${x.ptot?`<b>${x.pon}</b><span class="dim"> / ${x.ptot}</span>${x.perr?` <span class="gst bad">${x.perr} errored</span>`:''}`:'<span class="dim">—</span>'}</td>
      <td class="dwa"><button class="icon-btn sm" data-term="${esc(n)}" title="Open a terminal">${ic('term',14)}</button><button class="icon-btn sm" data-wdel="${esc(n)}" title="Stop watching">${ic('x',13)}</button></td></tr>`}).join('');
  return `<div class="dc dwatch">${head}<div class="gotab"><table><thead><tr><th>Server</th><th>CPU</th><th>RAM</th><th>Disk</th><th>Containers</th><th>PM2</th><th></th></tr></thead><tbody>${rows}</tbody></table></div></div>`}
function dWatchPick(){const j=D.idx||{servers:[],pages:{docker:[],pm2:[]}},all=[...new Set([...(j.pages.docker||[]),...(j.pages.pm2||[])])].sort(byName),cur=new Set(dWatch());
  const by=Object.fromEntries(j.servers.map(s=>[s.name,s]));
  modal(`<div class="form"><h3>${ic('activity',18)} Watched servers</h3><p class="dim small" style="margin-top:-6px">Shown on the dashboard and checked every minute while it is open.</p>
    <div class="search" style="margin:8px 0"><span>${ic('search',14)}</span><input id="dwq" placeholder="Filter servers…" autocomplete="off"></div>
    <div class="dwpl" id="dwpl">${all.map(n=>`<label class="dwpi" data-n="${esc(n.toLowerCase()+' '+String((by[n]||{}).host||'').toLowerCase())}"><input type="checkbox" value="${esc(n)}" ${cur.has(n)?'checked':''}><b>${esc(n)}</b><small class="dim mono">${esc(String((by[n]||{}).host||'').split('@').pop())}</small><span class="dim small">${(j.pages.pm2||[]).includes(n)?'PM2':'Docker'}</span></label>`).join('')||'<div class="dim">No servers yet.</div>'}</div>
    <div class="row" style="gap:8px;margin-top:14px;align-items:center"><span class="dim small" id="dwn"></span><span class="grow"></span><button class="btn ghost" id="dwc">Cancel</button><button class="btn primary" id="dws">${ic('check',14)} Save</button></div></div>`);
  const cnt=()=>{$('#dwn').textContent=$$('#dwpl input:checked').length+' selected'};cnt();
  $('#dwpl').onchange=cnt;$('#dwc').onclick=closeModal;
  $('#dwq').oninput=e=>{const q=e.target.value.toLowerCase().trim();$$('#dwpl .dwpi').forEach(l=>l.style.display=!q||l.dataset.n.includes(q)?'':'none')};
  $('#dws').onclick=()=>{const keep=dWatch().filter(n=>!all.includes(n)),w=[...keep,...$$('#dwpl input:checked').map(i=>i.value)];dWatchSet(w);closeModal();D.html='';renderDash();dashLoad(true)}}
// disk forecast: from the metrics history (a straight line through the last 3 days, after the last cleanup)
function dFcSpark(t,col){if(!t||t.length<2)return '<span class="dim small">—</span>';const w=140,h=30,t0=t[0][0],t1=t[t.length-1][0]||t0+1,lo=Math.max(0,Math.min(...t.map(p=>p[1]))-5),hi=Math.min(100,Math.max(...t.map(p=>p[1]))+5),r=Math.max(hi-lo,1);
  const xy=t.map(p=>`${((p[0]-t0)/Math.max(t1-t0,1)*w).toFixed(1)},${(h-(p[1]-lo)/r*h).toFixed(1)}`).join(' ');
  return `<svg class="dfsp" viewBox="0 0 ${w} ${h}" preserveAspectRatio="none"><polygon points="0,${h} ${xy} ${w},${h}" fill="${col}" opacity=".12"/><polyline points="${xy}" fill="none" stroke="${col}" stroke-width="1.6" vector-effect="non-scaling-stroke"/></svg>`}
function dForecast(){const M=D.met,head=(sub)=>`<div class="dch"><h3>${ic('disk',16)} Disk forecast</h3><span class="dim small">${sub}</span><a data-mxall>History ${ic('arrowr',13)}</a></div>`;
  if(!M)return '';
  if(!M.cfg.on)return `<div class="dc dfc">${head('')}<div class="dempty">Metrics collection is off, so there is no disk history to forecast from.<br><a data-mxall>Turn it on in Metrics history ${ic('arrowr',12)}</a></div></div>`;
  const S=M.servers.filter(s=>s.last);
  if(!S.length)return `<div class="dc dfc">${head('')}<div class="dempty">${ic('disk',22)}<br><b>No disk history yet</b><br>Kubeock records disk use every ${M.cfg.every} min on the servers it checks (and your watched servers). A forecast needs about 6 hours of samples.</div></div>`;
  const grow=S.filter(s=>s.full_in!=null).sort((a,b)=>a.full_in-b.full_in),full=S.filter(s=>s.full_in==null&&(s.last[3]??0)>=85).sort((a,b)=>b.last[3]-a.last[3]);
  const young=S.filter(s=>s.full_in==null&&s.slope==null).length,rows=[...grow,...full].slice(0,6);
  const day=t=>new Date(t*1000).toLocaleDateString([],{weekday:'short',day:'numeric',month:'short'});
  const sub=`${S.length} server${S.length==1?'':'s'} tracked · last 3 days`;
  if(!rows.length)return `<div class="dc dfc">${head(sub)}<div class="dfok">${ic('check',18)}<div><b>No disk is filling up</b><span class="dim small">Disk use is flat or going down on every tracked server${young?` · ${young} still collecting (needs ~6 h)`:''}.</span></div></div></div>`;
  return `<div class="dc dfc">${head(sub)}<div class="gotab"><table><thead><tr><th>Server</th><th>Disk now</th><th>Last 3 days</th><th>Growing</th><th>Full</th></tr></thead><tbody>
   ${rows.map(s=>{const d=s.last[3],lv=s.full_in!=null?(s.full_in<3?'bad':s.full_in<14?'warn':'ok'):d>=95?'bad':'warn',col=lv==='bad'?'#f43f5e':lv==='warn'?'#f59e0b':'#22e3a1';
     return `<tr data-mxs="${esc(s.server)}" title="Disk history of ${esc(s.server)}"><td><b>${esc(s.server)}</b></td><td>${gBar(d)}</td><td>${dFcSpark(s.dtrend,col)}</td>
      <td>${s.slope!=null&&s.slope>0?`<b>+${s.slope}%</b><span class="dim"> / day</span>`:'<span class="dim">flat</span>'}</td>
      <td>${s.full_in!=null?`<span class="gst ${lv}">in ~${s.full_in<1?'<1':Math.round(s.full_in)} day${Math.round(s.full_in)===1?'':'s'}</span> <span class="dim small">${s.full_in<60?day(s.full_at):''}</span>`:`<span class="gst ${lv}">${d>=95?'almost full':'high, not growing'}</span>`}</td></tr>`}).join('')}
   </tbody></table></div>${grow.length+full.length>rows.length?`<div class="dfoot">${grow.length+full.length-rows.length} more in <a data-mxall>Metrics history</a></div>`:''}</div>`}
document.addEventListener('toggle',e=>{const d=e.target;if(d.classList&&d.classList.contains('dgov'))try{localStorage.setItem('kubeock.dgover',d.open?'1':'0')}catch(_){}},true);
function dashData(){const j=D.idx||{servers:[],containers:[],pm2:[],pages:{docker:[],pm2:[]}};
  const onPage=new Set([...(j.pages.docker||[]),...(j.pages.pm2||[])]),sv=j.servers.filter(s=>onPage.has(s.name));
  const on=sv.filter(s=>!OFF.includes(s.state)&&s.state!=='unknown'),off=sv.filter(s=>OFF.includes(s.state)),unk=sv.filter(s=>s.state==='unknown');
  const avg=k=>{const v=on.map(s=>k==='cpu'?cpuPct(s.m):(s.m||{})[k]).filter(x=>x!=null);return v.length?v.reduce((a,b)=>a+b,0)/v.length:null};
  const cs=j.containers||[],cr=cs.filter(c=>c.running).length,pm=j.pm2||[],pon=pm.filter(p=>p.status==='online').length,perr=pm.filter(p=>/err/.test(p.status||'')).length;
  const kc=K.clusters.filter(c=>!c.hidden),ks=kc.map(c=>kState(K.info[c.id])),kok=ks.filter(s=>s==='ok').length,kwarn=ks.filter(s=>s==='warn'||s==='lock').length,kbad=ks.filter(s=>s==='bad').length,kwait=ks.filter(s=>s==='wait').length;
  const nodes=kc.reduce((a,c)=>{const i=K.info[c.id];if(i&&i.nodes){a[0]+=i.ready;a[1]+=i.nodes}return a},[0,0]);
  return {sv,on,off,unk,cpu:avg('cpu'),mem:avg('mem'),disk:avg('disk'),cs,cr,pm,pon,perr,kc,kok,kwarn,kbad,kwait,nodes}}
// smart alerts: thresholds and desktop notifications (this computer only)
const ALDEF={cpu:90,mem:90,disk:80,diskBad:90,ctr:true,pod:true,notify:false,every:5};
function alCfg(){try{return {...ALDEF,...JSON.parse(localStorage.getItem('kubeock.alerts')||'{}')}}catch(_){return {...ALDEF}}}
// "Exited (137) 12 minutes ago" -> crashed recently (non-zero exit within a day); "Restarting" -> crash loop; "(unhealthy)"
function ctrAlert(c){const st=c.status||'';if(/^k8s_/.test(c.name))return null;   // kubelet's own containers on a Kubernetes node come and go by design
  if(/^Restarting/i.test(st))return ['bad','restarting again and again'];if(/\(unhealthy\)/i.test(st))return ['warn','health check failing'];
  const m=st.match(/^Exited \((\d+)\) (.+) ago/i);if(!m||m[1]==='0')return null;
  const recent=/second|minute|hour/i.test(m[2])&&!/(\d+) hours/.test(m[2])||/(\d+) hours/.test(m[2])&&+m[2].match(/(\d+) hours/)[1]<24||/About an hour/i.test(m[2]);
  return recent?['bad',`exited with code ${m[1]} ${m[2]} ago`]:null}
function dashAlerts(x){const A=[],add=(lv,t,s,go)=>A.push({lv,t,s,go}),C=alCfg();
  x.off.forEach(s=>add('bad',`${s.name} is offline`,s.error||'not reachable',{srv:s.name}));
  x.on.forEach(s=>{const m=s.m||{},c=cpuPct(m);if(m.disk>=C.diskBad)add('bad',`Disk ${clamp(m.disk)}% full`,s.name,{srv:s.name});else if(m.disk>=C.disk)add('warn',`Disk ${clamp(m.disk)}% full`,s.name,{srv:s.name});
    if(c!=null&&c>=C.cpu)add('warn',`High CPU (${clamp(c)}%)`,s.name,{srv:s.name});if(m.mem>=C.mem)add(m.mem>=97?'bad':'warn',`${m.mem>=97?'Memory critical':'High memory'} (${clamp(m.mem)}%)`,s.name,{srv:s.name});
    if(s.state==='need_password')add('warn','sudo password needed',s.name,{srv:s.name})});
  x.kc.forEach(c=>{const i=K.info[c.id];if(!i)return;if(i.error)add('bad',`${kShort(c.name)}: ${kWhy(i.error)}`,'Kubernetes cluster',{k8s:c.id});
    else if(i.nodes&&i.ready<i.nodes)add('warn',`${kShort(c.name)}: ${i.nodes-i.ready} node${i.nodes-i.ready==1?'':'s'} not ready`,'Kubernetes cluster',{k8s:c.id});
    if(C.pod&&i.pods&&!i.error){if(i.pods.failed)add('bad',`${kShort(c.name)}: ${i.pods.failed} pod${i.pods.failed==1?'':'s'} failed`,'Kubernetes cluster',{k8s:c.id});
      if(i.pods.pending)add('warn',`${kShort(c.name)}: ${i.pods.pending} pod${i.pods.pending==1?'':'s'} pending`,'Kubernetes cluster',{k8s:c.id})}});
  if(C.ctr)x.cs.forEach(c=>{const a=ctrAlert(c);if(a)add(a[0],`Container ${c.name}: ${a[1]}`,c.server,{srv:c.server})});
  x.pm.filter(p=>/err/.test(p.status||'')).forEach(p=>add('bad',`PM2 ${p.name} errored`,`${p.server} · ${p.user}`,{srv:p.server,pm2:1}));
  alMonAlerts().forEach(a=>A.push(a));
  const lv={bad:0,warn:1,info:2};return A.filter(a=>!(a.go&&alInMaint(a.go.srv))).sort((a,b)=>lv[a.lv]-lv[b.lv])}

// ---- render ----
const hello=()=>{const h=new Date().getHours();return h<5?'Good night':h<12?'Good morning':h<17?'Good afternoon':'Good evening'};
function renderDash(){const x0=dashData();D.alerts=dashAlerts(x0);bell(D.alerts);bellList();const el=$('#dash');if(!el||S.view!=='dash')return;SPK=0;const x=x0,A=D.alerts;
  if(D.idx&&!x.sv.length&&!x.kc.length){el.innerHTML=welcomeHTML();return}
  const hist=k=>DH.slice(-40).map(h=>h[k]),first=k=>{const o=DH.find(h=>Date.now()-h.t<3600e3);return o?o[k]:null};
  const delta=(k,cur)=>{const f=first(k);if(f==null||cur==null||f===cur)return '';const d=cur-f;return `<span class="dd ${d>0?'up':'down'}">${d>0?'↑':'↓'} ${Math.abs(d)}</span>`};
  const kpi=(go,icn,cls,label,val,tot,k,extra)=>`<div class="dkpi ${cls}" data-go="${go}"><span class="dki">${icn}</span><div class="dkt"><span>${label}</span><b>${val}${tot!=null?`<small> / ${tot}</small>`:''}</b>${extra||delta(k,val)}</div>${spark(hist(k),`var(--dkc)`)}</div>`;
  const bad=A.filter(a=>a.lv==='bad').length,warn=A.length-bad;
  const status=!D.idx?`<span class="dstat wait"><span class="spin"></span> Loading…</span>`:bad?`<span class="dstat bad"><i></i> ${bad} problem${bad==1?'':'s'}${warn?` · ${warn} warning${warn==1?'':'s'}`:''}</span>`:warn?`<span class="dstat warn"><i></i> ${warn} warning${warn==1?'':'s'}</span>`:`<span class="dstat ok"><i></i> All systems operational</span>`;
  const top=x.on.slice().sort((a,b)=>(cpuPct(b.m)||0)-(cpuPct(a.m)||0)).slice(0,6);
  const srvRows=top.length?top.map(s=>{const c=cpuPct(s.m);return `<div class="drow" data-srv="${esc(s.name)}"><span class="ddot ok"></span><div class="drt"><b>${esc(s.name)}</b><small>${esc(String(s.host||'').split('@').pop())}</small></div>
      <span class="dchip" style="--c:${pcol(c||0)}" title="CPU">${c==null?'—':clamp(c)+'%'}</span><button class="icon-btn sm" data-term="${esc(s.name)}" title="Open a terminal">${ic('term',14)}</button></div>`}).join('')
    :`<div class="dempty">${x.unk.length?`${x.unk.length} server${x.unk.length==1?'':'s'} not checked yet.<br><button class="btn sm" data-chk style="margin-top:10px">${ic('restart',13)} Check all now</button>`:'No servers online.'}</div>`;
  const actRows=ACT.length?ACT.slice(0,6).map(a=>`<div class="drow dact"><span class="dai">${ic('check',13)}</span><div class="drt"><b>${esc(a.m)}</b></div><small class="dago">${ago(a.t)}</small></div>`).join('')
    :`<div class="dempty">${ic('activity',18)}<br>What you do in Kubeock — restarts, deploys, edits — shows up here.</div>`;
  const alRows=A.length?A.slice(0,6).map((a,i)=>`<div class="drow al ${a.lv}" data-al="${i}"><span class="dali">${ic(a.lv==='bad'?'alert':'info',14)}</span><div class="drt"><b>${esc(a.t)}</b><small>${esc(a.s)}</small></div></div>`).join('')+(A.length>6?`<div class="dmore">+ ${A.length-6} more</div>`:'')
    :`<div class="dempty ok">${ic('check',20)}<br><b>No alerts</b><br>Every checked server and cluster looks fine.</div>`;
  const kpct=x.kc.length?Math.round(x.kok/Math.max(1,x.kc.length-x.kwait)*100):null;
  const kRows=x.kc.slice().sort((a,b)=>{const o={bad:0,warn:1,lock:1,wait:2,ok:3};return o[kState(K.info[a.id])]-o[kState(K.info[b.id])]}).slice(0,5).map(c=>{const st=kState(K.info[c.id]),i=K.info[c.id]||{};
      return `<div class="drow" data-k8s="${esc(c.id)}"><span class="ddot ${st==='lock'?'warn':st}"></span><div class="drt"><b>${esc(kShort(c.name))}</b><small>${st==='ok'||st==='warn'&&!i.error?esc(kVer(i.version)||'')+(i.nodes?` · ${i.ready}/${i.nodes} nodes`:i.limited?' · limited access':''):st==='wait'?'checking…':esc(kWhy(i.error))}</small></div></div>`}).join('');
  const dkAtt=dkAttention(x.cs),pmAtt=pmAttention(x.pm);D.att={dk:dkAtt,pm:pmAtt};
  const attList=(L,kind,okTxt,more)=>L.length?`<div class="datt">${L.slice(0,5).map((a,i)=>`<div class="drow datr" data-att="${kind}:${i}" title="Open ${esc(a.name)}"><span class="ddot ${a.lv}"></span>
      <div class="drt"><b>${esc(a.name)}</b><small><span class="dats ${a.lv}">${esc(a.why)}</span> · ${esc(a.server)}${a.user?' · '+esc(a.user):''}</small></div>
      <button class="icon-btn sm" data-attdo="${kind}:${i}" title="${a.act==='start'?'Start':'Restart'} ${esc(a.name)}">${ic(a.act==='start'?'play':'restart',14)}</button></div>`).join('')}
      ${L.length>5?`<a class="dmore" data-go="${more}">+ ${L.length-5} more — open ${more==='docker'?'Docker':'PM2'} ${ic('arrowr',12)}</a>`:''}</div>`
    :`<div class="dempty ok">${ic('check',20)}<br><b>${okTxt}</b></div>`;
  const html=`<div class="dwrap ${D.shown?'':'first'}">
  <div class="dhead"><div><h1>${hello()}${D.me&&D.me.user?', '+esc(D.me.user.split(' ')[0]):''}</h1><p>Your infrastructure at a glance — ${x.sv.length} server${x.sv.length==1?'':'s'}, ${x.kc.length} cluster${x.kc.length==1?'':'s'}.</p></div>
    <div class="dhr">${status}<span class="dupd">${D.t?'Updated '+D.t.toLocaleTimeString([], {hour:'2-digit',minute:'2-digit'}):''}</span><button class="icon-btn" id="drel" title="Check again">${ic('restart',16)}</button></div></div>
  <div class="dkpis">
    ${kpi('docker',ic('server',22),'k-srv','Servers online',x.on.length,x.sv.length,'so',x.off.length?`<span class="dd down">${x.off.length} offline</span>`:x.unk.length&&!x.on.length?`<span class="dd">${x.unk.length} not checked</span>`:'')}
    ${kpi('docker',ic('box',22),'k-dock','Containers running',x.cr,x.cs.length,'cr',x.cs.length-x.cr?`<span class="dd">${x.cs.length-x.cr} stopped</span>`:'')}
    ${kpi('k8s',ic('k8s',22),'k-k8s','Kubernetes clusters',x.kok,x.kc.length,'ko',x.kwait?`<span class="dd"><span class="spin"></span> checking</span>`:x.kbad?`<span class="dd down">${x.kbad} unreachable</span>`:x.kc.length?`<span class="dd up">${x.kwarn?x.kwarn+' limited':'all healthy'}</span>`:'')}
    ${kpi('pm2',ic('bolt',22),'k-pm2','PM2 processes online',x.pon,x.pm.length,'po',x.perr?`<span class="dd down">${x.perr} errored</span>`:'')}
  </div>
  <div class="drow2">
    <div class="dc dover"><div class="dch"><h3>System overview</h3><span class="dleg"><i style="--c:#1ea7ff"></i>CPU <i style="--c:#8b5cf6"></i>Memory</span></div>
      ${x.on.length?`<div class="dovb">${chart()}<div class="drings">${dRing(x.cpu,'CPU','#1ea7ff','average')}${dRing(x.mem,'RAM','#8b5cf6','average')}${dRing(x.disk,'Disk','#22e3a1','average')}</div></div>
      <div class="dfoot">Averages over ${x.on.length} online server${x.on.length==1?'':'s'}</div>`
      :`<div class="dempty dnometric">${ic('activity',22)}<b>No live metrics yet</b><span>${x.unk.length?`${x.unk.length} server${x.unk.length==1?' is':'s are'} not checked — the status check is off, so servers connect only when you open them.`:x.sv.length?'None of your servers answered.':'Add a server to see CPU, memory and disk here.'}</span>
        ${x.unk.length?`<div class="eacts" style="margin-top:12px"><button class="btn primary sm" data-chk>${ic('restart',13)} Check all now</button><button class="btn ghost sm" data-hcon>Turn on status check</button></div>`:''}</div>`}</div>
    <div class="dc"><div class="dch"><h3>Servers</h3><a data-go="docker">View all ${ic('arrowr',13)}</a></div>${srvRows}</div>
    <div class="dc"><div class="dch"><h3>Recent activity</h3>${ACT.length?'<a data-act="clear">Clear</a>':''}</div>${actRows}</div>
    <div class="dc" id="dalerts"><div class="dch"><h3>Alerts ${A.length?`<span class="dcount ${bad?'bad':'warn'}">${A.length}</span>`:''}</h3></div>${alRows}</div>
  </div>
  ${dGroups()}
  <div class="drow3">
    ${dWatched()}
    <div class="dc"><div class="dch"><h3>${ic('k8s',16)} Kubernetes health</h3><a data-go="k8s">Open ${ic('arrowr',13)}</a></div>
      ${x.kc.length?`<div class="dkh">${dRing(kpct,'healthy','#22e3a1')}<div class="dstats sm"><div class="ok"><b>${x.kok}</b><span>healthy</span></div><div class="warn"><b>${x.kwarn}</b><span>limited</span></div><div class="bad"><b>${x.kbad}</b><span>unreachable</span></div><div><b>${x.nodes[1]?x.nodes[0]+'/'+x.nodes[1]:'—'}</b><span>nodes ready</span></div></div></div>${kRows}`
        :`<div class="dempty">No clusters in your kubeconfig.<br><a data-go="k8s">Add one from a server ${ic('arrowr',12)}</a></div>`}</div>
  </div>
  ${dForecast()}</div>`;
  if(html===D.html&&el.firstElementChild)return;      // same data: leave the page alone (no flicker)
  const sy=el.scrollTop;el.innerHTML=html;el.scrollTop=sy;D.html=html;D.shown=true;
  $('#drel').onclick=()=>dashLoad(true);
  el.querySelectorAll('[data-chk]').forEach(b=>b.onclick=()=>busy(b,dashCheckAll));
  el.querySelectorAll('[data-hcon]').forEach(b=>b.onclick=()=>openSettings().then(()=>{const c=[...document.querySelectorAll('.snav [data-sn]')].find(x=>/Connections/.test(x.title));if(c)c.click()}));
  el.querySelectorAll('[data-go]').forEach(b=>b.onclick=()=>{const t=document.querySelector(`#ptabs [data-pg="${b.dataset.go}"]`);t&&t.click()});
  el.querySelectorAll('[data-term]').forEach(b=>b.onclick=e=>{e.stopPropagation();openTerm(b.dataset.term)});
  el.querySelectorAll('[data-srv]').forEach(b=>b.onclick=()=>wtOpen(b.dataset.srv,srvPage(b.dataset.srv)));
  el.querySelectorAll('[data-wsrv]').forEach(b=>b.onclick=e=>{if(e.target.closest('button'))return;wtOpen(b.dataset.wsrv,srvPage(b.dataset.wsrv))});
  el.querySelectorAll('[data-wpick]').forEach(b=>b.onclick=dWatchPick);
  el.querySelectorAll('[data-mxall]').forEach(b=>b.onclick=()=>openMetrics());
  el.querySelectorAll('.dfc [data-mxs]').forEach(r=>r.onclick=()=>openMetrics(r.dataset.mxs));
  el.querySelectorAll('[data-wdel]').forEach(b=>b.onclick=e=>{e.stopPropagation();dWatchSet(dWatch().filter(n=>n!==b.dataset.wdel));D.html='';renderDash()});
  el.querySelectorAll('[data-dgrp]').forEach(r=>r.onclick=()=>{const t=document.querySelector('#ptabs [data-pg="docker"]');if(t){S.hgNext=r.dataset.dgrp;t.click()}});
  el.querySelectorAll('.dgov>summary a').forEach(a=>a.addEventListener('click',e=>e.preventDefault()));
  el.querySelectorAll('[data-k8s]').forEach(b=>b.onclick=()=>wtOpen(b.dataset.k8s,'k8s'));
  el.querySelectorAll('[data-al]').forEach(b=>b.onclick=()=>{const a=A[+b.dataset.al];if(a.go.kc)openKubeconfig();else if(a.go.mon)openMonitors();else if(a.go.k8s)wtOpen(a.go.k8s,'k8s');else if(a.go.srv)wtOpen(a.go.srv,a.go.pm2?'pm2':srvPage(a.go.srv))});
  el.querySelectorAll('[data-att]').forEach(r=>r.onclick=e=>{if(e.target.closest('[data-attdo]'))return;const [k,i]=r.dataset.att.split(':'),a=D.att[k][+i];
    if(k==='dk')wtOpen(a.server,'docker',true,{c:a.name});else wtOpen(a.server,'pm2',true,{pu:a.user,pn:a.name})});
  el.querySelectorAll('[data-attdo]').forEach(b=>b.onclick=e=>{e.stopPropagation();const [k,i]=b.dataset.attdo.split(':');attDo(k,D.att[k][+i])});
  const cl=el.querySelector('[data-act="clear"]');if(cl)cl.onclick=()=>{ACT.length=0;try{localStorage.removeItem('kubeock.activity')}catch(_){}renderDash()}}
// dashboard "needs attention": what is not running as it should, worst first (the rest is fine and not listed)
function dkAttention(cs){const L=[];
  for(const c of cs){const st=c.status||'',m=st.match(/^Exited \((\d+)\) (.+) ago/i);let lv,why,rank;
    if(/^k8s_/.test(c.name))continue;
    if(/^Restarting/i.test(st)){lv='bad';why='restarting again and again';rank=0}
    else if(/\(unhealthy\)/i.test(st)){lv='warn';why='health check failing';rank=2}
    else if(m&&m[1]!=='0'){lv='bad';why=`crashed (exit ${m[1]}) ${m[2]} ago`;rank=1}
    else if(!c.running){lv='dim';why=m?`stopped ${m[2]} ago`:st.split(' ')[0].toLowerCase()||'stopped';rank=3}
    else continue;
    L.push({name:c.name,server:c.server,lv,why,rank,act:c.running||/^Restarting/i.test(st)?'restart':'start'})}
  return L.sort((a,b)=>a.rank-b.rank||byName(a.name,b.name))}
function pmAttention(ps){const L=[];
  for(const p of ps){const st=p.status||'';let lv,why,rank;
    if(/err/i.test(st)){lv='bad';why='errored';rank=0}
    else if(st==='online'&&(p.unstable>0||p.restarts>=10)){lv='warn';why=`↻ ${p.restarts} restarts${p.unstable?` · ${p.unstable} unstable`:''}`;rank=1}
    else if(st!=='online'){lv='dim';why=st||'stopped';rank=2}
    else continue;
    L.push({name:p.name,server:p.server,user:p.user,p,lv,why,rank,act:st==='online'?'restart':'start'})}
  return L.sort((a,b)=>a.rank-b.rank||byName(a.name,b.name))}
async function attDo(k,a){const v=a.act;
  if(k==='dk')await palAct(`<b>${v}</b> container <code>${esc(a.name)}</code> on <b>${esc(a.server)}</b>?`,v,a.name,()=>api('/api/action',{server:a.server,name:a.name,action:v}));
  else await palAct(`<b>pm2 ${v}</b> <code>${esc(a.name)}</code> (user <b>${esc(a.user)}</b>) on <b>${esc(a.server)}</b>?`,v,a.name,()=>api('/api/pm2_action',{...pArgs(a.p),action:v}));
  dashLoad(true)}
// the page a server lives on (Docker unless it is only on the PM2 page)
function srvPage(n){const p=(D.idx||{}).pages||{};return (p.docker||[]).includes(n)||!(p.pm2||[]).includes(n)?'docker':'pm2'}
// ---- the bell's dropdown ----
function bellOpen(){let p=$('#bellp');if(p){p._close();return}
  p=document.createElement('div');p.id='bellp';p.className='bellp';document.body.appendChild(p);
  const r=$('#topbell').getBoundingClientRect();p.style.top=(r.bottom+8)+'px';p.style.right=Math.max(8,innerWidth-r.right)+'px';
  const close=()=>{p.remove();setTimeout(()=>bell(D.alerts||[]));removeEventListener('pointerdown',off,true);removeEventListener('keydown',k,true)};p._close=close;
  const off=e=>{if(!p.contains(e.target)&&!e.target.closest('#topbell'))close()};const k=e=>{if(e.key==='Escape'){e.stopPropagation();close()}};
  setTimeout(()=>{addEventListener('pointerdown',off,true);addEventListener('keydown',k,true)});
  p.dataset.loading='1';bellList();bellSeen();dashLoad().finally(()=>{p.dataset.loading='';bellList();bellSeen()})}
function bellList(){const p=$('#bellp');if(!p)return;const A=D.alerts||[],x=dashData();if(!p.dataset.loading)bellSeen();
  p.innerHTML=`<div class="bph"><b>Alerts</b>${A.length?`<span class="dcount ${A.some(a=>a.lv==='bad')?'bad':'warn'}">${A.length}</span>`:''}${p.dataset.loading?'<span class="spin" style="margin-left:6px"></span>':''}<button class="icon-btn sm" data-bp="cfg" title="Alert settings: thresholds, desktop notifications">${ic('cog',14)}</button><a data-bp="dash">Dashboard ${ic('arrowr',12)}</a></div>
    <div class="bpl">${A.length?A.slice(0,30).map((a,i)=>`<div class="drow al ${a.lv}" data-bal="${i}"><span class="dali">${ic(a.lv==='bad'?'alert':'info',14)}</span><div class="drt"><b>${esc(a.t)}</b><small>${esc(a.s)}</small></div></div>`).join('')
      :`<div class="dempty ok">${ic('check',20)}<b>No alerts</b>${p.dataset.loading?'Checking…':'Every checked server and cluster looks fine.'}</div>`}</div>
    ${x.unk.length?`<div class="bpf">${x.unk.length} server${x.unk.length==1?'':'s'} not checked <button class="btn sm" data-bp="chk">${ic('restart',12)} Check all now</button></div>`:''}`;
  p.querySelectorAll('[data-bal]').forEach(b=>b.onclick=()=>{const a=A[+b.dataset.bal];p._close();if(a.go.kc)openKubeconfig();else if(a.go.mon)openMonitors();else if(a.go.k8s)wtOpen(a.go.k8s,'k8s');else if(a.go.srv)wtOpen(a.go.srv,a.go.pm2?'pm2':srvPage(a.go.srv))});
  const d=p.querySelector('[data-bp="dash"]');if(d)d.onclick=()=>{p._close();openDash()};
  const c=p.querySelector('[data-bp="chk"]');if(c)c.onclick=()=>{p.dataset.loading='1';bellList();dashCheckAll().finally(()=>{p.dataset.loading='';bellList()})};
  const g=p.querySelector('[data-bp="cfg"]');if(g)g.onclick=()=>{p._close();alSettings()}}
function alSettings(){const C=alCfg(),num=(k,l,suf)=>`<label class="alrow"><span>${l}</span><input type="number" min="1" max="100" id="al_${k}" value="${C[k]}"><span class="dim">${suf}</span></label>`;
  const perm=window.Notification?Notification.permission:'unsupported';
  modal(`<div class="form"><h3><span class="bigic" style="width:36px;height:36px;border-radius:11px">${ic('bell',18)}</span> Smart alerts</h3>
   <p class="dim small" style="margin-top:-4px">Worked out from the last check of your servers and clusters. Saved on this computer.</p>
   <div class="algrid">${num('cpu','High CPU at','%')}${num('mem','High memory at','%')}${num('disk','Disk warning at','%')}${num('diskBad','Disk critical at','%')}</div>
   <label class="toggle" style="margin-top:6px"><input type="checkbox" id="al_ctr" ${C.ctr?'checked':''}><span></span><div>Containers that crashed (non-zero exit in the last day), keep restarting or fail their health check</div></label>
   <label class="toggle"><input type="checkbox" id="al_pod" ${C.pod?'checked':''}><span></span>Kubernetes pods failed or pending</label>
   <div class="msep"></div>
   <label class="toggle"><input type="checkbox" id="al_notify" ${C.notify?'checked':''}><span></span><div><b>Watch in the background</b> and show a desktop notification for each new alert <small class="dim">(alert channels below are watched either way)</small></div></label>
   <label class="alrow" style="margin-left:46px"><span>Check every</span><input type="number" min="1" max="120" id="al_every" value="${C.every}"><span class="dim">minutes (connects to your servers over SSH)</span></label>
   <div class="dim small" style="margin-left:46px">${perm==='denied'?'<span class="kc-warn">Notifications are blocked for Kubeock — new alerts still show in the bell and as a message here.</span>':perm==='unsupported'?'This window cannot show desktop notifications — new alerts show in the bell and as a message.':''}</div>
   <div class="row end" style="gap:8px;margin-top:12px"><button class="btn ghost" id="altest">Test notification</button><button class="btn ghost" id="mno">Cancel</button><button class="btn primary" id="myes">${ic('check',14)} Save</button></div></div>`,'xwide');
  const ax=document.createElement('div');ax.id='alx';$('#mbox .form .row.end').before(ax);alExtra();
  $('#mno').onclick=closeModal;$('#altest').onclick=()=>alNotify([{lv:'warn',t:'Test alert from Kubeock',s:'Notifications work',go:{}}],true);
  $('#myes').onclick=async()=>{const n={};for(const k of ['cpu','mem','disk','diskBad','every']){const v=Math.round(+$('#al_'+k).value);if(!(v>=1&&v<=(k==='every'?120:100))){toast('Check the numbers (1–100, minutes 1–120)','bad');return}n[k]=v}
    for(const k of ['ctr','pod','notify'])n[k]=$('#al_'+k).checked;
    if(n.notify&&window.Notification&&Notification.permission==='default')try{await Notification.requestPermission()}catch(_){}
    try{localStorage.setItem('kubeock.alerts',JSON.stringify(n))}catch(_){}closeModal();alWatch();if(D.idx)renderDash();toast('Alert settings saved','ok')}}
// background watch: check every N minutes, notify only alerts that were not there before
const ALSEEN=new Set((()=>{try{return JSON.parse(localStorage.getItem('kubeock.alseen')||'[]')}catch(_){return []}})());
const alKey=a=>a.lv+'|'+a.t.replace(/\d+(\.\d+)?%/g,'#')+'|'+a.s;     // "Disk 91%" and "Disk 92%" are the same alert
function alNotify(list,test){for(const a of list.slice(0,5)){const body=a.s||'';
    if(window.Notification&&Notification.permission==='granted'){try{const n=new Notification((a.lv==='bad'?'⛔ ':'⚠️ ')+a.t,{body,tag:test?'vx-test':alKey(a),icon:'/logo.svg'});
        n.onclick=()=>{window.focus();if(a.go&&a.go.kc)openKubeconfig();else if(a.go&&a.go.mon)openMonitors();else if(a.go&&a.go.k8s)wtOpen(a.go.k8s,'k8s');else if(a.go&&a.go.srv)wtOpen(a.go.srv,a.go.pm2?'pm2':srvPage(a.go.srv));n.close()}}catch(_){}}
    toast(`${ic(a.lv==='bad'?'alert':'info',14)} <b>${esc(a.t)}</b>${body?' · '+esc(body):''}`,a.lv==='bad'?'bad':'info',6000)}
  if(list.length>5)toast(`…and ${list.length-5} more alerts — see the bell`,'info',6000)}
function alCheck(){let first=false;try{first=localStorage.getItem('kubeock.alseen')==null}catch(_){}
  const now=D.alerts||[],keys=now.map(alKey),fresh=first?[]:now.filter(a=>!ALSEEN.has(alKey(a)));   // the first check only learns what is already there
  ALSEEN.clear();keys.forEach(k=>ALSEEN.add(k));try{localStorage.setItem('kubeock.alseen',JSON.stringify(keys))}catch(_){}
  if(fresh.length&&alCfg().notify)alNotify(fresh);
  if(fresh.length)alSend(fresh)}
let ALT=null;
function alWatch(){clearInterval(ALT);ALT=null;const C=alCfg();if(EMBED||OD||!(C.notify||AL.ch.some(c=>c.on)))return;
  ALT=setInterval(async()=>{if(LOCKUI)return;await alLoadSrv();await dashLoad(true);alCheck()},C.every*60000)}
if(!EMBED)setTimeout(alWatch,5000);
const BSEEN=new Set((()=>{try{return JSON.parse(localStorage.getItem('kubeock.bellseen')||'[]')}catch(_){return []}})());
function bellSeen(){const k=(D.alerts||[]).map(alKey);BSEEN.clear();k.forEach(x=>BSEEN.add(x));try{localStorage.setItem('kubeock.bellseen',JSON.stringify(k))}catch(_){}bell(D.alerts||[])}
function bell(A){const b=$('#bellc');if(!b)return;const U=$('#bellp')?[]:A.filter(a=>!BSEEN.has(alKey(a))),n=U.length;   // only new alerts; seen ones stay in the list
  b.textContent=n>9?'9+':n;b.classList.toggle('hidden',!n);b.classList.toggle('bad',U.some(a=>a.lv==='bad'))}

// ---- load ----
// cluster answers for the dashboard: missing ones (or all on Refresh), 4 at a time; each answer replaces
// the old one only when it arrives, and the page is redrawn at most every 1.5 s while they come in
async function dashK8s(force){if(K.kubectl===false)return;const list=K.clusters.filter(c=>!c.hidden&&(force||!K.info[c.id]));if(!list.length)return;
  let i=0,dirty=false;const tick=setInterval(()=>{if(dirty){dirty=false;renderDash()}},1500);
  const work=async()=>{while(i<list.length){const c=list[i++];let r;
      try{const j=await raw('/api/k8s_info',{cid:c.id});r=j.need_sudo?{locked:true}:j.ok?j:{error:j.error}}catch(e){r={error:e.message}}
      K.info[c.id]=r;dirty=true}};
  try{await Promise.all([work(),work(),work(),work()])}finally{clearInterval(tick)}}
async function dashCheckAll(){try{await Promise.all(['docker','pm2'].map(pg=>api('/api/servers',{page:pg,check:true})))}catch(e){toast(esc(e.message),'bad')}
  await dashLoad(true)}
async function dashLoad(force){if(D.loading)return;D.loading=true;
  try{const [j,lay]=await Promise.all([api('/api/index',{force:!!force,watch:dWatch()}),api('/api/layout_get',{page:'docker'}).then(r=>r.layout).catch(()=>null),
      raw('/api/metrics',{op:'summary'}).then(m=>{if(m&&m.ok)D.met=m}).catch(()=>{}),
      !K.clusters.length||force?api('/api/k8s_clusters').then(k=>Object.assign(K,{clusters:k.clusters,kubectl:k.kubectl,helm:k.helm,known:k.known})).catch(()=>{}):null]);
    D.idx=j;D.t=new Date();if(lay)D.lay=lay;
  }catch(e){toast(esc(e.message),'bad')}finally{D.loading=false}
  renderDash();
  await dashK8s(force);
  const x=dashData();dhPush({so:x.on.length,cr:x.cr,ko:x.kok,po:x.pon,cpu:x.cpu==null?null:Math.round(x.cpu),mem:x.mem==null?null:Math.round(x.mem)});renderDash()}
async function openDash(){if(!EMBED&&WT.cur)wtShow(null);if(!await closeDetail())return;if(S.view==='k8s'&&window.k8CloseD&&!await k8CloseD())return;
  if(OD)return openLaunch();
  setView('dash');if(!D.idx)$('#dash').innerHTML=`<div class="dwrap"><div class="dhead"><div><h1>${hello()}</h1><p><span class="spin"></span> Loading your servers and clusters…</p></div></div><div class="dkpis">${'<div class="sk" style="height:96px"></div>'.repeat(4)}</div></div>`;
  else renderDash();await dashLoad()}
if(!EMBED&&!OD)setInterval(()=>{if(S.view==='dash'&&!document.hidden&&!LOCKUI&&!WT.cur)dashLoad()},60000);
if(!EMBED&&!OD)setTimeout(()=>{if(!D.idx&&!LOCKUI)dashLoad()},4000);   // the bell has something to show even when another page opened first

// sidebar sections fold open / closed (remembered); the folded sidebar shows every item as an icon
(()=>{let F={};try{F=JSON.parse(localStorage.getItem('kubeock.sbfold')||'{}')}catch(_){}
  const apply=()=>$$('#sb [data-sec]').forEach(h=>{const k=h.dataset.sec,n=document.querySelector(`#sb [data-secn="${k}"]`);h.classList.toggle('fold',!!F[k]);if(n)n.classList.toggle('fold',!!F[k])});
  $$('#sb [data-sec]').forEach(h=>{h.title='Click to fold / unfold';h.onclick=()=>{const k=h.dataset.sec;F[k]=!F[k];try{localStorage.setItem('kubeock.sbfold',JSON.stringify(F))}catch(_){}apply()}});apply()})();
