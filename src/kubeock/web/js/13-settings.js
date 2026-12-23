// ---------- settings ----------
const THEMES=[{"id": "dark", "name": "Dark", "light": false, "bg": "#06070c", "pn": "#141724", "fg": "#eceef6", "a1": "#7c5cff", "a2": "#00d4ff", "pal": false}, {"id": "light", "name": "Light", "light": true, "bg": "#eef0f6", "pn": "#ffffff", "fg": "#161925", "a1": "#7c5cff", "a2": "#00d4ff", "pal": false}, {"id": "system", "name": "Same as system", "light": false, "bg": "#06070c", "pn": "#eef0f6", "fg": "#8a8fa8", "a1": "#7c5cff", "a2": "#00d4ff", "pal": false}, {"id": "nord", "name": "Nord", "light": false, "bg": "#242933", "pn": "#2e3440", "fg": "#eceff4", "a1": "#88c0d0", "a2": "#81a1c1", "pal": true}, {"id": "dracula", "name": "Dracula", "light": false, "bg": "#1d1e26", "pn": "#282a36", "fg": "#f8f8f2", "a1": "#bd93f9", "a2": "#ff79c6", "pal": true}, {"id": "tokyo", "name": "Tokyo Night", "light": false, "bg": "#13131a", "pn": "#1a1b26", "fg": "#c0caf5", "a1": "#7aa2f7", "a2": "#bb9af7", "pal": true}, {"id": "catppuccin", "name": "Catppuccin", "light": false, "bg": "#11111b", "pn": "#1e1e2e", "fg": "#cdd6f4", "a1": "#cba6f7", "a2": "#89b4fa", "pal": true}, {"id": "gruvbox", "name": "Gruvbox", "light": false, "bg": "#1d2021", "pn": "#282828", "fg": "#ebdbb2", "a1": "#fe8019", "a2": "#fabd2f", "pal": true}, {"id": "solarized", "name": "Solarized Dark", "light": false, "bg": "#00212b", "pn": "#002b36", "fg": "#e4ddc8", "a1": "#268bd2", "a2": "#2aa198", "pal": true}, {"id": "solarized-light", "name": "Solarized Light", "light": true, "bg": "#f4ecd6", "pn": "#fdf6e3", "fg": "#073642", "a1": "#268bd2", "a2": "#2aa198", "pal": true}];
const ACCC={brand:'linear-gradient(135deg,#4b3be6,#1ea7ff)',violet:'#7c5cff',blue:'#3b82f6',green:'#10b981',orange:'#f97316',pink:'#ec4899',teal:'#14b8a6'};
function applyLook(theme,accent){const R=document.documentElement;if(theme)R.dataset.theme=theme;if(accent)R.dataset.accent=accent;
  document.querySelectorAll('iframe').forEach(f=>{try{const d=f.contentDocument.documentElement;if(theme)d.dataset.theme=theme;if(accent)d.dataset.accent=accent}catch(_){}});
  if(window.FX&&FX.recolor)setTimeout(()=>FX.recolor(),30)}

async function lockSettings(){const el=$('#st_lock');if(!el)return;
  try{LOCKCFG=await api('/api/lock',{})}catch(_){}lockBtn();const L=LOCKCFG;
  const idleIn=`<input id="lk_idle" type="number" min="0" max="1440" value="${L.idle}" style="width:80px"> <span class="dim small">minutes without using Kubeock (0 = only when Kubeock starts)</span>`;
  if(!L.enabled){el.innerHTML=`<div class="dim small">Off. With a PIN, Kubeock asks for it when it starts, after some idle minutes, and when you press the ${ic('lock',11)} button in the header.</div>
    <div class="two" style="grid-template-columns:1fr 1fr;margin-top:6px"><div><label>New PIN</label><input id="lk_p1" type="password" autocomplete="new-password" placeholder="4 or more characters"></div><div><label>Repeat PIN</label><input id="lk_p2" type="password" autocomplete="new-password"></div></div>
    <div class="srow"><span>Lock after</span>${idleIn}</div>
    <div class="row end" style="margin-top:8px"><span id="lk_err" class="err grow"></span><button class="btn sm primary" id="lk_set">${ic('lock',13)} Turn on app lock</button></div>`;
    $('#lk_set').onclick=async()=>{const a=$('#lk_p1').value,b=$('#lk_p2').value;$('#lk_err').textContent='';
      if(a!==b){$('#lk_err').textContent='The two PINs are different';return}
      try{LOCKCFG=await api('/api/lock',{op:'set',pin:a,idle:+$('#lk_idle').value});lastAct=Date.now();toast(`${ic('lock',14)} App lock is on`,'ok');lockSettings()}catch(e){$('#lk_err').textContent=e.message}};
    return}
  el.innerHTML=`<div class="small"><span style="color:var(--ok)">●</span> <b>On.</b> <span class="dim">PIN hash in <code>${esc(L.file||'lock.json')}</code></span></div>
    <div class="srow"><span>Lock after</span>${idleIn}</div>
    <div class="two" style="grid-template-columns:1fr 1fr 1fr;margin-top:6px"><div><label>Current PIN</label><input id="lk_old" type="password" autocomplete="current-password"></div>
      <div><label>New PIN <span class="dim">(to change)</span></label><input id="lk_p1" type="password" autocomplete="new-password"></div><div><label>Repeat new PIN</label><input id="lk_p2" type="password" autocomplete="new-password"></div></div>
    <div class="row end" style="margin-top:8px;gap:8px"><span id="lk_err" class="err grow"></span><button class="btn sm ghost" id="lk_off" style="color:var(--bad)">Turn off</button><button class="btn sm" id="lk_chg">${ic('check',13)} Change PIN</button><button class="btn sm" id="lk_now">${ic('lock',13)} Lock now</button></div>`;
  let it;$('#lk_idle').oninput=e=>{clearTimeout(it);it=setTimeout(async()=>{const v=+e.target.value;if(v>=0&&v<=1440){try{LOCKCFG=await api('/api/lock',{op:'idle',idle:v})}catch(err){toast(esc(err.message),'bad')}}},600)};
  $('#lk_chg').onclick=async()=>{const a=$('#lk_p1').value,b=$('#lk_p2').value;$('#lk_err').textContent='';
    if(!a){$('#lk_p1').focus();return}if(a!==b){$('#lk_err').textContent='The two new PINs are different';return}
    try{LOCKCFG=await api('/api/lock',{op:'set',old:$('#lk_old').value,pin:a,idle:+$('#lk_idle').value});toast('PIN changed','ok');lockSettings()}catch(e){$('#lk_err').textContent=e.message}};
  $('#lk_off').onclick=async()=>{$('#lk_err').textContent='';if(!$('#lk_old').value){$('#lk_err').textContent='Type the current PIN to turn it off';$('#lk_old').focus();return}
    try{LOCKCFG=await api('/api/lock',{op:'off',old:$('#lk_old').value});toast('App lock is off','ok');lockSettings()}catch(e){$('#lk_err').textContent=e.message}};
  $('#lk_now').onclick=()=>{closeModal();lockNow()}}
// a sticky row of section links at the top of a long dialog (Settings): click to jump, the visible one is highlighted
function setNav(box){const secs=[...box.querySelectorAll('.sset')].filter(x=>x.querySelector('h4'));if(secs.length<3)return;
  const nav=document.createElement('nav');nav.className='snav';
  nav.innerHTML=secs.map((x,i)=>{const h=x.querySelector('h4'),t=h.textContent.trim();return `<button data-sn="${i}" title="${esc(t)}">${(h.querySelector('svg')||{}).outerHTML||''}${esc(t.length>12?t.split(' ')[0]:t)}</button>`}).join('');
  secs[0].before(nav);const sc=box;
  nav.onclick=e=>{const b=e.target.closest('[data-sn]');if(!b)return;const t=secs[+b.dataset.sn];sc.scrollTo({top:t.offsetTop-nav.offsetHeight-14,behavior:'smooth'})};
  const mark=()=>{let cur=0;secs.forEach((x,i)=>{if(x.offsetTop-nav.offsetHeight-30<=sc.scrollTop)cur=i});if(sc.scrollTop+sc.clientHeight>=sc.scrollHeight-4)cur=secs.length-1;
    nav.querySelectorAll('[data-sn]').forEach((b,i)=>b.classList.toggle('on',i===cur))};
  sc.addEventListener('scroll',mark,{passive:true});mark()}
async function openSettings(){
  let j,df;try{[j,df]=await Promise.all([api('/api/settings',{}),api('/api/defaults',{})])}catch(e){toast(esc(e.message),'bad');return}
  const st=j.settings,d=df.defaults||{},keep=new Set(j.keep);
  let names=[...new Set([...(S.known||[]).map(k=>k.name),...S.fleet.map(s=>s.name)])];
  if(!names.length){try{const r=await api('/api/servers',{page:S.page});names=(r.known||[]).map(k=>k.name)}catch(_){}}
  const seg=(id,cur,opts)=>`<div class="seg" id="${id}">${opts.map(([v,l])=>`<button data-v="${v}" class="${v===cur?'on':''}">${l}</button>`).join('')}</div>`;
  modal(`<div class="form"><h3><span class="bigic" style="width:36px;height:36px;border-radius:11px">${ic('cog',18)}</span> Settings</h3>
    <div class="sset"><h4>${ic('cog',15)} Appearance</h4>
      <div class="small mut" style="margin:2px 0 6px">Theme</div>
      <div class="thgal" id="st_theme">${THEMES.map(t=>`<button class="thc ${t.id===st.theme?'on':''}" data-v="${t.id}" title="${esc(t.name)}">
        <span class="thp" style="background:${t.id==='system'?`linear-gradient(135deg,${t.bg} 50%,${t.pn} 50%)`:t.bg}"><i style="background:${t.id==='system'?'transparent':t.pn}"><b style="background:${t.fg}"></b><b style="background:${t.fg};width:40%;opacity:.5"></b><em style="background:linear-gradient(90deg,${t.a1},${t.a2})"></em></i></span>
        <span class="thn">${esc(t.name)}</span></button>`).join('')}</div>
      <div class="srow"><span>Accent colour</span><div class="swrow" id="st_acc"><button class="sw thsw ${st.accent==='theme'?'on':''} ${(THEMES.find(t=>t.id===st.theme)||{}).pal?'':'hidden'}" data-acc="theme" title="The theme's own colours" style="--tg:linear-gradient(135deg,${(THEMES.find(t=>t.id===st.theme)||THEMES[0]).a1},${(THEMES.find(t=>t.id===st.theme)||THEMES[0]).a2})"></button>${Object.entries(ACCC).map(([k,c])=>`<button class="sw ${k===st.accent?'on':''}" data-acc="${k}" style="--tg:${c}" title="${k==="brand"?"Kubeock":k}"></button>`).join('')}</div></div>
      <div class="srow"><span>Background animation</span>${seg('st_fx',window.FX&&FX.on?FX.mode:'off',[['off','Off'],['network','Network'],['stars','Starfield'],['bubbles','Bubbles'],['aurora','Aurora'],['fireflies','Fireflies'],['flow','Flow'],['galaxy','Galaxy'],['solar','Solar system'],['planet','Space journey']])}</div>
      <div class="dim small" style="margin-top:4px">All of them react to the mouse; click anywhere for a ripple.</div>
      <div class="srow"><span>Home widgets</span><label class="toggle"><input type="checkbox" id="st_wg" ${widgetsOn()?'checked':''}><span></span>servers online, problems, containers and the busiest servers at the top of the home page</label></div></div>
    <div class="sset"><h4>${ic('plus',15)} Defaults for new servers</h4>
      <div class="dim small">Pre-filled in <b>Add server → New server</b>.</div>
      <div class="two" style="grid-template-columns:1fr 2fr 90px;margin-top:6px"><div><label>SSH user</label><input id="st_user" value="${esc(d.user||'')}" placeholder="ubuntu"></div>
        <div><label>Private key file</label><input id="st_key" value="${esc(d.key||'')}" placeholder="~/.ssh/my-key.pem"></div><div><label>Port</label><input id="st_port" value="${esc(d.port||'')}" placeholder="22"></div></div>
      <div class="row end" style="margin-top:8px"><span id="st_derr" class="err grow"></span><button class="btn sm" id="st_dsave">${ic('check',13)} Save defaults</button></div></div>
    <div class="sset"><h4>${ic('plug',15)} Connections</h4>
      <div class="srow" style="margin-top:0"><span>Connect only to what I open</span><label class="toggle"><input type="checkbox" id="st_od" ${OD?'checked':''}><span></span>no status checks, monitoring, alerts or kept connections — only the server / cluster you open is contacted</label></div>
      <div ${OD?'style="display:none"':''}>
      <div class="srow"><span>Check servers on the home page</span><label class="toggle"><input type="checkbox" id="st_hc" ${st.homecheck?'checked':''}><span></span>SSH to every server to show its status</label></div>
      <div class="dim small" style="margin-top:4px">Off: no server is touched until you open it (or press <b>Check all now</b>). Tiles show “Not checked”; search (Ctrl+K) only knows servers you opened.</div>
      </div>
      <div class="srow"><span>Close unused connections after</span><input id="st_idle" type="number" min="5" max="3600" value="${st.idle}" style="width:90px"> <span class="dim small">seconds (servers that are not “Always connected”)</span></div>
      <div ${OD?'style="display:none"':''}><div class="srow" style="margin-top:12px"><span>Always connected</span><span class="dim small grow">these keep one SSH connection open all the time</span>
        <a class="small" id="st_kall" style="cursor:pointer;color:var(--at)">All</a><a class="small" id="st_knone" style="cursor:pointer;color:var(--at)">None</a></div>
      <div class="kplist" id="st_keep">${names.map(n=>`<label><input type="checkbox" data-kp="${esc(n)}" ${keep.has(n)?'checked':''}> <b>${esc(n)}</b>${tagChip(fleetTag(n))}</label>`).join('')||'<div class="dim small" style="padding:10px">No servers yet</div>'}</div></div></div>
    <div class="sset"><h4>${ic('bolt',15)} AI tools (MCP)</h4><div id="st_mcp"></div></div>
    <div class="sset"><h4>${ic('send',15)} Sync to another computer</h4><div id="st_sync"></div></div>
    <div class="sset"><h4>${ic('lock',15)} App lock</h4><div id="st_lock"></div></div>
    <div class="sset"><h4>${ic('info',15)} About</h4>
      <div class="about"><img src="/logo.svg" alt=""><div><div class="about-n">Kube<b class="wmk">ock</b> <span class="about-v">v${esc(j.version||'')}</span></div>
        <div class="small mut">Docker, PM2 &amp; Kubernetes on all your servers — agentless, over SSH.</div>
        <div class="small dim" style="margin-top:2px">Settings in <code>${esc(j.conf)}</code></div></div></div>
      <div class="row" style="gap:8px;margin-top:12px;flex-wrap:wrap"><a class="btn sm" href="https://github.com/vishal-9878/Kubeock" target="_blank" rel="noopener" style="text-decoration:none">${ic('link',13)} GitHub</a><a class="btn sm" href="https://github.com/vishal-9878/Kubeock/issues" target="_blank" rel="noopener" style="text-decoration:none">${ic('alert',13)} Report a problem</a><button class="btn sm" id="st_new">${ic('bolt',13)} What's new</button><button class="btn sm" id="st_keys"><kbd style="font-size:11px">?</kbd> Keyboard shortcuts</button></div></div>
    <div class="row end" style="margin-top:14px"><button class="btn primary" id="mno">Done</button></div></div>`,'stall');
  setNav($('#mbox'));
  const save=async(set)=>{try{await api('/api/settings',{set})}catch(e){toast(esc(e.message),'bad')}};
  $$('#st_theme [data-v]').forEach(b=>b.onclick=()=>{$$('#st_theme [data-v]').forEach(x=>x.classList.toggle('on',x===b));const t=THEMES.find(x=>x.id===b.dataset.v),cur=document.documentElement.dataset.accent;
    const acc=t.pal?'theme':(cur==='theme'?'brand':null),tsw=$('#st_acc .thsw');tsw.classList.toggle('hidden',!t.pal);if(t.pal)tsw.style.setProperty('--tg',`linear-gradient(135deg,${t.a1},${t.a2})`);
    if(acc)$$('#st_acc [data-acc]').forEach(x=>x.classList.toggle('on',x.dataset.acc===acc));
    applyLook(b.dataset.v,acc);save(acc?{theme:b.dataset.v,accent:acc}:{theme:b.dataset.v})});
  $$('#st_acc [data-acc]').forEach(b=>b.onclick=()=>{$$('#st_acc [data-acc]').forEach(x=>x.classList.toggle('on',x===b));applyLook(null,b.dataset.acc);save({accent:b.dataset.acc})});
  $$('#st_fx [data-v]').forEach(b=>b.onclick=()=>{$$('#st_fx [data-v]').forEach(x=>x.classList.toggle('on',x===b));if(!window.FX)return;
    if(b.dataset.v==='off')FX.set(false);else{FX.setMode(b.dataset.v);if(!FX.on)FX.set(true)}});
  lockSettings();mcpSettings();if(typeof syncSettings==='function')syncSettings();
  $('#st_new').onclick=()=>{closeModal();openWhatsNew(WHATSNEW.slice(0,6),true)};$('#st_keys').onclick=()=>{closeModal();openKeys()};
  $('#st_wg').onchange=e=>{try{localStorage.setItem('kubeock.widgets',e.target.checked?'1':'0')}catch(_){}if(S.view==='home')renderHome(true)};
  $('#st_od').onchange=async e=>{await save({ondemand:e.target.checked});toast(e.target.checked?'Kubeock now connects only to what you open — reloading…':'Status checks and monitoring are back on — reloading…','ok');setTimeout(()=>location.reload(),900)};
  $('#st_hc').onchange=async e=>{HC=e.target.checked;await save({homecheck:HC});document.documentElement.dataset.hc=HC?'1':'0';
    toast(HC?'Home page checks all servers again':'Home page no longer connects to servers by itself','ok');if(S.view==='home'){S.layout=null;loadHome()}};
  let it;$('#st_idle').oninput=e=>{clearTimeout(it);it=setTimeout(()=>{const v=+e.target.value;if(v>=5&&v<=3600)save({idle:v})},600)};
  $('#st_dsave').onclick=async()=>{$('#st_derr').textContent='';try{await api('/api/defaults',{set:true,user:$('#st_user').value.trim(),key:$('#st_key').value.trim(),port:$('#st_port').value.trim()});
      toast('Defaults saved — new servers start with these','ok')}catch(e){$('#st_derr').textContent=e.message}};
  const setKeep=async(n,on)=>{try{await api('/api/keep',{server:n,on});for(const x of S.fleet)if(x.name===n)x.keep=on}catch(e){toast(esc(e.message),'bad')}};
  $('#st_keep').onchange=async e=>{const c=e.target.closest('[data-kp]');if(c){await setKeep(c.dataset.kp,c.checked);if(S.view==='home')renderHome(true)}};
  const bulk=async on=>{for(const c of $$('#st_keep [data-kp]'))if(c.checked!==on){c.checked=on;await setKeep(c.dataset.kp,on)}if(S.view==='home')renderHome(true)};
  $('#st_kall').onclick=()=>bulk(true);$('#st_knone').onclick=()=>bulk(false);
  $('#mno').onclick=closeModal}
if(!EMBED)$('#topset').onclick=openSettings;

// ---------- copy a file / folder to another server ----------
const XF={job:null,timer:null};
function xferOpen(src,full,it,ctr){
  if(XF.job){toast('A copy is already running — wait for it or cancel it','info');return}
  const names=[...new Set([...(S.known||[]).map(k=>k.name),...S.fleet.map(s=>s.name)])];
  let last;try{last=JSON.parse(localStorage.getItem('kubeock.xfer')||'{}')}catch(_){last={}}
  const dst0=ctr?(last.dst&&names.includes(last.dst)?last.dst:src):last.dst&&names.includes(last.dst)&&last.dst!==src?last.dst:(names.find(n=>n!==src)||src);
  const dirFor=n=>{try{return (last.dirs||{})[n]||localStorage.getItem('kubeock.path.'+n)||'~'}catch(_){return '~'}};
  dlg2(`<h3><span class="bigic" style="width:36px;height:36px;border-radius:11px">${ic('send',18)}</span> ${ctr?'Copy out of the container':'Copy to another server'}</h3>
    <div class="form"><div class="note small" style="margin:0 0 4px"><b>${ic(it.type==='dir'?'folder':'file',13)} ${esc(it.name)}</b>${it.type==='dir'?' (whole folder)':it.size!=null?` · ${fmtB(it.size)}`:''}<br><span class="mono dim">${esc(src)}${ctr?` › ${ic('box',11)} ${esc(ctr)}`:''}:${esc(full)}</span></div>
    <label>To server</label><select id="xf_dst" style="width:100%">${names.map(n=>`<option ${n===dst0?'selected':''}>${esc(n)}</option>`).join('')}</select>
    <label>Into folder</label><input id="xf_dir" class="mono" spellcheck="false" value="${esc(dirFor(dst0))}" placeholder="~/backups   or   /var/www">
    <div id="xf_info" class="small" style="margin-top:10px;min-height:20px"></div>
    <div class="note small" style="margin-top:8px">${ctr?`Any server works, also <b>${esc(src)}</b> itself (container → host folder). `:''}Data goes <b>${esc(src)} → this computer → server</b>, nothing is stored on this computer. Owner and permissions follow the target folder; file modes are kept.</div></div>
    <div class="row end" style="margin-top:12px"><button class="btn ghost" id="d2no">Cancel</button><button class="btn" id="xf_chk">Check</button><button class="btn primary" id="xf_go" disabled>${ic('send',14)} Copy</button></div>`);
  let chk=null,seq=0;
  const check=async()=>{const me=++seq,dst=$('#xf_dst').value,dir=$('#xf_dir').value.trim()||'~';chk=null;$('#xf_go').disabled=true;
    $('#xf_info').innerHTML='<span class="spin"></span> checking both servers…';
    try{const j=await api('/api/xcheck',{server:src,path:full,dst,dir,c:ctr||'',kind:it.type,size:it.type==='file'?it.size:null});if(me!==seq||!$('#xf_info'))return;chk=j;
      const big=j.src.size!=null&&j.dst.free!=null&&j.src.size>j.dst.free;
      $('#xf_info').innerHTML=`<div>${ic('check',13)} <b>${esc(j.name)}</b> ${j.src.size!=null?`(${fmtB(j.src.size)})`:''} → <span class="mono">${esc(dst)}:${esc(j.dst.path.replace(/\/$/,''))}/${esc(j.name)}</span></div>
        ${j.src.sudo||j.dst.sudo?`<div class="dim">${ic('lock',11)} uses sudo on ${[j.src.sudo&&esc(src),j.dst.sudo&&esc(dst)].filter(Boolean).join(' and ')}</div>`:''}
        ${j.dst.free!=null?`<div class="${big?'bad':'dim'}">${fmtB(j.dst.free)} free there${big?' — not enough space':''}</div>`:''}
        ${j.dst.exists?`<div class="warn" style="color:var(--warn)">${ic('alert',13)} ${j.dst.exists===j.src.kind?(j.src.kind==='dir'?'A folder with this name is already there — copying <b>merges</b> into it and replaces files with the same name.':'A file with this name is already there — it will be <b>replaced</b>.'):`A ${j.dst.exists} with this name is already there, so this can't be copied.`}</div>`:''}`;
      $('#xf_go').disabled=big||(j.dst.exists&&j.dst.exists!==j.src.kind);
      $('#xf_go').innerHTML=j.dst.exists?`${ic('send',14)} ${j.src.kind==='dir'?'Merge':'Replace'}`:`${ic('send',14)} Copy`;
      $('#xf_go').classList.toggle('danger',!!j.dst.exists);$('#xf_go').classList.toggle('primary',!j.dst.exists)}
    catch(e){if(me===seq&&$('#xf_info'))$('#xf_info').innerHTML=`<span style="color:var(--bad)">${esc(e.message)}</span>`}};
  $('#xf_dst').onchange=()=>{$('#xf_dir').value=dirFor($('#xf_dst').value);check()};
  let t;$('#xf_dir').oninput=()=>{clearTimeout(t);chk=null;$('#xf_go').disabled=true;t=setTimeout(check,700)};
  $('#xf_dir').onkeydown=e=>{if(e.key==='Enter'){clearTimeout(t);check()}};
  $('#xf_chk').onclick=check;$('#d2no').onclick=closeDlg2;
  $('#xf_go').onclick=async()=>{if(!chk)return;const dst=$('#xf_dst').value,dir=chk.dst.path;
    try{last.dst=dst;last.dirs=Object.assign(last.dirs||{},{[dst]:dir});localStorage.setItem('kubeock.xfer',JSON.stringify(last))}catch(_){}
    $('#xf_go').disabled=true;
    try{const j=await api('/api/xfer',{server:src,path:full,dst,dir,c:ctr||'',kind:it.type,size:it.type==='file'?it.size:null,overwrite:!!chk.dst.exists});closeDlg2();xferWatch(j.job,ctr?src+' › '+ctr:src,dst)}
    catch(e){if($('#xf_info'))$('#xf_info').innerHTML=`<span style="color:var(--bad)">${esc(e.message)}</span>`;if($('#xf_go'))$('#xf_go').disabled=false}};
  check()}
function xferWatch(job,src,dst){XF.job=job;
  const box=()=>{let b=$('#xfbox');if(!b){b=document.createElement('div');b.id='xfbox';b.className='xfbox';document.body.appendChild(b)}return b};
  const draw=j=>{if(j.total&&j.done>j.total)j.done=j.state==='running'?Math.min(j.done,j.total*.99):j.total;   // tar adds headers
    const pct=j.total?Math.min(100,j.done/j.total*100):null,sec=Math.max(1,((j.t1||Date.now()/1000)-j.t0)),rate=j.done/sec;
    const left=j.total&&rate>0&&j.state==='running'?Math.max(0,(j.total-j.done)/rate):null;
    box().innerHTML=`<div class="row" style="gap:8px;align-items:center"><b class="grow" style="min-width:0;overflow:hidden;text-overflow:ellipsis;white-space:nowrap">${ic('send',13)} ${esc(j.name)}</b>
      ${j.state==='running'?`<button class="btn ghost sm" id="xfcan">Cancel</button>`:`<button class="icon-btn" id="xfx" title="Close">${ic('x',14)}</button>`}</div>
      <div class="dim small mono" style="margin:2px 0 6px;overflow:hidden;text-overflow:ellipsis;white-space:nowrap">${esc(src)} → ${esc(dst)}:${esc(j.dir)}</div>
      <div class="mbar"><i style="width:${pct==null?100:pct.toFixed(1)}%;${j.state==='done'?'background:var(--ok)':j.state==='running'?'':'background:var(--bad)'}"></i></div>
      <div class="small" style="margin-top:6px">${j.state==='running'?`${fmtB(j.done)}${j.total?' of '+fmtB(j.total):''} · ${fmtB(rate)}/s${left!=null?` · ~${left<60?Math.round(left)+'s':Math.round(left/60)+'m'} left`:''}`
        :j.state==='done'?`<span style="color:var(--ok)">${ic('check',12)} Copied ${fmtB(j.done)} in ${Math.round(sec)}s</span>`:`<span style="color:var(--bad)">${esc(j.error)}</span>`}</div>`;
    const c=$('#xfcan');if(c)c.onclick=()=>api('/api/xfer_status',{job,cancel:true}).catch(()=>{});
    const x=$('#xfx');if(x)x.onclick=()=>box().remove()};
  const tick=async()=>{let j;try{j=await api('/api/xfer_status',{job})}catch(e){clearInterval(XF.timer);XF.job=null;return}
    draw(j);if(j.state!=='running'){clearInterval(XF.timer);XF.job=null;
      if(j.state==='done'){toast(`<b>${esc(j.name)}</b> copied to <b>${esc(dst)}</b>`,'ok');setTimeout(()=>{const b=$('#xfbox');if(b&&!XF.job)b.remove()},8000)}
      else if(j.state==='error')toast(`Copy failed: ${esc(j.error)}`,'bad',9000)}};
  clearInterval(XF.timer);XF.timer=setInterval(tick,1000);tick()}


// AI tools (MCP): Claude Code, Claude Desktop, Cursor... can use Kubeock's read-only tools while the app runs
async function mcpSettings(){const el=$('#st_mcp');if(!el)return;let j;try{j=await api('/api/mcp',{op:'status'})}catch(e){el.innerHTML=`<div class="err small">${esc(e.message)}</div>`;return}
  const cfg=JSON.stringify(j.json,null,2);
  el.innerHTML=`<div class="srow" style="margin-top:0"><span>Let AI clients use Kubeock</span><label class="toggle"><input type="checkbox" id="st_mcpon" ${j.enabled?'checked':''}><span></span>read-only: ${j.tools.length} tools (servers, containers, PM2, clusters, problems, logs, activity) — nothing can be changed</label></div>
    ${j.enabled?`<div class="small mut" style="margin:8px 0 4px">Claude Code — run once in a terminal:</div>
      <div class="mcpcmd"><code>${esc(j.claude_code)}</code><button class="btn ghost sm" data-cpy="${esc(j.claude_code)}">${ic('copy',12)}</button></div>
      <div class="small mut" style="margin:10px 0 4px">Claude Desktop / Cursor / other clients — add to their MCP config:</div>
      <div class="mcpcmd"><pre>${esc(cfg)}</pre><button class="btn ghost sm" data-cpy="${esc(cfg)}">${ic('copy',12)}</button></div>
      <div class="dim small" style="margin-top:6px">Works while Kubeock is open (and unlocked). The data is what Kubeock has seen: with “Connect only to what I open” that is the servers and clusters you opened. Turn it off to cut every client off at once.</div>`
      :'<div class="dim small" style="margin-top:4px">Off: no AI client can reach Kubeock.</div>'}`;
  $('#st_mcpon').onchange=async e=>{try{await api('/api/mcp',{op:e.target.checked?'enable':'disable'});toast(e.target.checked?'AI tools (MCP) on':'AI tools (MCP) off — clients are cut off','ok')}catch(er){toast(esc(er.message),'bad')}mcpSettings()};
  el.onclick=async e=>{const b=e.target.closest('[data-cpy]');if(b){const ok=await clipWrite(b.dataset.cpy);toast(ok?'Copied':'Could not copy',ok?'ok':'bad',1200)}}}

// sync: one encrypted file with the whole setup, to carry to another computer
async function syncSettings(){const el=$('#st_sync');if(!el)return;
  el.innerHTML=`<div class="dim small" style="margin:0 0 8px">One file, encrypted with a password you choose: servers, groups, tags, snippets, workflows, settings, cluster settings and the vault (still locked by its own master password). Not included: the app lock PIN, AI / alert keys, history. No cloud — copy the file any way you like.</div>
    <div class="row" style="gap:8px;flex-wrap:wrap"><input type="password" id="sy_pw" placeholder="Password for the file (8+ characters)" autocomplete="new-password" style="flex:1;min-width:220px">
      <button class="btn sm primary" id="sy_exp">${ic('download',13)} Export</button><button class="btn sm" id="sy_imp">${ic('upload',13)} Import a file…</button><input type="file" id="sy_file" accept=".kbsync,application/json" class="hidden"></div>
    <div id="sy_out" style="margin-top:8px"></div>`;
  const pw=()=>$('#sy_pw').value,out=$('#sy_out');
  $('#sy_exp').onclick=async e=>{if(pw().length<8){$('#sy_pw').focus();return toast('Type a password of at least 8 characters first','bad')}
    await busy(e.currentTarget,async()=>{try{const j=await api('/api/sync',{op:'export',password:pw()});
      const a=document.createElement('a');a.href=URL.createObjectURL(new Blob([j.data],{type:'application/json'}));a.download=j.name;document.body.appendChild(a);a.click();a.remove();
      out.innerHTML=`<div class="note good">${ic('check',14)} Exported ${j.count} parts to <b>${esc(j.name)}</b> (your Downloads). Keep the password — the file cannot be opened without it.</div>`}
    catch(er){toast(esc(er.message),'bad')}})};
  $('#sy_imp').onclick=()=>{if(pw().length<8){$('#sy_pw').focus();return toast('Type the password of the file first','bad')}$('#sy_file').click()};
  $('#sy_file').onchange=async e=>{const f=e.target.files[0];e.target.value='';if(!f)return;const data=await f.text();
    let j;try{j=await api('/api/sync',{op:'inspect',data,password:pw()})}catch(er){out.innerHTML=`<div class="note bad">${esc(er.message)}</div>`;return}
    out.innerHTML=`<div class="note"><b>${esc(f.name)}</b> — from ${esc(j.from||'?')}, Kubeock ${esc(j.version||'?')}, ${j.made?new Date(j.made*1000).toLocaleString():''}
      <div class="sylist">${j.files.map(x=>`<label><input type="checkbox" data-sy="${esc(x.name)}" checked> ${esc(x.label)} <span class="dim small">${esc(x.info)}${x.here?' · replaces the one here':''}</span></label>`).join('')}</div>
      <div class="dim small">The files here are moved to a backup folder first. Restart Kubeock after importing.</div>
      <div class="row end" style="margin-top:6px"><button class="btn ghost sm" id="sy_no">Cancel</button><button class="btn sm primary" id="sy_go">${ic('upload',13)} Import selected</button></div></div>`;
    $('#sy_no').onclick=()=>{out.innerHTML=''};
    $('#sy_go').onclick=async ev=>{const files=$$('#sy_out [data-sy]').filter(c=>c.checked).map(c=>c.dataset.sy);if(!files.length)return toast('Pick at least one part','bad');
      if(!await confirmBox(`Replace <b>${files.length}</b> part${files.length>1?'s':''} of this computer's setup with the ones from the file?<br><span class="small">The current files are kept in a backup folder.</span>`,'Import',true))return;
      await busy(ev.currentTarget,async()=>{try{const r=await api('/api/sync',{op:'import',data,password:pw(),files});
        out.innerHTML=`<div class="note good">${ic('check',14)} Imported ${r.imported.length} part${r.imported.length>1?'s':''}. Old files: <code>${esc(r.backup)}</code><br><b>Restart Kubeock</b> to use everything.</div>`}
      catch(er){toast(esc(er.message),'bad')}})}}}
