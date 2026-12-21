const TOKEN="__TOKEN__",NOPTY=__NOPTY__;
const OD=document.documentElement.dataset.od!=='0';   // connect only to the server / cluster you open: no status checks, no monitoring
try{if(!localStorage.getItem('kubeock.migrated')){const ks=[];for(let i=0;i<localStorage.length;i++)ks.push(localStorage.key(i));   // keep tabs, shortcuts, history… of the previous name
  for(const o of ['vexora.'])ks.filter(k=>k&&k.startsWith(o)&&k!==o+'migrated').forEach(k=>{const n='kubeock.'+k.slice(o.length);if(localStorage.getItem(n)===null)localStorage.setItem(n,localStorage.getItem(k))});localStorage.setItem('kubeock.migrated','1')}}catch(_){}
const S={picked:new Set(),rpicked:new Set(),dtab:'containers',res:{},view:'home',fleet:[],containers:[],stats:{},sel:null,tab:'overview',file:null,orig:'',sha:'',tmp:null,cm:null,ta:null,
  logTimer:null,liveTimer:null,mode:'docker',pm2:{},page:(()=>{try{const p=localStorage.getItem('kubeock.page');return p==='pm2'||p==='k8s'?p:'docker'}catch(_){return'docker'}})(),layout:null,layoutPage:null,known:[],gcol:{},fserver:'',filter:'all',collapsed:{},lastCheck:null,palI:0,palItems:[]};
const $=s=>document.querySelector(s),$$=s=>[...document.querySelectorAll(s)];
// copy buttons: cpBtn(text, 'pod name') -> a small icon; the click copies and never opens the row/tile under it
const ipOf=h=>{h=String(h||'').split('@').pop();const m=h.match(/^\[([^\]]+)\](?::\d+)?$/);return m?m[1]:(h.split(':').length===2?h.split(':')[0]:h)};
const cpBtn=(v,what)=>v?`<button class="cpb" data-cp="${esc(v)}" data-cpw="${esc(what||'')}" title="Copy ${esc(what||'')}: ${esc(v)}">${ic('copy',12)}</button>`:'';
document.addEventListener('click',async e=>{const b=e.target.closest&&e.target.closest('[data-cp]');if(!b)return;e.preventDefault();e.stopPropagation();
  const ok=await clipWrite(b.dataset.cp);b.classList.add(ok?'done':'fail');setTimeout(()=>b.classList.remove('done','fail'),1200);
  toast(ok?`Copied ${b.dataset.cpw?esc(b.dataset.cpw)+' ':''}<b>${esc(b.dataset.cp)}</b>`:'Could not copy to the clipboard',ok?'ok':'bad',1600)},true);
['mousedown','dragstart'].forEach(t=>document.addEventListener(t,e=>{if(e.target.closest&&e.target.closest('[data-cp]'))e.stopPropagation()},true));
const esc=s=>String(s??'').replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
const OFF=['unreachable','no_access','error'];
const STATE={ok:'Online',sudo:'Online · sudo',need_password:'Locked',no_access:'No access',unreachable:'Offline',error:'Error',unknown:'Checking'};

// ---------- icons ----------
const P={star:'<path d="M12 3l2.8 5.7 6.2.9-4.5 4.4 1.1 6.2L12 17.3l-5.6 2.9 1.1-6.2L3 9.6l6.2-.9z"/>',k8s:'<path d="M12 2.5l8.5 4.1 2.1 9.2-5.9 7.4H7.3l-5.9-7.4 2.1-9.2z"/><circle cx="12" cy="12.5" r="2.6"/><path d="M12 6.5v3.4M12 15.1v3.4M6.6 10.2l3 1.2M14.4 13.6l3 1.2M17.4 10.2l-3 1.2M9.6 13.6l-3 1.2"/>',layers:'<path d="M12 3l9 5-9 5-9-5z"/><path d="M3 13l9 5 9-5"/>',clock:'<circle cx="12" cy="12" r="9"/><path d="M12 7v5l3 2"/>',link:'<path d="M10 13a5 5 0 0 0 7.5.5l3-3a5 5 0 0 0-7-7l-1.7 1.7"/><path d="M14 11a5 5 0 0 0-7.5-.5l-3 3a5 5 0 0 0 7 7l1.7-1.7"/>',
 box:'<path d="M21 8l-9-5-9 5v8l9 5 9-5z"/><path d="M3 8l9 5 9-5M12 13v8"/>',
 server:'<rect x="3" y="4" width="18" height="7" rx="2"/><rect x="3" y="13" width="18" height="7" rx="2"/><path d="M7 7.5h.01M7 16.5h.01"/>',
 play:'<path d="M7 4l13 8-13 8z" fill="currentColor"/>',stop:'<rect x="6" y="6" width="12" height="12" rx="2" fill="currentColor"/>',
 restart:'<path d="M21 12a9 9 0 1 1-3-6.7L21 8"/><path d="M21 3v5h-5"/>',up:'<path d="M12 19V5M5 12l7-7 7 7"/>',
 download:'<path d="M12 3v12M6 11l6 6 6-6M4 21h16"/>',list:'<path d="M8 6h13M8 12h13M8 18h13M3 6h.01M3 12h.01M3 18h.01"/>',
 edit:'<path d="M12 20h9"/><path d="M16.5 3.5a2.1 2.1 0 0 1 3 3L7 19l-4 1 1-4z"/>',term:'<path d="M4 17l6-5-6-5M12 19h8"/>',
 globe:'<circle cx="12" cy="12" r="9"/><path d="M3 12h18M12 3a14 14 0 0 1 0 18M12 3a14 14 0 0 0 0 18"/>',plus:'<path d="M12 5v14M5 12h14"/>',
 lock:'<rect x="5" y="11" width="14" height="10" rx="2"/><path d="M8 11V7a4 4 0 0 1 8 0v4"/>',x:'<path d="M18 6L6 18M6 6l12 12"/>',
 search:'<circle cx="11" cy="11" r="7"/><path d="M21 21l-4.3-4.3"/>',back:'<path d="M15 18l-6-6 6-6"/>',
 bolt:'<path d="M13 2L3 14h9l-1 8 10-12h-9z"/>',info:'<circle cx="12" cy="12" r="9"/><path d="M12 16v-4M12 8h.01"/>',
 file:'<path d="M14 3H6a2 2 0 0 0-2 2v14a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V9z"/><path d="M14 3v6h6"/>',
 logs:'<path d="M4 6h16M4 10h16M4 14h10M4 18h7"/>',code:'<path d="M16 18l6-6-6-6M8 6l-6 6 6 6"/>',
 cpu:'<rect x="6" y="6" width="12" height="12" rx="2"/><path d="M9 2v4M15 2v4M9 18v4M15 18v4M2 9h4M2 15h4M18 9h4M18 15h4"/>',
 eraser:'<path d="M7 21h10M5.5 13.5l6-6 7 7-6 6H9.5l-4-4a1.4 1.4 0 0 1 0-2zM11.5 7.5l3-3a1.4 1.4 0 0 1 2 0l5 5a1.4 1.4 0 0 1 0 2l-3 3"/>',archive:'<rect x="3" y="4" width="18" height="5" rx="1"/><path d="M5 9v10a1 1 0 0 0 1 1h12a1 1 0 0 0 1-1V9M10 13h4"/>',trash:'<path d="M3 6h18M8 6V4a2 2 0 0 1 2-2h4a2 2 0 0 1 2 2v2M19 6l-1 14a2 2 0 0 1-2 2H8a2 2 0 0 1-2-2L5 6M10 11v6M14 11v6"/>',check:'<path d="M20 6L9 17l-5-5"/>',alert:'<path d="M12 9v4M12 17h.01"/><path d="M10.3 3.9L1.8 18a2 2 0 0 0 1.7 3h17a2 2 0 0 0 1.7-3L13.7 3.9a2 2 0 0 0-3.4 0z"/>',
 copy:'<rect x="9" y="9" width="12" height="12" rx="2"/><path d="M5 15V5a2 2 0 0 1 2-2h10"/>',chev:'<path d="M9 18l6-6-6-6"/>',more:'<circle cx="5" cy="12" r="1.6" fill="currentColor"/><circle cx="12" cy="12" r="1.6" fill="currentColor"/><circle cx="19" cy="12" r="1.6" fill="currentColor"/>',
 disk:'<ellipse cx="12" cy="6" rx="8" ry="3"/><path d="M4 6v12c0 1.7 3.6 3 8 3s8-1.3 8-3V6M4 12c0 1.7 3.6 3 8 3s8-1.3 8-3"/>',
 folder:'<path d="M3 7a2 2 0 0 1 2-2h4l2 2h8a2 2 0 0 1 2 2v8a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2z"/>',
 eye:'<path d="M2 12s3.6-7 10-7 10 7 10 7-3.6 7-10 7S2 12 2 12z"/><circle cx="12" cy="12" r="3"/>',eyeoff:'<path d="M3 3l18 18M10.6 5.1A9.9 9.9 0 0 1 12 5c6.4 0 10 7 10 7a17 17 0 0 1-3.2 4M6.6 6.6C3.8 8.4 2 12 2 12s3.6 7 10 7a9.6 9.6 0 0 0 5.4-1.6M9.9 9.9a3 3 0 0 0 4.2 4.2"/>',plug:'<path d="M9 2v5M15 2v5M6 7h12v4a6 6 0 0 1-12 0zM12 17v5"/>',send:'<path d="M22 2L11 13M22 2l-7 20-4-9-9-4z"/>',cog:'<circle cx="12" cy="12" r="3"/><path d="M12 2v3M12 19v3M4.2 4.2l2.1 2.1M17.7 17.7l2.1 2.1M2 12h3M19 12h3M4.2 19.8l2.1-2.1M17.7 6.3l2.1-2.1"/>',tagi:'<path d="M20.6 13.4L13.4 20.6a2 2 0 0 1-2.8 0L3 13V3h10l7.6 7.6a2 2 0 0 1 0 2.8z"/><circle cx="7.5" cy="7.5" r="1.5"/>',shield:'<path d="M12 3l8 3v6c0 4.5-3.4 8.3-8 9-4.6-.7-8-4.5-8-9V6z"/>',upload:'<path d="M12 16V4M6 9l6-6 6 6M4 21h16"/>',
 grid:'<rect x="3" y="3" width="7" height="7" rx="1.5"/><rect x="14" y="3" width="7" height="7" rx="1.5"/><rect x="3" y="14" width="7" height="7" rx="1.5"/><rect x="14" y="14" width="7" height="7" rx="1.5"/>',
 bell:'<path d="M6 8a6 6 0 0 1 12 0c0 7 3 9 3 9H3s3-2 3-9M10.3 21a1.9 1.9 0 0 0 3.4 0"/>',sun:'<circle cx="12" cy="12" r="4"/><path d="M12 2v2M12 20v2M4.9 4.9l1.4 1.4M17.7 17.7l1.4 1.4M2 12h2M20 12h2M4.9 19.1l1.4-1.4M17.7 6.3l1.4-1.4"/>',
 moon:'<path d="M21 12.8A9 9 0 1 1 11.2 3a7 7 0 0 0 9.8 9.8z"/>',max:'<path d="M8 3H5a2 2 0 0 0-2 2v3M21 8V5a2 2 0 0 0-2-2h-3M3 16v3a2 2 0 0 0 2 2h3M16 21h3a2 2 0 0 0 2-2v-3"/>',
 keyb:'<rect x="2" y="6" width="20" height="12" rx="2"/><path d="M6 10h.01M10 10h.01M14 10h.01M18 10h.01M7 14h10"/>',gift:'<path d="M20 12v9H4v-9M2 7h20v5H2zM12 21V7M12 7H7.5a2.5 2.5 0 0 1 0-5C11 2 12 7 12 7zM12 7h4.5a2.5 2.5 0 0 0 0-5C13 2 12 7 12 7z"/>',
 activity:'<path d="M22 12h-4l-3 9L9 3l-3 9H2"/>',side:'<rect x="3" y="3" width="18" height="18" rx="2"/><path d="M9 3v18"/>',arrowr:'<path d="M5 12h14M13 5l7 7-7 7"/>',
};
// one page header for every page: icon tile, title with a count, a line below, actions on the right
function pageHead(icon,title,count,sub,actions){return `<div class="phead"><span class="phead-ic">${ic(icon,20)}</span><div class="phead-t"><h1>${title}${count!==''&&count!=null?`<span class="phead-n">${count}</span>`:''}</h1>${sub?`<p>${sub}</p>`:''}</div>${actions?`<div class="phead-a">${actions}</div>`:''}</div>`}
// a name -> a stable colour of the brand-friendly palette (group avatars)
const AVC=['#5b5bf6','#1ea7ff','#14b8a6','#22c55e','#f59e0b','#ef4444','#ec4899','#a855f7','#0ea5e9','#84cc16'];
function avColor(n){let h=0;for(const ch of String(n))h=(h*31+ch.charCodeAt(0))>>>0;return AVC[h%AVC.length]}
function initials(n){const w=String(n).replace(/[^A-Za-z0-9 _.-]/g,'').split(/[\s_.-]+/).filter(Boolean);return ((w.length>1?w[0][0]+w[1][0]:String(n).replace(/[^A-Za-z0-9]/g,'').slice(0,2))||'?').toUpperCase()}
const ic=(n,s=16)=>`<svg class="ic" width="${s}" height="${s}" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round">${P[n]||''}</svg>`;
$('#kbtnic').innerHTML=ic('search',15);$('#sic').innerHTML=ic('search',15);$('#palic').innerHTML=ic('search',18);
$('#home').addEventListener('auxclick',e=>{const op=e.button===1&&e.target.closest('[data-open]');if(op&&!EMBED){e.preventDefault();wtOpen(op.dataset.open,S.page,false)}});
$('#topnewtab').innerHTML=ic('plus',15)+' Open in tab';$('#topnewtab').onclick=()=>{const n=S.fserver;if(n){wtOpen(n);if(S.view==='list')goHome()}};
$('#backhome').innerHTML=ic('back',18);$('#srvopt').innerHTML=ic('more',16);$('#srvopt').onclick=()=>S.fserver&&serverMenu(S.fserver);$('#rescan').innerHTML=ic('restart',15)+' Refresh';

// ---------- api / ui primitives ----------
const DANGER=__DANGER__;
let LOCKUI=false,LOCKHIT=false,LOCKCFG={enabled:false,idle:10},lastAct=Date.now();
async function raw(path,data){
  const r=await fetch(path,{method:'POST',headers:{'X-Kubeock':TOKEN,'Content-Type':'application/json'},body:JSON.stringify(data||{})});
  if(!r.ok) throw new Error('HTTP '+r.status+' — restart kubeock-ui and reload this page');
  const j=await r.json();
  if(j.ok===false&&j.locked){showLock();throw new Error('Kubeock is locked')}
  return j;
}
async function api(path,data){
  const j=await raw(path,data);
  if(j.need_sudo){ if(await askSudo(j.need_sudo)) return api(path,data); throw new Error('sudo password needed for '+j.need_sudo); }
  if(j.danger){ if(await dangerConfirm(j.danger)) return api(path,{...data,danger_ok:true});
    throw new Error('Cancelled — the dangerous command was not run'); }
  if(j.protected){ if(await protectConfirm(j.protected,j.what))
      return api(path,{...data,confirm_server:[data&&data.confirm_server,j.protected].filter(Boolean).join(',')});
    throw new Error(`Cancelled — ${j.protected} is a protected server`); }
  if(!j.ok) throw new Error(j.error);
  return j;
}
function toast(msg,type='info',ms=3800){
  if(LOCKUI||(EMBED&&LOCKHIT))return;
  const t=document.createElement('div');t.className='toast '+type;
  t.innerHTML=ic(type==='ok'?'check':type==='bad'?'alert':'info',16)+`<div>${msg}</div>`;
  t.querySelector('svg').style.color=type==='ok'?'var(--ok)':type==='bad'?'var(--bad)':'var(--at)';
  $('#toasts').appendChild(t);setTimeout(()=>{t.classList.add('out');setTimeout(()=>t.remove(),260)},ms);
}
function modal(h,wide){const mb=$('#mbox');mb.ondragenter=mb.ondragover=mb.ondragleave=mb.ondrop=null;$('#mbox').className='box'+(wide===true?' wide':wide?' '+wide:'');$('#mbox').innerHTML=h;$('#modal').classList.remove('hidden')}
function closeModal(){$('#modal').classList.add('hidden');if(S.homeDirty&&S.view==='home'){S.homeDirty=false;renderHome(true)}}
function confirmBox(msg,ok='Confirm',danger){return new Promise(res=>{
  modal(`<h3>${ic(danger?'alert':'info',20)} Are you sure?</h3><p>${msg}</p><div class="row end"><button class="btn ghost" id="mno">Cancel</button><button class="btn ${danger?'danger':'primary'}" id="myes">${esc(ok)}</button></div>`);
  $('#mno').onclick=()=>{closeModal();res(false)};$('#myes').onclick=()=>{closeModal();res(true)};$('#myes').focus();
})}
// second layer above the main window, so a question never replaces what is open (editor, files, …)
function dlg2(h){$('#mbox2').className='box wide';$('#mbox2').innerHTML=h;$('#modal2').classList.remove('hidden')}
function closeDlg2(){$('#modal2').classList.add('hidden');$('#mbox2').innerHTML=''}
function confirm2(msg,ok='Confirm'){return new Promise(res=>{   // like confirmBox, but on top of an open window (editor, files…)
  dlg2(`<h3>${ic('info',20)} Are you sure?</h3><p>${msg}</p><div class="row end"><button class="btn ghost" id="c2no">Cancel</button><button class="btn primary" id="c2yes">${esc(ok)}</button></div>`);
  $('#c2no').onclick=()=>{closeDlg2();res(false)};$('#c2yes').onclick=()=>{closeDlg2();res(true)};$('#c2yes').focus()})}
function dangerIn(text,sql){const why=[],cands=[text];let m;const re=/[$#>%]\s+/g;while((m=re.exec(text)))cands.push(text.slice(m.index+m[0].length));
  for(const [p,w] of [...DANGER.sh,...(sql?DANGER.sql:[])]){let r;try{r=new RegExp(p,'im')}catch(_){continue}if(!why.includes(w)&&cands.some(c=>r.test(c)))why.push(w)}return why}
function dangerConfirm(reasons,term){return new Promise(res=>{
  dlg2(`<h3 style="color:var(--bad)">${ic('alert',20)} Dangerous command</h3>
   <p style="margin:4px 0 8px">This ${term?'line':'command'} can do damage that can't be undone:</p>
   <ul style="margin:0 0 10px;padding-left:20px">${reasons.map(r=>`<li><b>${esc(r)}</b></li>`).join('')}</ul>
   <div class="form"><label>Type <code>yes</code> to run it anyway</label><input id="d2in" autocomplete="off" spellcheck="false"></div>
   <div class="row end" style="margin-top:6px"><button class="btn ghost" id="d2no">Cancel</button><button class="btn danger" id="d2yes" disabled>${ic('alert',14)} Run it</button></div>`);
  $('#d2in').oninput=()=>{$('#d2yes').disabled=$('#d2in').value.trim().toLowerCase()!=='yes'};
  $('#d2in').onkeydown=e=>{if(e.key==='Enter'&&!$('#d2yes').disabled)$('#d2yes').click();if(e.key==='Escape')$('#d2no').click()};
  $('#d2no').onclick=()=>{closeDlg2();res(false)};$('#d2yes').onclick=()=>{closeDlg2();res(true)};setTimeout(()=>$('#d2in').focus(),30)})}
function termLine(term){const b=term.buffer.active;let y=b.baseY+b.cursorY,l=b.getLine(y);while(l&&l.isWrapped&&y>0){y--;l=b.getLine(y)}
  let s='';for(let k=y;;k++){const ln=b.getLine(k);if(!ln||(k>y&&!ln.isWrapped))break;s+=ln.translateToString(true)}return s}
function protectConfirm(server,what){return new Promise(res=>{
  dlg2(`<h3>${ic('shield',20)} ${esc(server)} is protected</h3>
   <p>You are about to <b>${esc(what||'make a change')}</b> on a protected server.</p>
   <div class="form"><label>Type the server name <code>${esc(server)}</code> to continue</label><input id="d2in" autocomplete="off" spellcheck="false"></div>
   <div class="row end" style="margin-top:6px"><button class="btn ghost" id="d2no">Cancel</button><button class="btn danger" id="d2yes" disabled>${ic('shield',14)} Continue</button></div>`);
  $('#d2in').oninput=()=>{$('#d2yes').disabled=$('#d2in').value.trim()!==server};
  $('#d2in').onkeydown=e=>{if(e.key==='Enter'&&!$('#d2yes').disabled)$('#d2yes').click()};
  $('#d2no').onclick=()=>{closeDlg2();res(false)};$('#d2yes').onclick=()=>{closeDlg2();res(true)};setTimeout(()=>$('#d2in').focus(),30)})}
function choose2(title,html,btns){return new Promise(res=>{   // btns: [[key,label,cls]]
  dlg2(`<h3>${title}</h3>${html}<div class="row end" style="margin-top:12px;flex-wrap:wrap"><button class="btn ghost" id="d2no">Cancel</button>${btns.map(([k,l,c])=>`<button class="btn ${c||''}" data-d2="${k}">${l}</button>`).join('')}</div>`);
  $('#d2no').onclick=()=>{closeDlg2();res(null)};$$('#mbox2 [data-d2]').forEach(b=>b.onclick=()=>{closeDlg2();res(b.dataset.d2)})})}
// one dialog per server: calls that hit "need sudo" at the same time all wait for the same answer
// (a second dialog would replace the first, and the first caller would wait forever)
const SUDOQ={};
function askSudo(server){if(SUDOQ[server])return SUDOQ[server];const p=askSudo1(server).finally(()=>{delete SUDOQ[server]});SUDOQ[server]=p;return p}
function askSudo1(server){return new Promise(res=>{
  dlg2(`<h3><span class="bigic" style="width:36px;height:36px;border-radius:11px">${ic('lock',18)}</span> Unlock ${esc(server)}</h3>
  <p>Your user needs <b>sudo</b> on this server for Docker / compose files. The password stays only in Kubeock's memory — never written to disk.</p>
  <div class="form"><input type="password" id="d2pw" placeholder="sudo password"></div><div id="d2err" class="err" style="margin-top:8px"></div>
  <div class="row end" style="margin-top:6px"><button class="btn ghost" id="d2no">Cancel</button><button class="btn primary" id="d2yes">${ic('lock',14)} Unlock</button></div>`);
  const go=async()=>{$('#d2yes').disabled=true;$('#d2err').innerHTML='<span class="spin"></span>';
    try{const j=await raw('/api/sudo',{server,password:$('#d2pw').value});if(!j.ok){$('#d2err').textContent=j.error;$('#d2yes').disabled=false;return}
      closeDlg2();toast(`${esc(server)} unlocked`,'ok');res(true)}catch(e){$('#d2err').textContent=e.message;$('#d2yes').disabled=false}};
  $('#d2yes').onclick=go;$('#d2pw').onkeydown=e=>{if(e.key==='Enter')go()};$('#d2no').onclick=()=>{closeDlg2();res(false)};
  setTimeout(()=>$('#d2pw').focus(),30);
})}
async function busy(btn,fn){const t=btn?.innerHTML;if(btn){btn.disabled=true;btn.innerHTML='<span class="spin"></span> '+(btn.textContent.trim()||'')}
  try{return await fn()}finally{if(btn&&btn.isConnected){btn.disabled=false;btn.innerHTML=t}}}
const clamp=p=>Math.max(0,Math.min(100,Math.round(p||0)));
const pcol=p=>p>=85?'var(--bad)':p>=65?'var(--warn)':'var(--ok)';
const pgrad=p=>p>=85?'linear-gradient(90deg,#ff4d6d,#ff7d93)':p>=65?'linear-gradient(90deg,#ff9f1a,#ffc94d)':'linear-gradient(90deg,#16c88c,#22e3a1)';
function ring(p,label){p=clamp(p);const r=26,c=+(2*Math.PI*r).toFixed(1);
  return `<div class="ring"><svg viewBox="0 0 64 64"><circle cx="32" cy="32" r="${r}" class="trk"/><circle cx="32" cy="32" r="${r}" class="val" style="color:${pcol(p)};stroke:${pcol(p)};--c0:${c};stroke-dasharray:${c};stroke-dashoffset:${(c*(1-p/100)).toFixed(1)}"/></svg><b>${p}<small>%</small></b><span>${label}</span></div>`}
function fmtUp(s){if(!s)return'';const d=Math.floor(s/86400),h=Math.floor(s%86400/3600),m=Math.floor(s%3600/60);return d?`${d}d ${h}h`:h?`${h}h ${m}m`:`${m}m`}
function countUp(root){(root||document).querySelectorAll('[data-to]').forEach(el=>{const to=+el.dataset.to,t0=performance.now(),dur=900;
  const f=t=>{const k=Math.min(1,(t-t0)/dur),e=1-Math.pow(1-k,3);el.textContent=Math.round(to*e);if(k<1)requestAnimationFrame(f)};requestAnimationFrame(f)})}
function cpuPct(m){return m&&m.nproc&&m.load!=null?m.load/m.nproc*100:null}
function counts(s){const m=s.m||{};if(m.all!=null)return{run:m.run,all:m.all};
  const cs=S.containers.filter(c=>c.server===s.name);return cs.length?{run:cs.filter(c=>c.running).length,all:cs.length}:null}

// ---------- views / nav ----------
function setView(v){const was=S.view;S.view=v;if(v!=='home'&&S.sel){S.sel=null}setTimeout(selBar);$('#home').classList.toggle('hidden',v!=='home');$('#listv').classList.toggle('hidden',v!=='list');
  $('#k8v').classList.toggle('hidden',v!=='k8s');if(was==='k8s'&&v!=='k8s'&&window.k8Leave)k8Leave();
  if(v!=='list')stopLive();renderCrumb();renderBulk()}
function renderCrumb(){$('#crumb').innerHTML=S.view==='list'?`<span class="dim">/</span><a id="cr-home">${PGT[S.page]} servers</a><span class="dim">/</span><b>${esc(S.fserver||'All servers')}</b>`:'';
  $('#cr-home')&&($('#cr-home').onclick=goHome)}
async function goHome(){if(!await closeDetail())return;if(S.view==='k8s'&&window.k8CloseD&&!await k8CloseD())return;loadHome()}
$('#logo').onclick=()=>{if(!EMBED&&WT.cur)return wtShow(null);goHome()};$('#backhome').onclick=goHome;

// ---------- server tabs: each tab is this same app in an iframe, opened on one server ----------
const EMBED=new URLSearchParams(location.search).get('embed')==='1';
