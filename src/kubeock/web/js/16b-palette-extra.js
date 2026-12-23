// ---------- palette, VS Code style: Ctrl+Shift+P = commands only ('>' prefix), recent commands first, actions for what is open ----------
const PREC_KEY='kubeock.palrecent';
function palRecent(){try{return JSON.parse(localStorage.getItem(PREC_KEY))||[]}catch(_){return []}}
function palRemember(label){if(!label)return;const a=[label,...palRecent().filter(x=>x!==label)].slice(0,8);try{localStorage.setItem(PREC_KEY,JSON.stringify(a))}catch(_){}}
const curServer=()=>S.fserver||(S.sel&&S.sel.server)||(curTab&&curTab()&&curTab().server)||'';
// commands that do something (not just open a page); each: [label, keywords, run, icon, when?]
function palActions(){const A=[],srv=curServer(),c=S.sel&&S.sel.kind!=='pm2'&&S.sel.name&&S.sel.server?S.sel:null,ks=typeof K!=='undefined'&&S.view==='k8s'&&K.cid?K:null;
  const dark=()=>!/light/.test(document.documentElement.dataset.theme||'');
  A.push(['Toggle light / dark theme','theme light dark mode colour',()=>{const t=dark()?'light':'dark';applyLook(t,null);api('/api/settings',{set:{theme:t}}).catch(()=>{})},'cog']);
  A.push(['Disconnect everything','close ssh connections port forwards tunnels stop live',()=>allOff(),'plug']);
  A.push(['Port forwards / tunnels','tunnel ssh -L -D -R socks forward',()=>openTunnel(srv||null),'link']);
  A.push(['Run a command on servers','run command multi fleet',()=>openRun(srv?[srv]:undefined),'play']);
  if(T.tabs.length)A.push(['Show terminals','terminal panel sessions',()=>showTermPanel(),'term']);
  if(srv){A.push([`New terminal on ${srv}`,'terminal shell ssh new',()=>openTerm(srv),'term'],[`Files on ${srv}`,'files browse sftp',()=>openFiles(srv),'folder'],
    [`Code editor on ${srv}`,'code editor vscode edit files tabs',()=>openCode(srv,'~'),'edit'],[`Copy files: this computer ⇄ ${srv}`,'sftp copy upload download two pane',()=>openSftp(srv,'~'),'send']);}
  if(c){A.push([`Restart ${c.name}`,'container restart',()=>palAct(`<b>restart</b> container <code>${esc(c.name)}</code> on <b>${esc(c.server)}</b>?`,'restart',c.name,()=>api('/api/action',{server:c.server,name:c.name,action:'restart'})),'restart'],
    [`Shell in ${c.name}`,'container exec shell terminal',()=>openTerm(c.server,{container:c.name}),'term']);
    if(c.project)A.push([`Stack ${c.project}: logs of all services`,'compose stack logs',()=>stackLogs(c),'logs'],[`Stack ${c.project}: pull & up`,'compose stack pull up redeploy',()=>stackRun(c,'pull',S.containers.filter(x=>x.server===c.server&&x.project===c.project)),'download']);}
  if(ks){A.push(['Kubernetes: switch namespace','namespace ns switch filter',()=>kNsPick(),'k8s'],
    ['Kubernetes: create / apply YAML','create apply yaml new resource',()=>k8Create(),'plus'],
    ...[['pods','Pods'],['deployments','Deployments'],['services','Services'],['events','Events'],['helm','Helm releases'],['pf','Port forwards'],['nodes','Nodes']].map(([k,l])=>[`Kubernetes: ${l}`,'k8s go '+k,()=>kGoKind(k),'k8s']));
    const s=K.sel;if(s&&s.name){
      if(['deployments','statefulsets','daemonsets'].includes(s.kind))A.push([`Restart ${s.name}`,'rollout restart',()=>kAct('restart',{name:s.name,ns:s.ns,metadata:{name:s.name,namespace:s.ns}},s.kind),'restart'],[`Logs of all pods: ${s.name}`,'logs merged pods',()=>kTab('wlogs'),'logs']);
      if(s.kind==='deployments')A.push([`Rollout history: ${s.name}`,'revisions rollback set image history',()=>kTab('revs'),'layers']);
      A.push([`YAML of ${s.name}`,'edit yaml',()=>kTab('yaml'),'code']);}}
  return A}
const _palRender0=palRender;
palRender=function(){const raw=$('#palq').value,cmd=raw.startsWith('>'),q=(cmd?raw.slice(1):raw).trim().toLowerCase().split(/\s+/).filter(Boolean);
  if(!cmd&&PVERB[q[0]])return _palRender0();
  const hit=s=>q.every(w=>s.toLowerCase().includes(w)),acts=palActions(),rec=palRecent();
  const all=[...acts.map(([l,kw,run,icon])=>({k:'x',label:l,sub:'Action',icon,run,tag:'action'})),...PCMDS.map(([l,kw,run,icon])=>({k:'x',label:l,sub:'Go to',icon,run,tag:'page',kw}))];
  if(!cmd){                                   // normal mode: everything as before, plus matching actions, recent first when empty
    if(!q.length){const r=rec.map(l=>all.find(x=>x.label===l)).filter(Boolean).map(x=>({...x,tag:'recent'}));
      if(r.length){_palRender0();S.palItems=[...r,...S.palItems].slice(0,80);palShow(S.palItems,'',null,`${ic('clock',13)} Recent — or type a name · <kbd>Ctrl Shift P</kbd> commands only`);return}
      return _palRender0()}
    _palRender0();const extra=acts.filter(([l,kw])=>hit(l+' '+kw)).map(([l,kw,run,icon])=>({k:'x',label:l,sub:'Action',icon,run,tag:'action'}));
    if(extra.length){S.palItems=[...extra,...S.palItems].slice(0,80);palShow(S.palItems,raw,null)}return}
  let items=all.filter(x=>hit(x.label+' '+(x.kw||'')+' '+(acts.find(a=>a[0]===x.label)||[])[1]));
  const ri=l=>{const i=rec.indexOf(l);return i<0?99:i};items.sort((a,b)=>ri(a.label)-ri(b.label));
  palShow(items.map(x=>rec.includes(x.label)?{...x,tag:'recent'}:x),raw,null,`${ic('bolt',13)} Commands${S.view==='k8s'?' · Kubernetes actions for this cluster':S.sel?' · actions for the open container':''} — remove <code>&gt;</code> to search servers and containers`)};
// remember what was run
const _palGo0=palGo;palGo=async function(i){const it=S.palItems[i];if(it&&it.run&&it.k==='x')palRemember(it.label);return _palGo0(i)};
// new verbs: code / files / copy <server>
Object.assign(PVERB,{code:'code',edit:'code',files:'files',copy:'copy',sftp:'copy'});
const _palVerb0=palVerb;palVerb=function(v,rest,I,raw){if(!['code','files','copy'].includes(v))return _palVerb0(v,rest,I,raw);
  const hit=s=>rest.every(w=>s.toLowerCase().includes(w)),L={code:['Code editor on','edit',s=>openCode(s,'~')],files:['Files on','folder',s=>openFiles(s)],copy:['Copy files: this computer ⇄','send',s=>openSftp(s,'~')]}[v];
  palShow((I.servers||[]).filter(s=>hit(s.name+' '+(s.host||''))).slice(0,40).map(s=>({k:'x',label:`${L[0]} ${s.name}`,sub:s.host||'',icon:L[1],tag:v,run:()=>L[2](s.name)})),raw,null,`${ic('bolt',13)} <b>${v}</b> — pick a server`)};
document.addEventListener('keydown',e=>{if(!(e.ctrlKey||e.metaKey)||!e.shiftKey||e.key.toLowerCase()!=='p')return;if($('#codev'))return;
  e.preventDefault();e.stopPropagation();openPal();$('#palq').value='>';S.palI=0;palRender()},true);
