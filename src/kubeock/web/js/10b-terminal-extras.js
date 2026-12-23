// ---------- terminal extras: find (Ctrl+Shift+F), font size, color themes, clickable links, save output, rename tabs, new snippets ----------
const TTHEMES={
  kubeock:{name:'Kubeock',background:'#05060a',foreground:'#d7dbea',cursor:'#9d8bff',selectionBackground:'rgba(124,92,255,.35)',black:'#1b1e2b',brightBlack:'#5c6378',
    red:'#ff5c7a',green:'#22e3a1',yellow:'#ffc94d',blue:'#7aa2ff',magenta:'#c49bff',cyan:'#22d3ee',white:'#d7dbea'},
  dracula:{name:'Dracula',background:'#282a36',foreground:'#f8f8f2',cursor:'#f8f8f2',selectionBackground:'rgba(68,71,90,.9)',black:'#21222c',brightBlack:'#6272a4',
    red:'#ff5555',green:'#50fa7b',yellow:'#f1fa8c',blue:'#bd93f9',magenta:'#ff79c6',cyan:'#8be9fd',white:'#f8f8f2',brightRed:'#ff6e6e',brightGreen:'#69ff94',brightYellow:'#ffffa5',brightBlue:'#d6acff',brightMagenta:'#ff92df',brightCyan:'#a4ffff',brightWhite:'#ffffff'},
  onedark:{name:'One Dark',background:'#1e2127',foreground:'#abb2bf',cursor:'#528bff',selectionBackground:'rgba(62,68,81,.9)',black:'#1e2127',brightBlack:'#5c6370',
    red:'#e06c75',green:'#98c379',yellow:'#d19a66',blue:'#61afef',magenta:'#c678dd',cyan:'#56b6c2',white:'#abb2bf',brightWhite:'#ffffff'},
  monokai:{name:'Monokai',background:'#272822',foreground:'#f8f8f2',cursor:'#f8f8f0',selectionBackground:'rgba(73,72,62,.9)',black:'#272822',brightBlack:'#75715e',
    red:'#f92672',green:'#a6e22e',yellow:'#f4bf75',blue:'#66d9ef',magenta:'#ae81ff',cyan:'#a1efe4',white:'#f8f8f2'},
  solarized:{name:'Solarized Dark',background:'#002b36',foreground:'#839496',cursor:'#93a1a1',selectionBackground:'rgba(7,54,66,.95)',black:'#073642',brightBlack:'#586e75',
    red:'#dc322f',green:'#859900',yellow:'#b58900',blue:'#268bd2',magenta:'#d33682',cyan:'#2aa198',white:'#eee8d5',brightWhite:'#fdf6e3'},
  nord:{name:'Nord',background:'#2e3440',foreground:'#d8dee9',cursor:'#d8dee9',selectionBackground:'rgba(67,76,94,.9)',black:'#3b4252',brightBlack:'#4c566a',
    red:'#bf616a',green:'#a3be8c',yellow:'#ebcb8b',blue:'#81a1c1',magenta:'#b48ead',cyan:'#88c0d0',white:'#e5e9f0',brightWhite:'#eceff4'},
  light:{name:'Light',background:'#fbfbfd',foreground:'#24292f',cursor:'#0969da',selectionBackground:'rgba(9,105,218,.2)',black:'#24292f',brightBlack:'#57606a',
    red:'#cf222e',green:'#116329',yellow:'#9a6700',blue:'#0969da',magenta:'#8250df',cyan:'#1b7c83',white:'#6e7781',brightWhite:'#8c959f'},
  solarlight:{name:'Solarized Light',background:'#fdf6e3',foreground:'#657b83',cursor:'#586e75',selectionBackground:'rgba(238,232,213,.95)',black:'#073642',brightBlack:'#586e75',
    red:'#dc322f',green:'#859900',yellow:'#b58900',blue:'#268bd2',magenta:'#d33682',cyan:'#2aa198',white:'#93a1a1',brightWhite:'#002b36'}};
T.fs=(()=>{const v=+lsGet('kubeock.tfont');return v>=8&&v<=32?v:13})();
T.theme=(()=>{const v=lsGet('kubeock.ttheme');return TTHEMES[v]?v:'kubeock'})();
function lsGet(k){try{return localStorage.getItem(k)}catch(_){return null}}
function lsSet(k,v){try{localStorage.setItem(k,v)}catch(_){}}
function termTheme(){const t={...TTHEMES[T.theme]};delete t.name;return t}
function termApply(){const th=termTheme();
  for(const t of T.tabs){t.term.options.fontSize=T.fs;t.term.options.theme=th;t.el.style.background=th.background}
  termBg();layoutTerms(true);const s=$('#tsetp');if(s)tsetDraw(s)}
function termBg(){const b=$('.tpbox');if(b)b.style.setProperty('--tbg',TTHEMES[T.theme].background)}
function termFont(d){T.fs=d===0?13:Math.max(8,Math.min(32,T.fs+d));lsSet('kubeock.tfont',String(T.fs));termApply();toast(`Font size ${T.fs}`,'info',900)}
// addons are optional: the terminal works without them (no internet → no search / links)
function termAddons(tab){
  try{if(window.SearchAddon){tab.search=new SearchAddon.SearchAddon();tab.term.loadAddon(tab.search)}}catch(_){}
  try{if(window.WebLinksAddon)tab.term.loadAddon(new WebLinksAddon.WebLinksAddon((e,uri)=>{if(e.ctrlKey||e.metaKey)window.open(uri,'_blank','noopener');else toast('Ctrl+click opens the link','info',1500)}))}catch(_){}
  tab.el.style.background=termTheme().background}
// keys that the terminal keeps for itself (returns true when handled)
function termKeys(tab,e){if(e.type!=='keydown'||!e.ctrlKey||e.altKey||e.metaKey)return false;const k=e.key;
  if(e.shiftKey&&(k==='F'||k==='f')){termFind();return true}
  if(!e.shiftKey&&(k==='='||k==='+')){termFont(1);return true}
  if(!e.shiftKey&&k==='-'){termFont(-1);return true}
  if(!e.shiftKey&&k==='0'){termFont(0);return true}
  return false}
// ---- find in the terminal output ----
function termFind(){const t=curTab();if(!t)return;
  if(!t.search){toast('Search needs the terminal search add-on (internet needed for cdn.jsdelivr.net)','bad');return}
  let b=$('#tfindb');if(!b){b=document.createElement('div');b.id='tfindb';b.className='tfindb';$('.tpbox').appendChild(b);
    b.innerHTML=`<span>${ic('search',13)}</span><input id="tfq" placeholder="Find in terminal" autocomplete="off" spellcheck="false">
      <label title="Match case"><input type="checkbox" id="tfc">Aa</label><label title="Regular expression"><input type="checkbox" id="tfr">.*</label>
      <span id="tfn" class="dim small"></span><button class="btn ghost sm" id="tfp" title="Previous (Shift+Enter)">↑</button><button class="btn ghost sm" id="tfx" title="Next (Enter)">↓</button><button class="btn ghost sm" id="tfz" title="Close (Esc)">${ic('x',12)}</button>`;
    const q=$('#tfq'),opt=()=>({caseSensitive:$('#tfc').checked,regex:$('#tfr').checked,decorations:{matchBackground:'#7c5cff66',activeMatchBackground:'#ffb020',matchOverviewRuler:'#7c5cff',activeMatchColorOverviewRuler:'#ffb020'}});
    const go=back=>{const t=curTab();if(!t||!t.search)return;const v=q.value;if(!v){t.search.clearDecorations();$('#tfn').textContent='';return}
      let ok=false;try{ok=back?t.search.findPrevious(v,opt()):t.search.findNext(v,opt())}catch(_){}
      $('#tfn').textContent=ok?'':'no match';q.classList.toggle('bad',!ok)};
    q.oninput=()=>go(false);q.onkeydown=e=>{if(e.key==='Enter'){e.preventDefault();go(e.shiftKey)}if(e.key==='Escape')termFindClose()};
    $('#tfc').onchange=$('#tfr').onchange=()=>go(false);$('#tfp').onclick=()=>go(true);$('#tfx').onclick=()=>go(false);$('#tfz').onclick=termFindClose}
  b.classList.remove('hidden');const sel=t.term.getSelection();if(sel&&!sel.includes('\n'))$('#tfq').value=sel;$('#tfq').focus();$('#tfq').select()}
function termFindClose(){const b=$('#tfindb');if(b)b.classList.add('hidden');for(const t of T.tabs)try{t.search&&t.search.clearDecorations()}catch(_){}const t=curTab();if(t)t.term.focus()}
// ---- save what the terminal shows (scrollback included) to a text file ----
function termText(term){const b=term.buffer.active,out=[];let line='';
  for(let i=0;i<b.length;i++){const l=b.getLine(i);if(!l)continue;const s=l.translateToString(true);if(l.isWrapped)line+=s;else{if(i)out.push(line);line=s}}
  out.push(line);while(out.length&&!out[out.length-1].trim())out.pop();return out.join('\n')+'\n'}
function termSave(){const t=curTab();if(!t)return;const name=(t.title||t.server+(t.container?'-'+t.container:'')).replace(/[^\w.-]+/g,'_');
  const a=document.createElement('a');a.href=URL.createObjectURL(new Blob([termText(t.term)],{type:'text/plain'}));
  a.download=`${name}-${new Date().toISOString().slice(0,19).replace(/[T:]/g,'-')}.log`;document.body.appendChild(a);a.click();a.remove();toast('Terminal output saved','ok',1500)}
// ---- rename a tab (double-click it) ----
async function termRename(id){const t=T.tabs.find(x=>x.id===id);if(!t)return;
  modal(`<h3>${ic('term',18)} Rename tab</h3><input id="trn" value="${esc(t.title||'')}" placeholder="${esc(t.server)}" maxlength="40"><p class="small dim">Leave empty to show the server name again.</p>
    <div class="row end"><button class="btn ghost" id="trnno">Cancel</button><button class="btn primary" id="trnok">Save</button></div>`);
  const i=$('#trn');i.focus();i.select();const ok=()=>{t.title=i.value.trim();closeModal();renderTermTabs();layoutTerms(false);t.term.focus()};
  $('#trnok').onclick=ok;$('#trnno').onclick=()=>{closeModal();t.term.focus()};i.onkeydown=e=>{if(e.key==='Enter')ok();if(e.key==='Escape'){closeModal();t.term.focus()}}}
$('#ttabs').addEventListener('dblclick',e=>{const a=e.target.closest('[data-tid]');if(a&&!e.target.closest('[data-tclose]'))termRename(+a.dataset.tid)});
// ---- save a new snippet from the terminal (selection or the line being typed) ----
async function snipNew(){const t=curTab();let cmd=t?(t.term.getSelection()||''):'';
  if(!cmd&&t&&typeof sgRead==='function'){const r=sgRead(t);if(r)cmd=r.text}
  modal(`<h3>${ic('play',18)} New snippet</h3><label class="small">Name</label><input id="snn" placeholder="e.g. Restart nginx" maxlength="60">
    <label class="small" style="margin-top:8px;display:block">Command</label><textarea id="snc" rows="4" class="mono" placeholder="systemctl restart nginx">${esc(cmd.trim())}</textarea>
    <label class="small" style="display:flex;gap:6px;align-items:center;margin-top:8px"><input type="checkbox" id="sns"> Run with sudo</label>
    <p class="small dim">Snippets are the same list as <b>Run command</b>. In the terminal a snippet is typed for you — Enter is up to you.</p>
    <div class="row end"><button class="btn ghost" id="snno">Cancel</button><button class="btn primary" id="snok">Save snippet</button></div>`);
  $('#snn').focus();$('#snno').onclick=()=>{closeModal();t&&t.term.focus()};
  $('#snok').onclick=async()=>{try{await api('/api/cmds',{op:'save',name:$('#snn').value,cmd:$('#snc').value,sudo:$('#sns').checked});closeModal();toast('Snippet saved','ok');t&&t.term.focus()}catch(e){toast(esc(e.message),'bad')}}}
// ---- the ⚙ menu: font size, theme, find, save output, clear ----
function tsetDraw(p){p.innerHTML=`<div class="tsrow"><span>Font size</span><span class="row" style="gap:4px"><button class="btn ghost sm" data-tf="-1">A−</button><b style="min-width:26px;text-align:center">${T.fs}</b><button class="btn ghost sm" data-tf="1">A+</button><button class="btn ghost sm" data-tf="0" title="Reset (Ctrl+0)">Reset</button></span></div>
  <div class="tsl">Color theme</div><div class="tsthemes">${Object.entries(TTHEMES).map(([k,v])=>`<button class="tsth${k===T.theme?' on':''}" data-tt="${k}" style="background:${v.background};color:${v.foreground}"><span>${esc(v.name)}</span><i style="background:${v.red}"></i><i style="background:${v.green}"></i><i style="background:${v.yellow}"></i><i style="background:${v.blue}"></i><i style="background:${v.magenta}"></i></button>`).join('')}</div>
  <div class="tsl">This tab</div>
  <button class="tsi" data-ta="find">${ic('search',14)} Find in output <kbd>Ctrl Shift F</kbd></button>
  <button class="tsi" data-ta="save">${ic('download',14)} Save output to a file</button>
  <button class="tsi" data-ta="clear">${ic('x',14)} Clear the screen</button>
  <button class="tsi" data-ta="rename">${ic('edit',14)} Rename tab <kbd>double-click</kbd></button>
  <button class="tsi" data-ta="snip">${ic('play',14)} Save selection as a snippet</button>
  <div class="tsl">Layouts <span style="text-transform:none;letter-spacing:0">(split + open servers)</span></div>
  ${tlGet().map((l,i)=>`<div class="tsi tlrow"><span class="grow" data-tlo="${i}" title="Open: ${esc(l.tabs.map(t=>t.server+(t.container?' › '+t.container:'')).join(', '))}">${ic('term',14)} ${esc(l.name)} <span class="dim small">${l.tabs.length} · ${esc(l.split)}</span></span><span class="tx" data-tld="${i}" title="Delete">${ic('x',11)}</span></div>`).join('')}
  <button class="tsi" data-ta="tlsave">${ic('plus',14)} Save the open terminals as a layout</button>
  <div class="dim small" style="padding:8px 4px 2px">Ctrl+= / Ctrl+− change the font size · Ctrl+click opens a link</div>`}
function tsetOpen(btn){let p=$('#tsetp');if(p){p.remove();return}
  p=document.createElement('div');p.id='tsetp';p.className='k8nsp tsetp';document.body.appendChild(p);
  const r=btn.getBoundingClientRect();p.style.left=Math.max(8,Math.min(r.right-300,innerWidth-310))+'px';p.style.width='300px';
  tsetDraw(p);if(r.top>p.offsetHeight+16)p.style.bottom=(innerHeight-r.top+6)+'px';else{p.style.top=(r.bottom+6)+'px';p.style.maxHeight=(innerHeight-r.bottom-16)+'px';p.style.overflow='auto'}const close=()=>{p.remove();removeEventListener('pointerdown',off,true)},off=e=>{if(!p.contains(e.target)&&!btn.contains(e.target))close()};setTimeout(()=>addEventListener('pointerdown',off,true));
  p.onclick=e=>{const f=e.target.closest('[data-tf]');if(f)return termFont(+f.dataset.tf);
    const td=e.target.closest('[data-tld]');if(td){const a=tlGet();a.splice(+td.dataset.tld,1);tlSet(a);return tsetDraw(p)}
    const to=e.target.closest('[data-tlo]');if(to){close();return tlOpen(tlGet()[+to.dataset.tlo])}
    const th=e.target.closest('[data-tt]');if(th){T.theme=th.dataset.tt;lsSet('kubeock.ttheme',T.theme);return termApply()}
    const a=e.target.closest('[data-ta]');if(!a)return;close();const t=curTab();
    ({find:termFind,save:termSave,clear:()=>{if(t){t.term.clear();t.term.focus()}},rename:()=>t&&termRename(t.id),snip:snipNew,tlsave:tlSave})[a.dataset.ta]()}}
termBg();$('#tset').onclick=e=>tsetOpen(e.currentTarget);$('#tfind').onclick=termFind;

// ---- terminal layouts: the split and which servers are open, reopened in one click (kept in this browser) ----
function tlGet(){try{return JSON.parse(localStorage.getItem('kubeock.tlayouts'))||[]}catch(_){return []}}
function tlSet(a){lsSet('kubeock.tlayouts',JSON.stringify(a.slice(0,30)))}
function tlSave(){const order=T.split>1?T.panes.filter(x=>x!=null):T.tabs.map(t=>t.id);
  const tabs=[...order,...T.tabs.map(t=>t.id).filter(x=>!order.includes(x))].map(id=>T.tabs.find(t=>t.id===id)).filter(t=>t&&!t.db&&!t.k8s&&!t.container).map(t=>({server:t.server,container:t.container||'',title:t.title||''}));
  if(!tabs.length)return toast('Open a server terminal first (container, database and Kubernetes shells are not saved)','info');
  modal(`<h3>${ic('term',18)} Save layout</h3><input id="tln" placeholder="e.g. prod web servers" maxlength="40"><p class="small dim">${tabs.length} terminal${tabs.length>1?'s':''}: ${esc(tabs.map(t=>t.server+(t.container?' › '+t.container:'')).join(', '))} · split ${esc(T.layout)}</p>
    <div class="row end"><button class="btn ghost" id="tlno">Cancel</button><button class="btn primary" id="tlok">Save</button></div>`);
  const i=$('#tln');i.focus();const ok=()=>{const n=i.value.trim()||tabs.map(t=>t.server).join(' + ');tlSet([{name:n,split:T.layout,tabs},...tlGet().filter(x=>x.name!==n)]);closeModal();toast(`Layout <b>${esc(n)}</b> saved — open it from the Aa menu`,'ok')};
  $('#tlok').onclick=ok;$('#tlno').onclick=closeModal;i.onkeydown=e=>{if(e.key==='Enter')ok();if(e.key==='Escape')closeModal()}}
async function tlOpen(l){if(!l)return;setSplit(l.split||'1');
  for(const t of l.tabs){await openTerm(t.server,t.container?{container:t.container}:{});const c=curTab();if(c&&t.title){c.title=t.title;renderTermTabs();layoutTerms(false)}}}
