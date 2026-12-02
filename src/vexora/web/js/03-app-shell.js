// ---------- app lock ----------
function showLock(){
  if(EMBED){LOCKHIT=true;try{parent.showLock()}catch(_){}return}
  if(LOCKUI)return;LOCKUI=true;document.body.classList.add('locked');
  let el=$('#lockscr');if(!el){el=document.createElement('div');el.id='lockscr';document.body.appendChild(el)}
  el.innerHTML=`<div class="lkbox"><div class="lklogo"><img src="/logo.svg" alt=""><span class="lkbadge">${ic('lock',13)}</span></div><h2>Vexora is locked</h2><p class="mut small" style="margin:2px 0 16px">Enter your PIN to continue</p>
    <input id="lkpin" type="password" autocomplete="off" placeholder="PIN" style="width:100%;box-sizing:border-box;text-align:center;letter-spacing:4px;font-size:16px"><div id="lkerr" class="err" style="min-height:18px;margin:8px 0"></div>
    <button class="btn primary" id="lkgo" style="width:100%;justify-content:center">${ic('lock',14)} Unlock</button>
    <p class="dim small" style="margin-top:16px">Forgot the PIN? Quit Vexora, delete <code>lock.json</code> in <code>~/.config/vexora</code> and start it again.</p></div>`;
  el.classList.remove('hidden');
  const pin=$('#lkpin'),go=async()=>{if(!pin.value)return;$('#lkgo').disabled=true;$('#lkerr').textContent='';
    try{const j=await api('/api/lock',{op:'unlock',pin:pin.value});LOCKCFG=j;unlocked()}
    catch(e){$('#lkerr').textContent=e.message;pin.select()}finally{$('#lkgo')&&($('#lkgo').disabled=false)}};
  $('#lkgo').onclick=go;pin.onkeydown=e=>{if(e.key==='Enter')go()};
  const keep=()=>{if(LOCKUI&&document.activeElement!==pin)pin.focus()};pin.focus();el.onpointerdown=()=>setTimeout(keep);
  if(document.activeElement&&document.activeElement.tagName==='IFRAME')document.activeElement.blur();
  setTimeout(keep,50)}
function unlocked(){LOCKUI=false;lastAct=Date.now();lockBtn();document.body.classList.remove('locked');const el=$('#lockscr');if(el){el.classList.add('hidden');el.innerHTML=''}
  document.querySelectorAll('iframe').forEach(f=>{try{f.contentWindow.__vexoraUnlocked&&f.contentWindow.__vexoraUnlocked()}catch(_){}});
  if(S.view==='home')loadHome();else if($('#rescan'))$('#rescan').click();tunRefresh()}
async function lockNow(){try{await api('/api/lock',{op:'lock'})}catch(_){}showLock()}
function lockBtn(){const b=$('#toplock');if(b){b.innerHTML=ic('lock',16)+'<span class="sb-l">Lock now</span>';b.classList.toggle('hidden',!LOCKCFG.enabled);b.onclick=lockNow}}
if(EMBED){window.__vexoraUnlocked=()=>{if(LOCKHIT)location.reload()};
  let t=0;['mousemove','keydown','pointerdown','wheel'].forEach(ev=>addEventListener(ev,()=>{const n=Date.now();if(n-t>2000){t=n;try{parent.__vexoraAct&&parent.__vexoraAct()}catch(_){}}},{passive:true,capture:true}))}
else{window.__vexoraAct=()=>{lastAct=Date.now()};
  ['mousemove','keydown','pointerdown','wheel','touchstart'].forEach(ev=>addEventListener(ev,()=>{if(!LOCKUI)lastAct=Date.now()},{passive:true,capture:true}));
  setInterval(()=>{if(LOCKCFG.enabled&&LOCKCFG.idle>0&&!LOCKUI&&Date.now()-lastAct>LOCKCFG.idle*60000)lockNow()},10000);
  raw('/api/lock',{}).then(j=>{if(j.ok){LOCKCFG=j;lockBtn();if(j.locked)showLock()}}).catch(()=>{})}

// ---------- port forwarding (tunnels) ----------
let TUN=[];
async function tunRefresh(){if(EMBED)return;try{TUN=(await api('/api/tunnel',{op:'list'})).tunnels}catch(_){return}tunBtn()}
function tunBtn(){const b=$('#toptun');if(!b)return;const on=TUN.filter(t=>t.alive).length;
  b.innerHTML=`${ic('link',15)}<span class="sb-l">Tunnels</span><em>${on}</em>`;b.classList.toggle('hidden',!TUN.length);b.classList.toggle('dead',TUN.length>on);b.onclick=()=>openTunnel(null)}
if(!EMBED)setInterval(()=>{if(TUN.length&&!LOCKUI)tunRefresh()},15000);
function tunRows(server){const ls=TUN.filter(t=>!server||t.server===server);
  if(!ls.length)return `<div class="dim small" style="padding:10px 2px">No tunnels${server?' for this server':''} yet.</div>`;
  return ls.map(t=>`<div class="tunrow ${t.alive?'':'dead'}"><span class="tdot"></span>
    <div class="grow" style="min-width:0">${server?'':`<b>${esc(t.server)}</b> · `}<a href="http://localhost:${t.lport}" target="_blank" rel="noopener" class="mono">localhost:${t.lport}</a> <span class="dim">→</span> <span class="mono">${esc(t.rhost)}:${t.rport}</span>
      ${t.alive?'':`<div class="small" style="color:var(--bad)">${esc(t.err||'stopped')}</div>`}</div>
    <button class="btn ghost sm" data-tcopy="localhost:${t.lport}" title="Copy address">${ic('copy',13)}</button>
    ${t.alive?`<button class="btn ghost sm" data-tstop="${t.id}">${ic('stop',12)} Stop</button>`:`<button class="btn ghost sm" data-tre="${t.id}">${ic('restart',12)} Start again</button><button class="btn ghost sm" data-tdel="${t.id}" title="Remove from the list">${ic('x',12)}</button>`}</div>`).join('')}
async function openTunnel(server){await tunRefresh();
  modal(`<div class="form"><h3><span class="bigic" style="width:36px;height:36px;border-radius:11px">${ic('link',18)}</span> Port forward${server?` · ${esc(server)}`:'s'}</h3>
    <p class="small mut" style="margin:-4px 0 10px">Opens a port of the server on <b>this computer</b> (like <code>ssh -L</code>), e.g. a database or an admin page that is not open to the internet. Only this computer can use it; it closes when Vexora quits.</p>
    ${server?`<label>Listening on ${esc(server)}</label><div id="tports" class="tports"><span class="dim small">loading…</span></div>
    <div class="two" style="grid-template-columns:110px 1fr 130px;margin-top:6px"><div><label>Remote port</label><input id="t_rport" placeholder="5432"></div>
      <div><label>Remote host <span class="dim">(as seen from the server)</span></label><input id="t_rhost" value="127.0.0.1"></div>
      <div><label>Local port</label><input id="t_lport" placeholder="same if free"></div></div>
    <div class="row end" style="margin-top:8px"><span id="t_err" class="err grow"></span><button class="btn primary" id="t_go">${ic('link',14)} Start</button></div>
    <div class="msep"></div>`:''}
    <div id="tlist">${tunRows(server)}</div>
    <div class="row end" style="margin-top:12px"><button class="btn ghost" id="mno">Close</button></div></div>`,'wide');
  $('#mno').onclick=closeModal;
  const redraw=()=>{if($('#tlist'))$('#tlist').innerHTML=tunRows(server);tunBtn()};
  const start=async(sv,rport,rhost,lport,btn)=>{if(btn)btn.disabled=true;$('#t_err')&&($('#t_err').textContent='');
    try{const j=await api('/api/tunnel',{op:'start',server:sv,rport,rhost,lport});await tunRefresh();redraw();
      toast(`${j.existed?'Already open':'Tunnel open'}: <b>localhost:${j.tunnel.lport}</b> → ${esc(sv)} ${esc(j.tunnel.rhost)}:${j.tunnel.rport}`,'ok',6000)}
    catch(e){if($('#t_err'))$('#t_err').textContent=e.message;else toast(esc(e.message),'bad')}finally{if(btn)btn.disabled=false}};
  if(server){
    $('#t_go').onclick=e=>{const rp=$('#t_rport').value.trim();if(!rp){$('#t_rport').focus();return}start(server,rp,$('#t_rhost').value.trim(),$('#t_lport').value.trim(),e.currentTarget)};
    $('#t_rport').onkeydown=e=>{if(e.key==='Enter')$('#t_go').click()};$('#t_rport').focus();
    api('/api/tunnel',{op:'ports',server}).then(j=>{const el=$('#tports');if(!el)return;
      el.innerHTML=j.ports.length?j.ports.map(p=>`<button class="pchip" data-pp="${p.port}" data-pa="${esc(p.addr)}" title="listening on ${esc(p.addr)}:${p.port}">${p.port}${PORTN[p.port]?` <span class="dim">${PORTN[p.port]}</span>`:''}</button>`).join(''):'<span class="dim small">nothing found (ss / netstat not available?) — type the port below</span>';
      el.onclick=e=>{const b=e.target.closest('[data-pp]');if(!b)return;const a=b.dataset.pa;$('#t_rport').value=b.dataset.pp;
        $('#t_rhost').value=['0.0.0.0','::','*',''].includes(a)?'127.0.0.1':a;$('#t_go').focus()}}).catch(e=>{const el=$('#tports');if(el)el.innerHTML=`<span class="dim small">${esc(e.message)}</span>`})}
  $('#tlist').onclick=async e=>{const c=e.target.closest('[data-tcopy]'),st=e.target.closest('[data-tstop]'),re=e.target.closest('[data-tre]'),dl=e.target.closest('[data-tdel]');
    if(c){try{await navigator.clipboard.writeText(c.dataset.tcopy);toast('Copied '+esc(c.dataset.tcopy),'ok')}catch(_){}}
    else if(st||dl){try{TUN=(await api('/api/tunnel',{op:dl?'forget':'stop',id:(st||dl).dataset[st?'tstop':'tdel']})).tunnels}catch(err){toast(esc(err.message),'bad')}redraw()}
    else if(re){const t=TUN.find(x=>x.id===re.dataset.tre);if(!t)return;try{TUN=(await api('/api/tunnel',{op:'forget',id:t.id})).tunnels}catch(_){}
      await start(t.server,t.rport,t.rhost,t.lport,re)}}}
const PORTN={22:'ssh',80:'http',443:'https',3000:'web',3306:'mysql',5432:'postgres',6379:'redis',8080:'web',8000:'web',9000:'web',27017:'mongo',5672:'rabbitmq',15672:'rabbitmq ui',9200:'elastic',5601:'kibana',9090:'prometheus',3100:'loki',8443:'https',11211:'memcached',2375:'docker',2376:'docker',9443:'portainer',1433:'mssql',1521:'oracle',53:'dns',25:'smtp'};
if(!EMBED)tunRefresh();

// ---------- keyboard shortcuts ----------
const KDEF={filter:'/',refresh:'r',add:'n',settings:'s',lock:'l',help:'?'};
const KACT={filter:['Filter servers / containers / resources on this page',()=>{const el=S.view==='home'?$('#hq'):S.view==='k8s'?$('#k8q'):$('#q');if(el){el.focus();el.select&&el.select()}}],
  refresh:['Refresh (check the servers / cluster again)',()=>{const b=S.view==='home'?$('#hrefresh'):S.view==='k8s'?$('#k8ref'):$('#rescan');b&&b.click()}],
  add:['Add a server (Kubernetes: create from YAML)',()=>{if(S.view==='home')addServer(S.hgroup||'');else if(S.view==='k8s'){const b=$('#k8new')||$('#k8add');b&&b.click()}}],
  settings:['Open Settings',()=>openSettings()],
  lock:['Lock Vexora (when app lock is on)',()=>{if(LOCKCFG.enabled)lockNow();else toast('App lock is off — turn it on in Settings','info')}],
  help:['Show this list',()=>openKeys()]};
function keymap(){try{return {...KDEF,...JSON.parse(localStorage.getItem('vexora.keys')||'{}')}}catch(_){return {...KDEF}}}
let gPend=0;
function appKey(key){   // true = handled
  if(gPend&&Date.now()-gPend<1200){gPend=0;const k=key.toLowerCase(),tab=pg=>{const t=document.querySelector(`#ptabs [data-pg="${pg}"]`);t&&t.click()};
    if(k==='h'){tab(S.page);return true}if(k==='d'){tab('docker');return true}if(k==='p'){tab('pm2');return true}if(k==='k'){tab('k8s');return true}return false}
  if(key==='g'){gPend=Date.now();return true}
  for(const [act,k] of Object.entries(keymap()))if(key===k&&KACT[act]){KACT[act][1]();return true}
  return false}
function keyFree(e){const a=document.activeElement;
  if(e.ctrlKey||e.metaKey||e.altKey||LOCKUI)return false;
  if(a&&(a.closest?.('#termp')||/INPUT|TEXTAREA|SELECT/.test(a.tagName)||a.isContentEditable||a.closest?.('.CodeMirror')||a.closest?.('.xterm')))return false;
  return $('#modal').classList.contains('hidden')&&$('#modal2').classList.contains('hidden')&&(!$('#pal')||$('#pal').classList.contains('hidden'))}
document.addEventListener('keydown',e=>{if(!keyFree(e))return;
  if(EMBED){if(e.key.length===1){try{if(parent.__vexoraKey&&parent.__vexoraKey(e.key))e.preventDefault()}catch(_){}}return}
  if(e.key.length===1&&appKey(e.key))e.preventDefault()});
if(!EMBED)window.__vexoraKey=k=>{if(!$('#modal').classList.contains('hidden')||!$('#modal2').classList.contains('hidden')||LOCKUI)return false;return appKey(k)};
function openKeys(){const km=keymap(),K=k=>`<kbd>${esc(k)}</kbd>`;
  const sec=(t,rows)=>`<div class="ksec"><div class="ksh">${t}</div>${rows.map(([k,d])=>`<div class="krow"><span>${d}</span><span class="kk">${k}</span></div>`).join('')}</div>`;
  modal(`<h3><span class="bigic" style="width:36px;height:36px;border-radius:11px"><b style="font-size:17px">?</b></span> Keyboard shortcuts</h3>
   <div class="kgrid">
    <div class="ksec"><div class="ksh">Vexora <span class="dim small" style="font-weight:400">· click a key to change it</span></div>
      ${Object.entries(KACT).map(([a,[d]])=>`<div class="krow"><span>${d}</span><button class="kbtn2" data-kch="${a}" title="Change this key">${esc(km[a])}</button></div>`).join('')}
      <div class="row end" style="margin-top:6px"><button class="btn ghost sm" id="kreset">Reset to defaults</button></div></div>
    ${sec('Go to',[[`${K('g')} ${K('h')}`,'Home page'],[`${K('g')} ${K('d')}`,'Docker servers'],[`${K('g')} ${K('p')}`,'PM2 servers'],[`${K('g')} ${K('k')}`,'Kubernetes clusters'],[`${K('Ctrl')} ${K('K')}`,'Search servers, containers, PM2, ports'],[K('Esc'),'Close the window / search']])}
    ${sec('Home page',[[`${K('Ctrl')} + click`,'Open a server in a new tab without switching'],['middle-click','Same as Ctrl + click'],['drag a tile','Move a server into a group / reorder groups'],[K('Esc'),'End “Select” mode']])}
    ${sec('Tabs',[[`${K('Ctrl')} ${K('Shift')} ${K('D')}`,'Duplicate the current tab (same server twice)'],['right-click a tab','Duplicate / close other tabs / close to the right'],['middle-click a tab','Close it']])}
    ${sec('Terminal',[[`${K('Ctrl')} ${K('Shift')} ${K('C')}`,'Copy'],[`${K('Ctrl')} ${K('Shift')} ${K('V')}`,'Paste'],[`${K('Ctrl')} ${K('C')}`,'Copy when text is selected, otherwise stop the command'],[`${K('→')} / ${K('End')}`,'Accept the grey suggestion'],[`${K('Ctrl')} ${K('→')}`,'Accept one word of it']])}
    ${sec('Editors & SQL',[[`${K('Ctrl')} ${K('S')}`,'Review the changes and save'],[`${K('Ctrl')} ${K('F')}`,'Find in the editor (Enter / Shift+Enter: next / previous)'],[`${K('Ctrl')} ${K('H')}`,'Find and replace'],[K('Tab'),'Indent (compose editor)'],[`${K('Ctrl')} ${K('Enter')}`,'Run the SQL query']])}
   </div>
   <div class="row end" style="margin-top:12px"><button class="btn primary" id="mno">Close</button></div>`,'xl');
  $('#mno').onclick=closeModal;
  $('#kreset').onclick=()=>{try{localStorage.removeItem('vexora.keys')}catch(_){}openKeys();toast('Shortcuts reset','ok')};
  $$('[data-kch]').forEach(b=>b.onclick=()=>{const act=b.dataset.kch;b.textContent='press a key…';b.classList.add('wait');
    const h=ev=>{ev.preventDefault();ev.stopPropagation();removeEventListener('keydown',h,true);
      if(ev.key==='Escape'||ev.key.length!==1||ev.key===' '||ev.key==='g'){if(ev.key==='g')toast('g is used for “go to” shortcuts','info');openKeys();return}
      const cur=keymap(),clash=Object.keys(cur).find(x=>x!==act&&cur[x]===ev.key);if(clash)cur[clash]=cur[act];cur[act]=ev.key;
      const diff={};for(const k in cur)if(cur[k]!==KDEF[k])diff[k]=cur[k];try{localStorage.setItem('vexora.keys',JSON.stringify(diff))}catch(_){}
      openKeys();toast(`${esc(KACT[act][0])}: <kbd>${esc(ev.key)}</kbd>${clash?` (swapped with “${esc(KACT[clash][0])}”)`:''}`,'ok')};
    addEventListener('keydown',h,true)})}

// ---------- what's new ----------
const WHATSNEW=[
  {v:'1.0.17',items:['<b>Copy buttons</b>: hover a row to copy a pod / service / deployment name or its namespace (Kubernetes list and details panel), and a server’s IP (server tiles, server page header and Address). Copying never opens the row']},
  {v:'1.0.16',items:['A server removed from the Docker or PM2 page can be added again with <b>New server</b> (no more “already exists”): its new address / user / port are saved and it comes back on the page. If it is still on another page, Vexora says which one']},
  {v:'1.0.15',items:['Dashboard: <b>Watched servers</b> — pick the servers you care about; they are checked every minute while the dashboard is open (even with the status check off), with CPU, RAM, disk, containers and PM2 per server','Dashboard: the <b>Docker group overview</b> (click a group to open it); it replaces the Docker and PM2 boxes','Servers page: servers without a group now come right after the groups; the group overview below them can be folded','Bell: the red number counts only alerts you have not seen yet — opening the bell clears it','Kubeconfig: Add cluster, Backups and Refresh stay at the top while you scroll','Light theme: primary buttons no longer turn invisible on hover']},
  {v:'1.0.14',items:['Kubernetes clusters can be shown as a <b>list</b> as well as cards: switch with the buttons next to Refresh (your choice is remembered). Each row shows the cluster, namespace, pods, version, nodes and health']},
  {v:'1.0.13',items:['<b>Kubeconfig manager</b> (Admin › Kubeconfig, or Kubernetes › Manage kubeconfig): every context with its server, login and when its certificates expire; add a cluster by pasting its kubeconfig (clashing names are renamed for you), update the server URL, CA, client certificate + key or token, rename, delete, test the connection — each change backed up first and restorable',
    '<b>One file per cluster</b>: split a big ~/.kube/config into ~/.kube/configs (Vexora reads that folder automatically and shows the line for your shell); names that kubectl would silently ignore because another file defines them first are flagged',
    'Kubeconfig certificates that expire within 30 days show up in the bell and your alert channels',
    '<b>Nodes</b> list like Lens: CPU, memory, disk and pods bars, roles, taints, kernel, schedulable and conditions, plus a ⋮ menu with Shell, Cordon, Drain, Edit and Delete (CPU / memory show pod requests when metrics-server is missing)',
    'Kubernetes: click the list (or the open row again) to close the details panel',
    '<b>Fixed:</b> the confirmation for importing / restoring / deleting a database backup and for compose up in the editor did not open (since 1.0.10)']},
  {v:'1.0.12',items:['<b>Fixed:</b> in light themes the terminal\'s top bar (tab names, Snippets, Copy on select, Suggestions, split buttons, + New, Minimize) was dark on dark and could not be read']},
  {v:'1.0.11',items:['<b>Traffic map</b> for Kubernetes: Internet → Ingress → Service → pods → the services they call, with live traffic from Cilium Hubble — connections, HTTP requests and status codes, dropped packets and why — or from Prometheus\' Hubble metrics (Kubernetes header › Traffic map)',
    '<b>Traffic map</b> for Docker servers: published ports, compose depends_on, links found in container settings, and the connections open right now between containers, to outside addresses and to containers on your other servers',
    'Click anything on the map to see its pods / containers, what calls it and what it calls, with Logs, Troubleshoot and Open buttons; links found only in settings are dashed, errors and drops are red']},
  {v:'1.0.10',items:['<b>Logs</b>: search Docker, PM2, system journal and Kubernetes pod logs on every server at once — text or regex, time range, errors only, live refresh, stack traces highlighted, export',
    '<b>Pod troubleshooter</b>: why pods crash, run out of memory, cannot pull their image, miss a ConfigMap / Secret or cannot be scheduled — with the evidence, the last run\'s logs and what to do (Kubernetes header › Troubleshoot)',
    '<b>Alerts</b> go to Telegram, Slack, Discord or any webhook; <b>maintenance mode</b> silences a server for a while; websites down, SSL certificates expiring and disks filling up are alerts too',
    '<b>Monitors</b>: websites, APIs (status, response time, a word on the page) and SSL certificates, checked from this computer or through one of your servers',
    '<b>Metrics</b>: CPU, memory and disk history for 7 days with charts, and a forecast of when a disk will be full',
    '<b>Security</b>: a read-only check of every server — firewall, public ports, failed SSH logins, pending security updates, reboot needed, SSH settings, risky containers — with a score and how to fix each finding',
    '<b>Backups</b>: PostgreSQL / MySQL / MongoDB containers, Docker volumes and folders, on a schedule, checked, old ones removed, one-click restore',
    '<b>Infrastructure map</b>: every server, compose project, container, port, PM2 process, cluster, node and namespace on one screen',
    '<b>Ask AI</b> (optional, off until you turn it on): questions about your infrastructure answered from read-only lookups; needs your Anthropic API key and the anthropic Python package',
    '<b>Workflows on a schedule</b> (daily at a time or every N minutes); <b>disk cleanup on all servers at once</b>; <b>big file finder</b> with empty / delete',
    'Compose files are checked before you save them; the sidebar is grouped into sections you can fold']},
  {v:'1.0.9',items:['<b>Dashboard</b>: the Docker and PM2 cards now list what needs attention — crashed, restarting, unhealthy or stopped containers, errored, restart-looping or stopped PM2 processes — worst first, with Start / Restart on each row and a click to open it; “all running” when nothing is wrong']},
  {v:'1.0.8',items:['<b>Kubernetes</b>: cluster cards show health %, running / pending / failed pods and the last check; <b>favourite</b> clusters (★, shown first) and a Kubernetes version filter; a <b>kubectl terminal</b> per cluster (<code>kubectl</code>, <code>k</code>, <code>helm</code> already set to it); the Overview lists namespaces (pods by state, requests) and nodes (health, CPU / memory, pods); drag column edges to <b>resize</b> them',
    '<b>Ctrl+K does things</b>: <code>restart api</code>, <code>stop redis</code>, <code>ssh prod</code>, <code>logs web</code>, <code>kubectl staging</code>, and opens clusters and pages',
    '<b>Group overview</b> on the servers page: combined CPU, RAM, disk and containers per group',
    '<b>Terminal</b>: <b>Broadcast</b> in split view types into every pane; <b>Snippets</b> types a saved command',
    '<b>Workflows</b>: steps (command on servers, container restart, Kubernetes rollout / scale, wait) run with one click and stop at the first failure',
    '<b>Deployment Center</b>: every compose project (redeploy, up, recreate, several at once) and every Kubernetes deployment (set image, restart, scale, roll back) in one place',
    '<b>Vault</b>: secrets, .env files and certificates encrypted with a master password; SSH keys — list, create, add to a server',
    '<b>Activity</b>: a history of every change made from Vexora (no secrets in it), with CSV export',
    '<b>Smart alerts</b>: your own CPU / RAM / disk limits, crashed or unhealthy containers, failed pods, and desktop notifications from a background check',
    'Server tiles say what is wrong: Offline, SSH refused, Login failed, Unknown host, Host key changed, Not checked']},
  {v:'1.0.7',items:['<b>Fixed:</b> the container list on a server page showed every row as a card with its columns out of line (CPU / MEM moved with the name length)','<b>Disk cleanup</b> is much faster to open: disks and logs show in about a second, Docker and folder sizes fill in as they arrive, and the last result shows at once next time (with a Refresh button)','<b>Fixed:</b> when several parts needed the sudo password at the same time, only one could be answered and the rest waited forever; now one password dialog serves them all','Volumes tab: the summary line has its padding back']},
  {v:'1.0.6',items:['<b>Fixed:</b> after collapsing or resizing the sidebar, going full screen or changing the split, the terminal kept its old width, so long or pasted lines wrapped too early; it now refits and tells the server the new size']},
  {v:'1.0.5',items:['Kubernetes: <b>choose the columns</b> of each list (⋮ in the table header; remembered per kind)','Pods: a <b>Containers</b> column with a square per container, a <b>warning icon</b> with the reason (crash, error, not ready, restarts) and a QoS column','Namespace, Node and Controlled by are <b>links</b>: filter to that namespace, open the node or the owner (ReplicaSet, Job…)','The pages of the open section as <b>tabs above the list</b>; sidebar groups fold; <b>custom resources</b> listed in the sidebar by API group','New lists: Replication Controllers, Endpoint Slices, Leases, Runtime Classes, Mutating / Validating Webhooks','<b>Fixed:</b> double-clicking a folder in a pod\'s (or node\'s) Files tab only selected it']},
  {v:'1.0.4',items:['Releases are published only when every installer (Ubuntu, Windows, macOS) built successfully']},
  {v:'1.0.3',items:['<b>Fixed:</b> with the status check off, a click anywhere on the Docker / PM2 page (a server, Check all now, Import / Export…) opened Settings','<b>Fixed:</b> opening a cluster or server from the dashboard showed the dashboard under the tab','The <b>alerts bell</b> opens a list of the alerts (click one to open that server or cluster) and refreshes it','The sidebar can be <b>resized</b>: drag its right edge (narrow it to collapse to icons, double-click for the default width); the counts and the subtitle are gone for a cleaner look','System overview explains when there are no metrics yet and offers <b>Check all now</b>','Narrow windows: page buttons wrap under the title and the search box no longer overflows']},
  {v:'1.0.2',items:['Dashboard and Kubernetes page no longer <b>flicker</b>: the page is redrawn only when something changed, keeps its scroll position, and Refresh keeps the last cluster answers on screen until the new ones arrive']},
  {v:'1.0.1',items:['New <b>Dashboard</b>: servers, containers, clusters and PM2 at a glance with trends, a system overview (CPU / RAM / disk across your servers), the busiest servers, your recent actions, and alerts (offline servers, full disks, unreachable clusters, errored PM2 processes)','New <b>sidebar</b> navigation (collapse it to icons with the button at the bottom), a bigger search, an alerts bell, a dark / light switch and full screen in the top bar','<b>Kubernetes clusters</b> redesigned: provider badge (EKS, GKE, AKS, RKE2, K3s…), short cluster names instead of long ARNs, a nodes bar, and a short status (Limited access, Timed out, Unreachable — the full message on hover) instead of a red paragraph; a summary above the cards filters by status','Clusters where you may not list nodes show as <b>Limited access</b> with their version, not as an error','Home page: one header style on every page, group avatars with a health bar, a clear banner when the status check is off, and server addresses instead of “Not checked” on every tile','Clearer empty pages (e.g. a server with no containers)']},
  {v:'1.0.0',items:['<b>Adheera is now Vexora</b> — new name, new logo, same app. Your servers, groups, settings, tabs, shortcuts and database backups carry over automatically','A cleaner look: the Vexora colours, a calmer background, grouped server tools, one style for empty pages, a welcome page on first start, and section links in Settings','The <code>vexora</code> and <code>vexora-ui</code> commands replace <code>adheera</code> / <code>adheera-ui</code>; the old commands and <code>ADHEERA_*</code> variables still work','New home: <b>github.com/vishal-9878/vexora</b>']},
  {v:'0.6.9',items:['<b>Move a group</b> into another group (or back to the top level): open the group → <b>Move to…</b>. Its servers and subgroups go with it']},
  {v:'0.6.8',items:['Kubernetes <b>node shell</b> fixed: it no longer fails with “container … is not available” (the helper pod now starts first, then the shell connects to it, like Lens)']},
  {v:'0.6.7',items:['Servers are <b>sorted by name</b> automatically (A→Z, web-2 before web-10)']},
  {v:'0.6.6',items:['<b>Subgroups inside subgroups</b>: nest groups up to 10 levels deep (Production › India › Mumbai …); the header shows the full path and Move to… shows the whole tree','Server tiles show the <b>full server name</b> (long names wrap instead of being cut off); the ⋯ menu now appears on the tile corner']},
  {v:'0.6.5',items:['Select servers → <b>Move to…</b> is now a proper menu: it no longer jumps into whatever group the mouse passes over (the page refresh used to break the open dropdown)']},
  {v:'0.6.4',items:['<b>Kubernetes namespaces</b>: search the namespace list, and tick <b>several namespaces</b> at once (click a name for just that one)','Code editors: the <b>selection is clearly visible</b> now, and the same text elsewhere in the file gets a soft highlight']},
  {v:'0.6.3',items:['<b>Kubernetes: Files</b> tab for pods and nodes — browse, <b>drag &amp; drop</b> files and folders to upload, download, rename, delete, and <b>copy / cut / paste</b> (<kbd>Ctrl</kbd> <kbd>C</kbd> / <kbd>X</kbd> / <kbd>V</kbd>, or drag onto a folder); <kbd>Ctrl</kbd> <kbd>V</kbd> with a file or screenshot uploads it']},
  {v:'0.6.2',items:['<b>Find &amp; replace</b> in the compose editor, file editor and Kubernetes YAML: <kbd>Ctrl</kbd> <kbd>F</kbd> (Enter / Shift+Enter jump between matches, match case, regex), <kbd>Ctrl</kbd> <kbd>H</kbd> to replace one or all','<b>Duplicate tab</b>: open the same server (or cluster) in two or more tabs to do two things side by side — right-click a tab → Duplicate, <kbd>Ctrl</kbd> <kbd>Shift</kbd> <kbd>D</kbd>, or <b>Another tab</b> in the + picker; right-click also closes other tabs / tabs to the right']},
  {v:'0.6.0',items:['<b>dctl is now Adheera</b> — new name, same app. Your servers, settings, tabs, shortcuts and database backups carry over automatically','The <code>adheera</code> and <code>adheera-ui</code> commands replace <code>dctl</code> / <code>dctl-ui</code>; the old commands and <code>DCTL_*</code> variables still work','Installers upgrade an existing dctl install (apt, Homebrew, Windows setup, install script)']},
  {v:'0.5.3',items:['<b>Cluster tabs</b>: open several Kubernetes clusters at once, each in its own tab like servers (click a cluster; Ctrl+click or middle-click opens it in the background; <b>+</b> on the tab bar lists clusters)']},
  {v:'0.5.2',items:['New background: <b>Space journey</b> — Vexora is a spaceship flying through the galaxy while new planets (ringed gas giants, earth-like, icy, rocky, lava, alien) come by; it replaces the Planet style',
    'The bright grid that followed the mouse is gone']},
  {v:'0.5.1',items:['Kubernetes <b>node shell</b>: a root shell on any node (a short-lived privileged pod, deleted when you exit), like Lens',
    'New background animations: <b>Solar system</b> and <b>Planet</b> (Settings → Appearance)']},
  {v:'0.5.0',items:['<b>Kubernetes page</b> (Lens-like): clusters from your kubeconfig or from servers over SSH (kubectl / k3s / microk8s)',
    'Overview, all resource kinds and CRDs, describe, YAML edit, events, pod logs and <b>shell into pods</b>, scale, rollout restart, CronJob run, node cordon / drain',
    'Port forwarding, <b>Helm</b> releases (values, history, rollback), create from YAML, protected clusters','Shortcut <kbd>g</kbd> <kbd>k</kbd> opens it']},
  {v:'0.4.26',items:['<b>Theme gallery</b>: Nord, Dracula, Tokyo Night, Catppuccin, Gruvbox, Solarized Dark / Light (Settings → Appearance)',
    '<b>Home widgets</b>: servers online, servers that need attention, containers, the busiest servers',
    '<b>Files</b>: drop files or whole folders anywhere on the Files window (or onto a folder); new <b>Folder</b> upload button',
    '<b>Files</b>: permissions & owner editor (🔒 on each row) with presets, recursive and “web server” mode',
    '<b>Keyboard shortcuts</b>: press <kbd>?</kbd> to see them; change the single-key ones',
    '<b>Split terminal</b>: see 2 or 4 terminals at once (buttons at the top of the terminal panel)','This <b>What\'s new</b> window (also in Settings → About)']},
  {v:'0.4.25',items:['New background animations: <b>Aurora, Fireflies, Flow, Galaxy</b>']},
  {v:'0.4.24',items:['<b>SQL query runner</b> in Databases (read-only unless you allow changes)','<b>Restore</b> a backup into its database, or a whole dump','<b>Dangerous command guard</b> in Run command, terminal and SQL']},
  {v:'0.4.23',items:['Group <b>colour & emoji</b>','<b>Drag & drop</b> servers into groups, reorder groups','<b>Select</b> several servers and change them together','<b>Port forward</b> (tunnels) from the server menu','<b>App lock</b> with a PIN']},
  {v:'0.4.22',items:['Choose the <b>background animation</b> style in Settings']},
  {v:'0.4.21',items:['<b>Subgroups</b> inside groups']},
];
function openWhatsNew(list,manual){if(!list.length)return;
  modal(`<h3><span class="bigic" style="width:36px;height:36px;border-radius:11px">${ic('bolt',18)}</span> What's new in Vexora</h3>
   <div class="wnlist">${list.map((r,i)=>`<div class="wnv"><div class="wnh"><b>v${esc(r.v)}</b>${i===0&&!manual?' <span class="tag">new</span>':''}</div><ul>${r.items.map(x=>`<li>${x}</li>`).join('')}</ul></div>`).join('')}</div>
   <div class="row end" style="margin-top:12px"><button class="btn primary" id="mno">Got it</button></div>`,'wide');
  $('#mno').onclick=closeModal;try{localStorage.setItem('vexora.seen',WHATSNEW[0].v)}catch(_){}}
if(!EMBED)setTimeout(function wn(){let seen;try{seen=localStorage.getItem('vexora.seen')}catch(_){return}
  if(seen===WHATSNEW[0].v)return;
  if(seen===null){try{localStorage.setItem('vexora.seen',WHATSNEW[0].v)}catch(_){}return}   // first start: nothing is "new" yet
  if(LOCKUI||!$('#modal').classList.contains('hidden')){setTimeout(wn,3000);return}
  const i=WHATSNEW.findIndex(r=>r.v===seen);openWhatsNew(WHATSNEW.slice(0,i<0?1:Math.min(i,4)))},2500);
const WT={tabs:[],cur:null,n:0};
function wtSave(){try{localStorage.setItem('vexora.tabs',JSON.stringify({tabs:WT.tabs.map(t=>({server:t.server,page:t.page})),cur:WT.tabs.findIndex(t=>t.id===WT.cur)}))}catch(_){}}
function wtOpen(server,page,activate=true,go,dup){if(EMBED)return parent.wtOpen(server,page||S.page,activate,go,dup);page=page||S.page;
  let t=dup?null:WT.tabs.find(x=>x.server===server&&x.page===page);
  if(!t){t={id:++WT.n,server,page,frame:null,go};const after=dup&&WT.tabs.map(x=>x.server===server&&x.page===page).lastIndexOf(true);
    if(after>=0&&after!==false)WT.tabs.splice(after+1,0,t);else WT.tabs.push(t);wtSave()}
  else if(go){if(t.frame){try{t.frame.contentWindow.wtGoto(go)}catch(_){}}else t.go=go}
  if(activate)wtShow(t.id);else{wtRender();toast(`Opened <b>${esc(server)}</b> in a new tab`,'ok',2000)}return t}
function wtShow(id){const t=WT.tabs.find(x=>x.id===id)||null;WT.cur=t?t.id:null;
  if(t&&!t.frame){t.frame=document.createElement('iframe');
    t.frame.src=`/?embed=1&page=${t.page}&server=${encodeURIComponent(t.server)}`+Object.entries(t.go||{}).map(([k,v])=>`&${k}=${encodeURIComponent(v)}`).join('');t.go=null;$('#wframes').appendChild(t.frame)}
  WT.tabs.forEach(x=>{if(!x.frame)return;x.frame.style.display=x===t?'':'none';try{x.frame.contentWindow.wtActive&&x.frame.contentWindow.wtActive(x===t)}catch(_){}});
  document.body.classList.toggle('intab',!!t);$('#wframes').classList.toggle('hidden',!t);
  if(t)stopLive();else if(S.view==='list'&&$('#flive').checked&&!S.liveTimer)startLive();
  wtRender();wtSave();if(t)setTimeout(()=>{try{t.frame.focus()}catch(_){}},30)}
async function wtClose(id){const i=WT.tabs.findIndex(x=>x.id===id);if(i<0)return;const t=WT.tabs[i];
  try{const w=t.frame&&t.frame.contentWindow;if(w&&w.dirty&&(w.dirty()||w.edDirty())&&!await confirmBox(`The <b>${esc(t.server)}</b> tab has unsaved changes. Close it anyway?`,'Close tab',true))return}catch(_){}
  if(t.frame)t.frame.remove();WT.tabs.splice(i,1);
  if(WT.cur===id){const n=WT.tabs[i]||WT.tabs[i-1];wtShow(n?n.id:null)}else{wtRender();wtSave()}}
// a second (third…) tab of the same server, so two things can be done on it side by side
function wtDup(id){const t=WT.tabs.find(x=>x.id===id);if(!t)return;const n={id:++WT.n,server:t.server,page:t.page,frame:null};
  WT.tabs.splice(WT.tabs.indexOf(t)+1,0,n);wtShow(n.id)}
function wtCloseMany(keep,right){const i=WT.tabs.findIndex(x=>x.id===keep);if(i<0)return;
  (async()=>{for(const t of WT.tabs.filter((x,j)=>x.id!==keep&&(!right||j>i)))await wtClose(t.id);wtShow(keep)})()}
function wtMenu(id,x,y){document.querySelector('.wtmenu')?.remove();const t=WT.tabs.find(v=>v.id===id);if(!t)return;
  const i=WT.tabs.indexOf(t),m=document.createElement('div');m.className='wtmenu';
  m.innerHTML=`<button data-m="dup">${ic('copy',13)} Duplicate tab <kbd>Ctrl Shift D</kbd></button><div class="wtsep"></div>
    <button data-m="close">${ic('x',13)} Close tab</button><button data-m="others" ${WT.tabs.length<2?'disabled':''}>Close other tabs</button>
    <button data-m="right" ${i>=WT.tabs.length-1?'disabled':''}>Close tabs to the right</button>`;
  document.body.appendChild(m);const r=m.getBoundingClientRect();m.style.left=Math.min(x,innerWidth-r.width-8)+'px';m.style.top=Math.min(y,innerHeight-r.height-8)+'px';
  const off=e=>{if(!m.contains(e.target)){m.remove();removeEventListener('pointerdown',off,true)}};setTimeout(()=>addEventListener('pointerdown',off,true));
  m.onclick=e=>{const b=e.target.closest('[data-m]');if(!b||b.disabled)return;m.remove();removeEventListener('pointerdown',off,true);
    ({dup:()=>wtDup(id),close:()=>wtClose(id),others:()=>wtCloseMany(id),right:()=>wtCloseMany(id,true)})[b.dataset.m]()}}
window.wtDupFrame=w=>{const t=WT.tabs.find(x=>x.frame&&x.frame.contentWindow===w);if(t)wtDup(t.id)};
window.wtCloseFrame=w=>{const t=WT.tabs.find(x=>x.frame&&x.frame.contentWindow===w);if(t)wtClose(t.id)};
window.wtLabel=(w,server,page)=>{const t=WT.tabs.find(x=>x.frame&&x.frame.contentWindow===w);if(t&&server&&(t.server!==server||t.page!==page)){t.server=server;t.page=page;wtRender();wtSave()}};
function wtRender(){const el=$('#wtabs');el.classList.toggle('hidden',!WT.tabs.length);if(!WT.tabs.length){el.innerHTML='';return}
  const st=n=>{const f=S.fleet.find(x=>x.name===n);return f&&OFF.includes(f.state)?'off':''},kn=c=>{const n=String(c).replace(/^(ctx|ssh):/,'');return n.startsWith('arn:')?n.split('/').pop():n.startsWith('gke_')?n.split('_').pop():n};
  el.innerHTML=`<div class="wt ${WT.cur?'':'on'}" data-wt="0" title="All servers">${ic('server',13)}<b>Servers</b></div>`
    +WT.tabs.map(t=>{const same=WT.tabs.filter(x=>x.server===t.server&&x.page===t.page),no=same.length>1?same.indexOf(t)+1:0;return `<div class="wt ${t.id===WT.cur?'on':''}" data-wt="${t.id}" title="${esc(t.page==='k8s'?kn(t.server):t.server)}${no?' #'+no:''} · ${PGT[t.page]} (right-click: duplicate / close others · middle-click closes)"><span class="d ${t.page==='k8s'?'':st(t.server)}"></span>${ic(t.page==='pm2'?'bolt':t.page==='k8s'?'k8s':'box',12)}<b>${esc(t.page==='k8s'?kn(t.server):t.server)}</b>${(fleetTag(t.server)||{}).c?`<span class="tgd" style="--tg:${tagCol(fleetTag(t.server))}" title="${esc(fleetTag(t.server).l||fleetTag(t.server).c)}"></span>`:''}${no?`<span class="wtno">${no}</span>`:''}<span class="x" data-wx="${t.id}">${ic('x',11)}</span></div>`}).join('')
    +`<span class="wtadd" id="wtadd" title="Open a server in a new tab">${ic('plus',14)}</span>`}
$('#wtabs').addEventListener('click',e=>{const x=e.target.closest('[data-wx]');if(x){e.stopPropagation();return wtClose(+x.dataset.wx)}
  if(e.target.closest('#wtadd'))return wtPick();const t=e.target.closest('[data-wt]');if(t)wtShow(+t.dataset.wt||null)});
$('#wtabs').addEventListener('contextmenu',e=>{const t=e.target.closest('[data-wt]');if(t&&+t.dataset.wt){e.preventDefault();wtMenu(+t.dataset.wt,e.clientX,e.clientY)}});
$('#wtabs').addEventListener('auxclick',e=>{const t=e.button===1&&e.target.closest('[data-wt]');if(t&&+t.dataset.wt){e.preventDefault();wtClose(+t.dataset.wt)}});
async function wtPick(){if(S.page==='k8s'&&!EMBED)return wtPickK8s();let list=S.fleet;if(S.layoutPage!==S.page||!list.length){try{const j=await api('/api/servers',{page:S.page});applyPage(j);list=S.fleet}catch(e){toast(esc(e.message),'bad');return}}
  modal(`<h3>${ic('plus',18)} Open a server in a new tab</h3><div class="search" style="margin:8px 0"><span>${ic('search',14)}</span><input id="wtq" placeholder="Filter servers…" autocomplete="off"></div>
    <div id="wtl" class="fblist" style="max-height:50vh"></div><div class="row end" style="margin-top:10px"><button class="btn ghost" id="mno">Close</button></div>`);
  const draw=()=>{const q=$('#wtq').value.toLowerCase();$('#wtl').innerHTML=list.filter(s=>!q||(s.name+' '+(s.host||'')).toLowerCase().includes(q)).map(s=>
    `<div class="dbrow" data-pick="${esc(s.name)}" style="cursor:pointer;grid-template-columns:14px minmax(140px,1fr) auto"><span class="d" style="width:8px;height:8px;border-radius:50%;background:${OFF.includes(s.state)?'var(--bad)':'var(--ok)'}"></span><span><b>${esc(s.name)}</b> <span class="dim small mono">${esc(s.host||'')}</span></span>${WT.tabs.some(t=>t.server===s.name&&t.page===S.page)?`<button class="btn ghost sm" data-dup="${esc(s.name)}" title="Open one more tab of this server">${ic('plus',12)} Another tab</button>`:'<span></span>'}</div>`).join('')||'<div class="mut small" style="padding:12px">No servers</div>'};
  draw();$('#wtq').oninput=draw;$('#wtq').focus();$('#mno').onclick=closeModal;
  $('#wtq').onkeydown=e=>{if(e.key==='Enter'){const f=$('#wtl [data-pick]');if(f)f.click()}};
  $('#wtl').onclick=e=>{const d=e.target.closest('[data-dup]');if(d){e.stopPropagation();closeModal();return wtOpen(d.dataset.dup,S.page,true,null,true)}
    const r=e.target.closest('[data-pick]');if(r){closeModal();wtOpen(r.dataset.pick)}}}
async function wtPickK8s(){let cl;try{cl=(await api('/api/k8s_clusters')).clusters.filter(c=>!c.hidden)}catch(e){toast(esc(e.message),'bad');return}
  const kn=n=>n.startsWith('arn:')?n.split('/').pop():n.startsWith('gke_')?n.split('_').pop():n;
  modal(`<h3>${ic('plus',18)} Open a cluster in a new tab</h3><div class="search" style="margin:8px 0"><span>${ic('search',14)}</span><input id="wtq" placeholder="Filter clusters…" autocomplete="off"></div>
    <div id="wtl" class="fblist" style="max-height:50vh"></div><div class="row end" style="margin-top:10px"><button class="btn ghost" id="mno">Close</button></div>`);
  const draw=()=>{const q=$('#wtq').value.toLowerCase();$('#wtl').innerHTML=cl.filter(c=>!q||(c.name+' '+c.sub).toLowerCase().includes(q)).map(c=>
    `<div class="dbrow" data-pick="${esc(c.id)}" style="cursor:pointer;grid-template-columns:18px minmax(140px,1fr) auto">${ic('k8s',14)}<span><b>${esc(kn(c.name))}</b> <span class="dim small">${esc(c.sub)}</span></span>${WT.tabs.some(t=>t.page==='k8s'&&t.server===c.id)?`<button class="btn ghost sm" data-dup="${esc(c.id)}" title="Open one more tab of this cluster">${ic('plus',12)} Another tab</button>`:'<span></span>'}</div>`).join('')||'<div class="dim" style="padding:14px">No clusters</div>'};
  draw();$('#wtq').oninput=draw;$('#wtq').focus();$('#mno').onclick=closeModal;
  $('#wtl').onclick=e=>{const d=e.target.closest('[data-dup]');if(d){e.stopPropagation();closeModal();return wtOpen(d.dataset.dup,'k8s',true,null,true)}
    const r=e.target.closest('[data-pick]');if(r){closeModal();wtOpen(r.dataset.pick,'k8s')}}}
function wtRestore(){let v;try{v=JSON.parse(localStorage.getItem('vexora.tabs'))}catch(_){}if(!v||!Array.isArray(v.tabs))return;
  v.tabs.forEach(t=>{if(t&&t.server)WT.tabs.push({id:++WT.n,server:String(t.server),page:['pm2','k8s'].includes(t.page)?t.page:'docker',frame:null})});
  wtRender();const c=WT.tabs[v.cur];if(c)wtShow(c.id)}

const TAGC={red:'#ff4d6d',orange:'#ff9a4d',yellow:'#f5c518',green:'#22c98e',blue:'#4f8bff',purple:'#a855f7',gray:'#8a8fa8'};
function tagCol(t){return t&&t.c?TAGC[t.c]:'var(--mut)'}
function tagChip(t){if(!t||(!t.c&&!t.l))return'';return t.l?`<span class="tlabel" style="--tg:${tagCol(t)}">${esc(t.l)}</span>`:`<span class="tlabel dot" style="--tg:${tagCol(t)}"></span>`}
function fleetTag(n){const f=S.fleet.find(x=>x.name===n);return f&&f.tag}

