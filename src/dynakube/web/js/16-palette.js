// ---------- command palette ----------
function openPal(){$('#pal').classList.remove('hidden');$('#palq').value='';S.palI=0;palRender();$('#palq').focus();setTimeout(()=>$('#palq').focus(),20);
  if(!S.idx||Date.now()-S.idx.t>90000){S.palLoading=true;palRender();ensureIndex(false).then(()=>{S.palLoading=false;if(!$('#pal').classList.contains('hidden'))palRender()}).catch(()=>{S.palLoading=false;palRender()})}}
function closePal(){$('#pal').classList.add('hidden')}
function palRender(){
  const raw=$('#palq').value.trim(),q=raw.toLowerCase().split(/\s+/).filter(Boolean),hit=s=>q.every(w=>s.toLowerCase().includes(w));
  const port=/^:?\d{2,5}$/.test(raw)?raw.replace(':',''):null;
  const I=S.idx||{containers:S.containers,pm2:[],pages:{docker:[],pm2:[]},servers:S.fleet};
  const pageOf=n=>I.pages.pm2.includes(n)?'pm2':I.pages.docker.includes(n)?'docker':null;
  const items=[];
  (I.servers||[]).filter(s=>pageOf(s.name)&&hit(s.name+' '+(s.host||''))).forEach(s=>items.push({k:'s',s,label:s.name,sub:(s.host||'')+' · '+PGT[pageOf(s.name)]+' page',icon:'server'}));
  const cm=port?I.containers.filter(c=>new RegExp(`:${port}->|->${port}/`).test(c.ports)):I.containers.filter(c=>hit(c.name+' '+c.server+' '+c.image+' '+c.project+' '+c.ports));
  cm.slice(0,60).forEach(c=>{const pp=port?(portsOf(c.ports).find(x=>x.includes(port))||''):'';items.push({k:'c',c,label:c.name,sub:(pp?pp+' · ':'')+c.server+' · '+(c.project||'standalone')+' · '+c.image,icon:'box'})});
  if(!port)(I.pm2||[]).filter(p=>hit(p.name+' '+p.server+' '+p.user+' '+p.script+' '+p.cwd)).slice(0,40).forEach(p=>items.push({k:'p',p,label:p.name,sub:`${p.server} · user ${p.user} · ${p.status} · ${p.script}`,icon:'bolt'}));
  S.palItems=items.slice(0,80);S.palI=Math.min(S.palI,Math.max(0,S.palItems.length-1));
  const col=it=>it.k==='s'?'#9d8bff':it.k==='c'?(it.c.running?'var(--ok)':'var(--bad)'):(it.p.status==='online'?'var(--ok)':'var(--bad)');
  $('#palres').innerHTML=(S.palLoading?`<div class="palnote"><span class="spin"></span> indexing all servers…</div>`:'')+(port?`<div class="palnote">${ic('search',13)} containers publishing port <b>${esc(port)}</b></div>`:'')+
    S.palItems.map((it,i)=>`<div class="pi ${i===S.palI?'on':''}" data-i="${i}"><div class="pic" style="color:${col(it)}">${ic(it.icon,15)}</div>
    <div style="min-width:0;flex:1"><b>${esc(it.label)}</b><div class="sub" style="white-space:nowrap;overflow:hidden;text-overflow:ellipsis">${esc(it.sub)}</div></div><span class="dim small">${{s:'server',c:'container',p:'pm2'}[it.k]}</span></div>`).join('')
    ||(S.palLoading?'':`<div class="empty" style="padding:30px">No matches</div>`);
  $('#palres .pi.on')?.scrollIntoView({block:'nearest'});
}
function setPage(pg){if(S.page!==pg){S.page=pg;try{localStorage.setItem('dynakube.page',pg)}catch(_){}S.layout=null}renderPTabs();if(S.idx)S.fleet=S.idx.servers}
async function palGo(i){const it=S.palItems[i];if(!it)return;closePal();if(!await closeDetail())return;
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
