// ---------- command palette ----------
// verbs act on what the rest matches: "restart api", "stop redis", "ssh prod", "logs web", "kubectl staging"
const PVERB={restart:'restart',stop:'stop',start:'start',logs:'logs',log:'logs',ssh:'ssh',terminal:'ssh',term:'ssh',shell:'ssh',kubectl:'kubectl'};
const PW=()=>EMBED?parent:window;            // page navigation happens in the main window
const PTAB=pg=>()=>{const d=PW().document,t=d.querySelector(`#sb [data-nav="${pg}"]`)||d.querySelector(`#ptabs [data-pg="${pg}"]`);t&&t.click()};
const PCMDS=[['Dashboard','home overview start',PTAB('dash'),'grid'],['Docker servers','containers compose',PTAB('docker'),'box'],['PM2 servers','node processes',PTAB('pm2'),'bolt'],
  ['Kubernetes clusters','k8s cluster pods',PTAB('k8s'),'k8s'],['Settings','preferences theme lock',()=>PW().openSettings(),'cog'],['Keyboard shortcuts','keys help',()=>PW().openKeys(),'keyb'],['Deployment Center','deploy redeploy compose rollout image release',()=>PW().openDeploy(),'upload'],['Vault','secrets passwords tokens env ssh keys',()=>PW().openVault(),'lock'],['Ask AI about your infrastructure','ai assistant claude question chat ask natural language',()=>PW().openAssistant(),'send'],['Infrastructure map','map topology servers containers clusters nodes namespaces overview where',()=>PW().openMap(),'grid'],['Backups','backup restore database dump postgres mysql mongo volume schedule retention',()=>PW().openBackups(),'archive'],['Metrics history','metrics cpu memory disk history graph chart trend forecast',()=>PW().openMetrics(),'activity'],['Security center','security ssh firewall ports failed logins updates reboot audit',()=>PW().openSecurity(),'shield'],['Monitors','uptime website api url ssl certificate expiry ping health',()=>PW().openMonitors(),'globe'],['Alert settings','alerts telegram slack discord webhook maintenance notifications',()=>PW().alSettings(),'bell'],['Traffic map (Kubernetes / Docker)','traffic map service mesh flow ingress hubble cilium communication topology requests docker containers connections',()=>PW().openTrafficMap(),'activity'],['Pod troubleshooter','kubernetes crashloop oomkilled imagepullbackoff pending diagnose pods',()=>PW().openPodDoctor(),'k8s'],['Logs explorer','logs search grep errors journal pod container pm2',()=>PW().openLogs(),'logs'],['Disk cleanup · many servers','disk space free prune logs images journal all selected',()=>PW().openFleetClean(),'disk'],['Workflows','runbook automation deploy steps',()=>PW().openWorkflows(),'layers'],['Kubeconfig manager','kubeconfig kubectl contexts add cluster certificate cert expiry token server url rename delete split merge',()=>PW().openKubeconfig(),'k8s'],['Activity history','audit log history changes who what',()=>PW().openActivity(),'activity']];
if(OD)for(const n of ['Metrics history','Monitors','Alert settings']){const i=PCMDS.findIndex(x=>x[0]===n);if(i>=0)PCMDS.splice(i,1)}
async function palClusters(){if(K.clusters.length){S.palK=K.clusters;return}if(S.palK)return;S.palK=[];
  try{S.palK=(await api('/api/k8s_clusters')).clusters.filter(c=>!c.hidden);if(!$('#pal').classList.contains('hidden'))palRender()}catch(_){}}
function openPal(){$('#pal').classList.remove('hidden');$('#palq').value='';S.palI=0;palRender();$('#palq').focus();setTimeout(()=>$('#palq').focus(),20);palClusters();
  if(!S.idx||Date.now()-S.idx.t>90000){S.palLoading=true;palRender();ensureIndex(false).then(()=>{S.palLoading=false;if(!$('#pal').classList.contains('hidden'))palRender()}).catch(()=>{S.palLoading=false;palRender()})}}
function closePal(){$('#pal').classList.add('hidden')}
function palRender(){
  const raw=$('#palq').value.trim(),q=raw.toLowerCase().split(/\s+/).filter(Boolean),hit=s=>q.every(w=>s.toLowerCase().includes(w));
  const port=/^:?\d{2,5}$/.test(raw)?raw.replace(':',''):null;
  const I=S.idx||{containers:S.containers,pm2:[],pages:{docker:[],pm2:[]},servers:S.fleet};
  const pageOf=n=>I.pages.pm2.includes(n)?'pm2':I.pages.docker.includes(n)?'docker':null;
  const items=[],verb=PVERB[q[0]];
  if(verb){palVerb(verb,q.slice(1),I,raw);return}
  if(q.length)PCMDS.filter(([l,kw])=>hit(l+' '+kw)).forEach(([l,kw,run,icon])=>items.push({k:'x',label:l,sub:'Go to',icon,run,tag:'page'}));
  (I.servers||[]).filter(s=>pageOf(s.name)&&hit(s.name+' '+(s.host||''))).forEach(s=>items.push({k:'s',s,label:s.name,sub:(s.host||'')+' · '+PGT[pageOf(s.name)]+' page',icon:'server'}));
  const cm=port?I.containers.filter(c=>new RegExp(`:${port}->|->${port}/`).test(c.ports)):I.containers.filter(c=>hit(c.name+' '+c.server+' '+c.image+' '+c.project+' '+c.ports));
  cm.slice(0,60).forEach(c=>{const pp=port?(portsOf(c.ports).find(x=>x.includes(port))||''):'';items.push({k:'c',c,label:c.name,sub:(pp?pp+' · ':'')+c.server+' · '+(c.project||'standalone')+' · '+c.image,icon:'box'})});
  if(!port)(I.pm2||[]).filter(p=>hit(p.name+' '+p.server+' '+p.user+' '+p.script+' '+p.cwd)).slice(0,40).forEach(p=>items.push({k:'p',p,label:p.name,sub:`${p.server} · user ${p.user} · ${p.status} · ${p.script}`,icon:'bolt'}));
  if(!port&&q.length)(S.palK||K.clusters).filter(c=>hit(c.name+' '+(c.sub||''))).slice(0,20).forEach(c=>items.push({k:'x',label:kShort(c.name),sub:'Kubernetes cluster · '+(c.sub||''),icon:'k8s',tag:'cluster',
    run:()=>{if(EMBED&&S.page==='k8s')return parent.wtOpen(c.id,'k8s',true);PW().wtOpen(c.id,'k8s',true)}}));
  palShow(items,raw,port)}
// one list for every mode: each item is a server / container / PM2 process (opens it) or carries its own run()
function palShow(items,raw,port,note){
  S.palItems=items.slice(0,80);S.palI=Math.min(S.palI,Math.max(0,S.palItems.length-1));
  const col=it=>it.color||(it.k==='x'?'#9d8bff':it.k==='s'?'#9d8bff':it.k==='c'?(it.c.running?'var(--ok)':'var(--bad)'):(it.p.status==='online'?'var(--ok)':'var(--bad)'));
  $('#palres').innerHTML=(S.palLoading?`<div class="palnote"><span class="spin"></span> indexing all servers…</div>`:'')+(port?`<div class="palnote">${ic('search',13)} containers publishing port <b>${esc(port)}</b></div>`:'')+(note?`<div class="palnote">${note}</div>`:'')
    +(!raw?`<div class="palnote">${ic('bolt',13)} Actions: <code>restart api</code> · <code>stop redis</code> · <code>ssh prod</code> · <code>logs web</code> · <code>kubectl staging</code> — or type a page: <code>settings</code>, <code>pm2</code>…</div>`:'')+
    S.palItems.map((it,i)=>`<div class="pi ${i===S.palI?'on':''}" data-i="${i}"><div class="pic" style="color:${col(it)}">${ic(it.icon,15)}</div>
    <div style="min-width:0;flex:1"><b>${esc(it.label)}</b><div class="sub" style="white-space:nowrap;overflow:hidden;text-overflow:ellipsis">${esc(it.sub)}</div></div><span class="dim small">${it.tag||{s:'server',c:'container',p:'pm2'}[it.k]}</span></div>`).join('')
    ||(S.palLoading?'':`<div class="empty" style="padding:30px">No matches</div>`);
  $('#palres .pi.on')?.scrollIntoView({block:'nearest'});
}
function setPage(pg){if(S.page!==pg){S.page=pg;try{localStorage.setItem('kubeock.page',pg)}catch(_){}S.layout=null}renderPTabs();if(S.idx)S.fleet=S.idx.servers}
function palVerb(v,rest,I,raw){const hit=s=>rest.every(w=>s.toLowerCase().includes(w)),items=[],cap=v[0].toUpperCase()+v.slice(1);
  if(v==='restart'||v==='stop'||v==='start'){
    I.containers.filter(c=>hit(c.name+' '+c.server+' '+c.image+' '+c.project)).slice(0,40).forEach(c=>items.push({k:'x',label:`${cap} ${c.name}`,sub:`container · ${c.server} · ${c.running?'running':'stopped'} · ${c.image}`,icon:v==='stop'?'stop':v==='start'?'play':'restart',color:c.running?'var(--ok)':'var(--bad)',tag:'docker '+v,
      run:()=>palAct(`<b>${v}</b> container <code>${esc(c.name)}</code> on <b>${esc(c.server)}</b>?`,v,c.name,()=>api('/api/action',{server:c.server,name:c.name,action:v}))}));
    (I.pm2||[]).filter(p=>hit(p.name+' '+p.server+' '+p.user)).slice(0,30).forEach(p=>items.push({k:'x',label:`${cap} ${p.name}`,sub:`PM2 · ${p.server} · user ${p.user} · ${p.status}`,icon:'bolt',color:p.status==='online'?'var(--ok)':'var(--bad)',tag:'pm2 '+v,
      run:()=>palAct(`<b>pm2 ${v}</b> <code>${esc(p.name)}</code> (user <b>${esc(p.user)}</b>) on <b>${esc(p.server)}</b>?`,v,p.name,()=>api('/api/pm2_action',{...pArgs(p),action:v}))}))}
  else if(v==='logs'){
    I.containers.filter(c=>hit(c.name+' '+c.server+' '+c.image+' '+c.project)).slice(0,40).forEach(c=>items.push({k:'c',c,label:c.name,sub:`open with its logs · ${c.server}`,icon:'box'}));
    (I.pm2||[]).filter(p=>hit(p.name+' '+p.server+' '+p.user)).slice(0,30).forEach(p=>items.push({k:'p',p,label:p.name,sub:`open with its logs · ${p.server} · user ${p.user}`,icon:'bolt'}))}
  else if(v==='ssh')(I.servers||[]).filter(s=>hit(s.name+' '+(s.host||''))).slice(0,40).forEach(s=>items.push({k:'x',label:`Terminal on ${s.name}`,sub:s.host||'',icon:'term',tag:'ssh',run:()=>openTerm(s.name)}));
  else if(v==='kubectl')(S.palK||K.clusters).filter(c=>hit(c.name+' '+(c.sub||''))).slice(0,30).forEach(c=>items.push({k:'x',label:`kubectl on ${kShort(c.name)}`,sub:c.sub||'',icon:'term',tag:'kubectl',run:()=>k8Shell(c)}));
  palShow(items,raw,null,`${ic('bolt',13)} <b>${esc(cap)}</b>${rest.length?` — matching “${esc(rest.join(' '))}”`:' — type a name to narrow'}${v==='ssh'?' · opens a terminal':v==='kubectl'?' · kubectl, k and helm set to that cluster':v==='logs'?' · opens it, logs are in the panel':' · asks before it runs'}`)}
async function palAct(msg,v,name,call){if(v!=='start'&&!await confirmBox(msg,v[0].toUpperCase()+v.slice(1),v==='stop'))return;
  toast(`<span class="spin"></span> ${esc(v)} ${esc(name)}…`,'info',1500);
  try{const j=await call();toast(`${esc(name)}: ${v} ${j.rc?'failed':'done'}`,j.rc?'bad':'ok');if(j.rc&&j.output)console.warn(j.output)}catch(e){toast(esc(e.message),'bad')}}
async function palGo(i){const it=S.palItems[i];if(!it)return;closePal();if(it.run)return it.run();if(!await closeDetail())return;
  if(it.k==='s'){const I=S.idx;setPage(I&&I.pages.pm2.includes(it.s.name)?'pm2':'docker');
    if(S.page==='docker'&&it.s.state==='need_password'&&!it.s.unlocked&&!await askSudo(it.s.name))return;wtOpen(it.s.name,S.page)}
  else if(it.k==='c'){setPage('docker');wtOpen(it.c.server,'docker',true,{c:it.c.name})}
  else{setPage('pm2');wtOpen(it.p.server,'pm2',true,{pu:it.p.user,pn:it.p.name})}}
$('#palq').oninput=()=>{S.palI=0;palRender()};
$('#palq').onkeydown=e=>{if(e.key==='ArrowDown'){e.preventDefault();S.palI=Math.min(S.palI+1,S.palItems.length-1);palRender()}
  else if(e.key==='ArrowUp'){e.preventDefault();S.palI=Math.max(S.palI-1,0);palRender()}else if(e.key==='Enter')palGo(S.palI)};
$('#palres').onclick=e=>{const p=e.target.closest('.pi');if(p)palGo(+p.dataset.i)};
$('#pal').onclick=e=>{if(e.target.id==='pal')closePal()};
$('#openpal').onclick=openPal;

document.addEventListener('keydown',e=>{
  if(document.activeElement&&document.activeElement.closest&&document.activeElement.closest('#termp'))return;
  const typing=/INPUT|TEXTAREA|SELECT/.test(document.activeElement.tagName)||document.activeElement.closest?.('.CodeMirror');
  if((e.ctrlKey||e.metaKey)&&e.key.toLowerCase()==='k'){e.preventDefault();$('#pal').classList.contains('hidden')?openPal():closePal();return}
  if((e.ctrlKey||e.metaKey)&&e.shiftKey&&e.key.toLowerCase()==='d'){e.preventDefault();if(EMBED){try{parent.wtDupFrame(window)}catch(_){}}else if(WT.cur)wtDup(WT.cur);else toast('Open a server tab first, then Ctrl+Shift+D duplicates it','info');return}
  if(e.key==='Escape'&&!e.defaultPrevented){   // (an editor's find bar handles its own Esc)
    if(!$('#modal2').classList.contains('hidden')){$('#d2no')?.click();return}
    if(!$('#modal').classList.contains('hidden')){$('#mno')?.click();return}
    if(!$('#pal').classList.contains('hidden')){closePal();return}
    if(S.sel&&!document.activeElement.closest?.('.CodeMirror')){closeDetail();return}}
});
window.addEventListener('resize',moveInk);
window.addEventListener('beforeunload',e=>{if(dirty()||edDirty()||(!EMBED&&WT.tabs.some(t=>{try{const w=t.frame&&t.frame.contentWindow;return w&&(w.dirty()||w.edDirty())}catch(_){return false}}))){e.preventDefault();e.returnValue=''}});
