// ---------- web terminal ----------
const T={tabs:[],cur:null,seq:0,lib:null};
function loadTermLib(){if(T.lib)return T.lib;
  const add=(tag,attrs)=>new Promise((res,rej)=>{const e=document.createElement(tag);Object.assign(e,attrs);e.onload=res;e.onerror=()=>rej(new Error('could not load terminal library (internet needed for cdn.jsdelivr.net)'));document.head.appendChild(e)});
  T.lib=Promise.all([add('link',{rel:'stylesheet',href:'https://cdn.jsdelivr.net/npm/xterm@5.3.0/css/xterm.min.css'}),
    add('script',{src:'https://cdn.jsdelivr.net/npm/xterm@5.3.0/lib/xterm.min.js'})]).then(()=>add('script',{src:'https://cdn.jsdelivr.net/npm/xterm-addon-fit@0.8.0/lib/xterm-addon-fit.min.js'}));
  T.lib.catch(()=>{T.lib=null});return T.lib}
async function openTerm(server,opts){opts=opts||{};
  if(NOPTY){toast('The web terminal needs Linux, macOS or WSL. Everything else works on Windows.','bad',6000);return}
  try{await loadTermLib()}catch(e){toast(esc(e.message),'bad');return}
  // measure with the real font: a fit made with the fallback font gives the wrong number of columns
  try{await Promise.race([document.fonts.load('13px "JetBrains Mono"'),new Promise(r=>setTimeout(r,1500))])}catch(_){}
  const id=++T.seq,el=document.createElement('div');el.className='tbody';$('#tbodies').appendChild(el);
  const term=new Terminal({cursorBlink:true,fontFamily:'"JetBrains Mono",ui-monospace,monospace',fontSize:13,lineHeight:1.15,scrollback:10000,allowProposedApi:true,
    theme:{background:'#05060a',foreground:'#d7dbea',cursor:'#9d8bff',selectionBackground:'rgba(124,92,255,.35)',black:'#1b1e2b',brightBlack:'#5c6378',
      red:'#ff5c7a',green:'#22e3a1',yellow:'#ffc94d',blue:'#7aa2ff',magenta:'#c49bff',cyan:'#22d3ee',white:'#d7dbea'}});
  const fit=new FitAddon.FitAddon();term.loadAddon(fit);term.open(el);
  const tab={id,server,container:opts.container||'',k8s:opts.k8s||null,db:opts.db||'',dbn:opts.dbn||'',dbl:opts.dbl||'',el,term,fit,ws:null,state:'connecting',sg:{pending:true,y:null,x:0,suf:''}};T.tabs.push(tab);
  tab.sg.el=document.createElement('div');tab.sg.el.className='tsg';el.appendChild(tab.sg.el);
  tab.lbl=document.createElement('div');tab.lbl.className='tplabel';el.appendChild(tab.lbl);
  const focusPane=()=>{if(T.split>1&&T.cur!==id){T.cur=id;layoutTerms(false);renderTermTabs()}};
  el.addEventListener('mousedown',focusPane,true);term.textarea&&term.textarea.addEventListener('focus',focusPane);
  showTermPanel();activateTerm(id);connectTerm(tab);
  term.onData(d=>{if(!tab.db)sgKey(tab,d);if(!(tab.ws&&tab.ws.readyState===1))return;
    if(d.includes('\r')&&term.buffer.active.type==='normal'){const why=dangerIn(termLine(term)+(d.length>1?'\n'+d:''),!!tab.db);
      if(why.length){dangerConfirm(why,true).then(ok=>{if(ok&&tab.ws&&tab.ws.readyState===1)tab.ws.send('\x00'+d);term.focus()});return}}   // dangerous line: Enter waits for a typed "yes"
    tab.ws.send('\x00'+d)});   // no shell-history suggestions inside mysql
  if(!tab.db){term.onRender(()=>sgSoon(tab));term.onScroll(()=>sgSoon(tab))}
  if(!tab.container&&!tab.db&&!tab.k8s)histRemote(server);
  term.attachCustomKeyEventHandler(e=>{
    if(e.type==='keydown'&&!e.altKey&&!e.metaKey&&!e.shiftKey&&tab.sg.suf&&((!e.ctrlKey&&(e.key==='ArrowRight'||e.key==='End'))||(e.ctrlKey&&e.key==='ArrowRight'))){
      if(sgAccept(tab,e.ctrlKey)){e.preventDefault();return false}}
    if(e.type!=='keydown'||!e.ctrlKey||e.altKey||e.metaKey)return true;const k=e.key.toLowerCase();
    if(e.shiftKey&&k==='c'){e.preventDefault();termCopy(term);return false}                 // Ctrl+Shift+C: copy
    if(e.shiftKey&&k==='v'){e.preventDefault();termPaste(term);return false}                // Ctrl+Shift+V: paste
    if(!e.shiftKey&&k==='c'&&term.hasSelection()){e.preventDefault();termCopy(term);term.clearSelection();return false}  // Ctrl+C with a selection copies, otherwise it interrupts
    return true});
  el.addEventListener('mouseup',e=>{if(e.button===0&&termAuto())setTimeout(()=>{if(term.hasSelection())termCopy(term,true)},0)});
  el.addEventListener('contextmenu',e=>{e.preventDefault();if(term.hasSelection()){termCopy(term);term.clearSelection()}else termPaste(term)});
  term.onResize(({cols,rows})=>{if(tab.ws&&tab.ws.readyState===1)tab.ws.send('\x01'+JSON.stringify({c:cols,r:rows}))});
  // refit whenever the terminal's box changes size (sidebar collapsed / dragged, full screen, split, panel shown),
  // not only on a window resize: otherwise the server keeps the old width and long lines wrap too early
  if(window.ResizeObserver){tab.ro=new ResizeObserver(()=>{clearTimeout(tab.rt);tab.rt=setTimeout(()=>{if(el.isConnected&&el.offsetWidth&&el.offsetHeight)try{fit.fit()}catch(_){}},50)});tab.ro.observe(el)}
}
function connectTerm(tab){
  tab.term.write(`\x1b[2mConnecting to ${tab.server}${tab.container?' › container '+tab.container:''}${tab.db?' › '+tab.dbl+(tab.dbn?' › '+tab.dbn:''):''}…\x1b[0m\r\n`);tab.state='connecting';renderTermTabs();
  const k=tab.k8s,qs=k?(k.node?`k8s=${encodeURIComponent(k.cid)}&node=${encodeURIComponent(k.node)}&confirm=${encodeURIComponent(k.confirm||'')}`:`k8s=${encodeURIComponent(k.cid)}&ns=${encodeURIComponent(k.ns)}&pod=${encodeURIComponent(k.pod)}&c=${encodeURIComponent(k.c||'')}`)
    :`server=${encodeURIComponent(tab.server)}${tab.container?'&container='+encodeURIComponent(tab.container):''}${tab.db?'&db='+encodeURIComponent(tab.db)+'&dbn='+encodeURIComponent(tab.dbn):''}`;
  const ws=new WebSocket(`ws://${location.host}/ws/term?${qs}&t=${encodeURIComponent(TOKEN)}`);
  ws.binaryType='arraybuffer';tab.ws=ws;
  ws.onopen=()=>{tab.state='open';renderTermTabs();try{tab.fit.fit()}catch(_){}ws.send('\x01'+JSON.stringify({c:tab.term.cols,r:tab.term.rows}));if(T.cur===tab.id)tab.term.focus()};
  ws.onmessage=e=>tab.term.write(new Uint8Array(e.data));
  ws.onclose=()=>{if(tab.ws!==ws)return;tab.state='closed';renderTermTabs();tab.term.write('\r\n\x1b[33mDisconnected.\x1b[0m Press \x1b[1mReconnect\x1b[0m to start a new session.\r\n')};
}
function curTab(){return T.tabs.find(t=>t.id===T.cur)}
// ---- command suggestions from history (zsh-autosuggestions style, all in the browser) ----
// The typed command is read from the screen (from where the prompt ended to the end of the line), so tab completion,
// history recall and line editing by the remote shell are all taken into account, and text that is not echoed
// (passwords) is never seen or stored.
T.sugg=(()=>{try{return localStorage.getItem('vexora.suggest')!=='0'}catch(_){return true}})();
T.hist=(()=>{try{return JSON.parse(localStorage.getItem('vexora.hist')||'{}')||{}}catch(_){return{}}})();   // {"server" or "server›container": [old … new]}
T.rhist={};     // server -> its own shell history (newest first), memory only
function histKey(tab){return tab.server+(tab.container?'›'+tab.container:'')}
function histAdd(tab,cmd){if(!cmd||cmd.length>400||/^\s/.test(cmd))return;const k=histKey(tab),a=(T.hist[k]||[]).filter(x=>x!==cmd);a.push(cmd);T.hist[k]=a.slice(-500);
  clearTimeout(T.histSave);T.histSave=setTimeout(()=>{try{localStorage.setItem('vexora.hist',JSON.stringify(T.hist))}catch(_){}},400)}
async function histRemote(server){if(T.rhist[server])return;T.rhist[server]=[];
  try{const j=await raw('/api/hist',{server});if(j.ok&&j.hist)T.rhist[server]=j.hist}catch(_){}}
function sgFind(tab,cur){
  const hit=a=>{for(let i=a.length-1;i>=0;i--){const c=a[i];if(c.length>cur.length&&c.startsWith(cur))return c}return null};
  const mine=hit(T.hist[histKey(tab)]||[]);if(mine)return mine;
  const r=T.rhist[tab.server]||[];for(const c of r)if(c.length>cur.length&&c.startsWith(cur))return c;
  for(const k in T.hist){const c=hit(T.hist[k]);if(c)return c}return null}
function sgText(tab,y,x){   // text from (row y, column x) to the end of that line and the lines it wraps into
  const b=tab.term.buffer.active;let s='';
  for(let i=0;i<=20;i++,y++){const l=b.getLine(y);if(!l)return null;s+=l.translateToString(false,i?0:x);const n=b.getLine(y+1);if(!n||!n.isWrapped)break}
  return s.replace(/\s{4,}\S.*$/,'').trimEnd()}    // drop a right-side prompt (zsh RPROMPT)
function sgFlush(tab){const r=tab.sg.rec;if(!r)return;tab.sg.rec=null;clearTimeout(r.t);
  if(tab.term.buffer.active.type!=='normal')return;const c=sgText(tab,r.y,r.x);
  histAdd(tab,c&&c.startsWith(r.now)?c:r.now)}     // later text only if it just completes what was on screen at Enter
function sgRead(tab){   // {text, atEnd} of the command being typed, or null when unknown
  const a=tab.sg,t=tab.term,b=t.buffer.active;if(a.pending||a.y==null||b.type!=='normal')return null;
  const cy=b.baseY+b.cursorY;if(cy<a.y||cy-a.y>20)return null;
  const text=sgText(tab,a.y,a.x);if(text===null)return null;
  const off=(cy-a.y)*t.cols+b.cursorX-a.x;return{text,atEnd:off===text.length}}
function sgKey(tab,d){const a=tab.sg,b=tab.term.buffer.active;sgFlush(tab);
  if(a.pending&&b.type==='normal'){a.y=b.baseY+b.cursorY;a.x=b.cursorX;a.pending=false}
  if(d.includes('\r')||d.includes('\n')){   // remember the command a moment later, once the shell has echoed every typed character
    const now=b.type==='normal'&&!a.pending?sgText(tab,a.y,a.x):'';    // nothing on screen (e.g. a password that is not echoed) -> nothing remembered
    if(now)a.rec={y:a.y,x:a.x,now,t:setTimeout(()=>sgFlush(tab),600)};a.pending=true}
  else if(d==='\x03'||d==='\x04'||d==='\x0c')a.pending=true;
  sgHide(tab)}
function sgHide(tab){tab.sg.suf='';tab.sg.el.style.display='none'}
function sgSoon(tab){if(tab.sg.raf)return;tab.sg.raf=requestAnimationFrame(()=>{tab.sg.raf=0;sgShow(tab)})}
function sgShow(tab){const a=tab.sg,t=tab.term,b=t.buffer.active;
  if(!T.sugg||tab.state!=='open'||b.viewportY!==b.baseY)return sgHide(tab);
  const r=sgRead(tab);if(!r||!r.atEnd||!r.text.trim())return sgHide(tab);
  const full=sgFind(tab,r.text);if(!full)return sgHide(tab);
  const room=t.cols-b.cursorX;if(room<1)return sgHide(tab);
  const scr=tab.el.querySelector('.xterm-screen');if(!scr)return sgHide(tab);
  const cw=scr.clientWidth/t.cols,ch=scr.clientHeight/t.rows,sr=scr.getBoundingClientRect(),er=tab.el.getBoundingClientRect();
  a.suf=full.slice(r.text.length);const e=a.el;e.textContent=a.suf.slice(0,room).replace(/\n.*/s,'');
  Object.assign(e.style,{display:'block',left:(sr.left-er.left+b.cursorX*cw)+'px',top:(sr.top-er.top+b.cursorY*ch)+'px',height:ch+'px',lineHeight:ch+'px',
    maxWidth:(room*cw)+'px',fontFamily:t.options.fontFamily,fontSize:t.options.fontSize+'px'})}
function sgAccept(tab,word){const a=tab.sg;if(!a.suf||!tab.ws||tab.ws.readyState!==1)return false;
  const part=word?(a.suf.match(/^\s*\S+/)||[a.suf])[0]:a.suf;tab.ws.send('\x00'+part);sgHide(tab);return true}
T.auto=(()=>{try{return localStorage.getItem('vexora.autocopy')!=='0'}catch(_){return true}})();
function termAuto(){return T.auto}
async function clipWrite(txt){
  try{await navigator.clipboard.writeText(txt);return true}catch(_){}
  const a=document.createElement('textarea');a.value=txt;a.style.cssText='position:fixed;top:-1000px;opacity:0';document.body.appendChild(a);a.select();
  let ok=false;try{ok=document.execCommand('copy')}catch(_){}a.remove();return ok}
async function termCopy(term,quiet){const txt=term.getSelection();if(!txt)return;const ok=await clipWrite(txt);term.focus();
  if(!ok)return toast('Could not copy to the clipboard','bad');
  const n=txt.split('\n').length;toast(n>1?`Copied ${n} lines`:'Copied','ok',1200)}
async function clipRead(){
  try{const t=await navigator.clipboard.readText();if(t)return t}catch(_){}
  const a=document.createElement('textarea');a.style.cssText='position:fixed;top:-1000px;opacity:0';document.body.appendChild(a);a.focus();   // app window (WebKitGTK): readText comes back empty, execCommand works
  let t=null;try{if(document.execCommand('paste'))t=a.value}catch(_){}a.remove();return t}
async function termPaste(term){const txt=await clipRead();term.focus();
  if(txt===null)return toast('Could not read the clipboard','bad');if(txt)term.paste(txt)}
function activateTerm(id){const prev=T.cur;T.cur=id;
  if(T.split>1&&!T.panes.includes(id)){let k=T.slotWant!=null?T.slotWant:T.panes.indexOf(null);if(k<0)k=Math.max(0,T.panes.indexOf(prev));T.panes[k]=id}
  T.slotWant=null;layoutTerms(true);renderTermTabs();
  const t=curTab();if(t)requestAnimationFrame(()=>t.term.focus())}
// ---------- split view: 1, 2 side by side, 2 stacked or 4 terminals at once ----------
const SPLITN={'1':1,'2':2,'2v':2,'4':4};
T.layout=(()=>{try{const v=localStorage.getItem('vexora.tsplit');return SPLITN[v]?v:'1'}catch(_){return '1'}})();T.split=SPLITN[T.layout];T.panes=[];
function setSplit(l){T.layout=l;T.split=SPLITN[l];try{localStorage.setItem('vexora.tsplit',l)}catch(_){}
  const keep=[T.cur,...T.panes].filter((x,i,a)=>x!=null&&a.indexOf(x)===i&&T.tabs.some(t=>t.id===x));
  for(const t of T.tabs)if(keep.length<T.split&&!keep.includes(t.id))keep.push(t.id);
  T.panes=Array.from({length:T.split},(_,k)=>keep[k]??null);layoutTerms(true);renderTermTabs();const t=curTab();if(t)t.term.focus()}
function layoutTerms(refit){const B=$('#tbodies');B.className=T.split>1?'split l'+T.layout:'';
  $$('#tsplit [data-sp]').forEach(b=>b.classList.toggle('on',b.dataset.sp===T.layout));
  $$('#tbodies .tempty').forEach(x=>x.remove());
  if(T.split===1){T.tabs.forEach(t=>{t.el.classList.toggle('on',t.id===T.cur);t.el.classList.remove('focus');t.el.style.order=''})}
  else{T.panes=T.panes.slice(0,T.split).map(x=>T.tabs.some(t=>t.id===x)?x:null);while(T.panes.length<T.split)T.panes.push(null);
    if(T.cur!=null&&!T.panes.includes(T.cur)&&T.tabs.some(t=>t.id===T.cur)){const k=T.panes.indexOf(null);T.panes[k<0?0:k]=T.cur}
    T.tabs.forEach(t=>{const k=T.panes.indexOf(t.id);t.el.classList.toggle('on',k>=0);t.el.classList.toggle('focus',t.id===T.cur);t.el.style.order=k;
      if(t.lbl)t.lbl.textContent=t.server+(t.container?' › '+t.container:'')+(t.db?' › '+(t.dbn||t.dbl):'')});
    T.panes.forEach((x,k)=>{if(x!=null)return;const e=document.createElement('div');e.className='tempty';e.style.order=k;
      const others=T.tabs.filter(t=>!T.panes.includes(t.id)),cur=curTab(),names=[...new Set([...(S.known||[]).map(n=>n.name),...S.fleet.map(f=>f.name),...T.tabs.map(t=>t.server)])];
      e.innerHTML=`<div class="dim">Empty pane</div>${others.length?`<div class="row" style="gap:6px;flex-wrap:wrap;justify-content:center">${others.map(t=>`<button class="btn sm" data-tput="${t.id}">${esc(t.server)}${t.container?' › '+esc(t.container):''}</button>`).join('')}</div><div class="dim small">or</div>`:''}
        <div class="row" style="gap:6px"><select data-tsrv style="width:auto;max-width:220px">${names.map(n=>`<option ${cur&&cur.server===n?'selected':''}>${esc(n)}</option>`).join('')}</select><button class="btn primary sm" data-topen>${ic('term',13)} Open terminal</button></div>`;
      e.onclick=ev=>{const pt=ev.target.closest('[data-tput]');if(pt){T.panes[k]=+pt.dataset.tput;activateTerm(+pt.dataset.tput);return}
        if(ev.target.closest('[data-topen]')){T.slotWant=k;openTerm(e.querySelector('[data-tsrv]').value)}};
      B.appendChild(e)})}
  if(refit)requestAnimationFrame(()=>T.tabs.forEach(t=>{if(t.el.isConnected&&t.el.classList.contains('on')&&t.el.offsetWidth)try{t.fit.fit()}catch(_){}}))}
function renderTermTabs(){
  $('#ttabs').innerHTML=T.tabs.map(t=>`<a class="ttab ${t.id===T.cur?'on':''}" data-tid="${t.id}"><i class="tdot ${t.state}"></i>${esc(t.server)}${t.container?` <span class="dim">›</span> ${esc(t.container)}`:''}${t.db?` <span class="dim">›</span> ${ic('disk',12)} ${esc(t.dbn||t.dbl)}`:''}<span class="tx" data-tclose="${t.id}" title="Close session">${ic('x',12)}</span></a>`).join('');
  const n=T.tabs.length;$('#termbtn').classList.toggle('hidden',!n);$('#termbtn span').innerHTML=`Terminal<em>${n}</em>`;
  const t=curTab();$('#trecon').classList.toggle('hidden',!t||t.state!=='closed');$('#tsudo').classList.toggle('hidden',!!(t&&(t.db||t.k8s)));$('#tfiles').classList.toggle('hidden',!!(t&&t.k8s))}
function showTermPanel(){$('#termp').classList.remove('hidden');layoutTerms(true);const t=curTab();if(t)requestAnimationFrame(()=>t.term.focus())}
function hideTermPanel(){$('#termp').classList.add('hidden')}
function closeTerm(id){const t=T.tabs.find(x=>x.id===id);if(!t)return;try{t.ro&&t.ro.disconnect()}catch(_){}clearTimeout(t.rt);const ws=t.ws;t.ws=null;try{ws&&ws.close()}catch(_){}t.term.dispose();t.el.remove();
  T.tabs=T.tabs.filter(x=>x!==t);T.panes=T.panes.map(x=>x===id?null:x);
  if(T.cur===id)T.cur=(T.split>1?T.panes.find(x=>x!=null):undefined)??(T.tabs.length?T.tabs[T.tabs.length-1].id:null);
  if(!T.tabs.length)hideTermPanel();else activateTerm(T.cur);renderTermTabs()}
$('#ttabs').onclick=async e=>{const c=e.target.closest('[data-tclose]');if(c){e.stopPropagation();const t=T.tabs.find(x=>x.id==c.dataset.tclose);
    if(t&&t.state==='open'&&!await confirmBox(`Close the terminal session on <b>${esc(t.server)}</b>? Anything running in it is stopped.`,'Close session',true))return;return closeTerm(+c.dataset.tclose)}
  const a=e.target.closest('[data-tid]');if(a)activateTerm(+a.dataset.tid)};
$('#tmin').onclick=hideTermPanel;$('#tfiles').onclick=()=>{const t=curTab();if(t){hideTermPanel();openFiles(t.server)}};$('#termbtn').onclick=showTermPanel;
$('#tnew').onclick=()=>{const t=curTab();if(t)openTerm(t.server,{container:t.container,db:t.db,dbn:t.dbn,dbl:t.dbl,k8s:t.k8s})};
$('#trecon').onclick=()=>{const t=curTab();if(t){t.term.reset();connectTerm(t)}};
$('#tsudo').onclick=()=>{const t=curTab();if(t&&t.ws&&t.ws.readyState===1){t.ws.send('\x00sudo -i\r');t.term.focus()}};
$('#tsugg').checked=T.sugg;$('#tsugg').onchange=e=>{T.sugg=e.target.checked;try{localStorage.setItem('vexora.suggest',T.sugg?'1':'0')}catch(_){}
  T.tabs.forEach(t=>T.sugg?sgSoon(t):sgHide(t));const t=curTab();if(t)t.term.focus()};
$('#tauto').checked=termAuto();$('#tauto').onchange=e=>{T.auto=e.target.checked;try{localStorage.setItem('vexora.autocopy',e.target.checked?'1':'0')}catch(_){}
  toast(e.target.checked?'Selected text is copied automatically':'Copy on select is off — use Ctrl+Shift+C','info',2200);const t=curTab();if(t)t.term.focus()};
$('#tfull').onclick=()=>{$('#termp').classList.toggle('full');setTimeout(()=>layoutTerms(true),60)};
window.addEventListener('resize',()=>{if(!$('#termp').classList.contains('hidden'))layoutTerms(true)});
$$('#tsplit [data-sp]').forEach(b=>b.onclick=()=>setSplit(b.dataset.sp));
window.addEventListener('beforeunload',e=>{if(T.tabs.some(t=>t.state==='open')){e.preventDefault();e.returnValue=''}});
$('#tbtnic').innerHTML=ic('term',15);$('#toprun').innerHTML=ic('play',15)+'<span class="sb-l">Run command</span>';$('#toprun').onclick=()=>openRun();
$('#topfiles').innerHTML=ic('folder',15)+' Files';$('#topfiles').onclick=()=>S.fserver&&openFiles(S.fserver);
$('#topdisk').innerHTML=ic('disk',15)+' Disk';$('#topdisk').onclick=()=>S.fserver&&openDisk(S.fserver);
$('#toprun2').innerHTML=ic('play',13)+' Run';$('#toprun2').onclick=()=>S.fserver&&openRun([S.fserver]);$('#topterm').innerHTML=ic('term',16)+' Terminal';$('#topterm').onclick=()=>S.fserver&&openTerm(S.fserver);
