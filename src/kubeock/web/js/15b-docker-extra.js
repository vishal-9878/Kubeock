// ---------- Docker extras: whole-stack actions on the project header, structured inspect ----------
const STACK_CMDS=[['up','Up (apply changes)','up','docker compose up -d'],['pull','Pull & up','download','docker compose pull && up -d'],['restart','Restart all','restart','docker compose restart'],
  ['stop','Stop all','stop','docker compose stop'],['start','Start all','play','docker compose start'],['down','Down (remove containers)','trash','docker compose down'],['logs','Logs (all services)','logs','docker compose logs']];
function stackMenu(btn,k){let p=$('#stkm');if(p){p.remove();return}const arr=groupItems(k),c=arr.find(x=>x.files&&x.files.length);if(!c)return;
  p=document.createElement('div');p.id='stkm';p.className='k8nsp stkm';document.body.appendChild(p);const r=btn.getBoundingClientRect();
  p.style.left=Math.max(8,Math.min(r.right-240,innerWidth-250))+'px';p.style.top=(r.bottom+4)+'px';p.style.width='240px';
  p.innerHTML=`<div class="dim small" style="padding:6px 8px">Stack <b>${esc(c.project)}</b> · ${esc(c.server)}</div>`+STACK_CMDS.map(([k2,l,i])=>`<button class="tsi${k2==='down'?' bad':''}" data-sk="${k2}">${ic(i,14)} ${l}</button>`).join('');
  const close=()=>{p.remove();removeEventListener('pointerdown',off,true)},off=e=>{if(!p.contains(e.target)&&!btn.contains(e.target))close()};setTimeout(()=>addEventListener('pointerdown',off,true));
  p.onclick=e=>{const b=e.target.closest('[data-sk]');if(!b)return;close();stackRun(c,b.dataset.sk,arr)}}
async function stackRun(c,cmd,arr){const [,l,,label]=STACK_CMDS.find(x=>x[0]===cmd);
  if(cmd==='logs')return stackLogs(c);
  const warn={down:'<b>All containers of this stack are stopped and removed</b> (volumes are kept). Bring it back with <i>Up</i>.',stop:'Every service of the stack stops.',restart:'Every service restarts — a short downtime.'}[cmd]||'Only services whose config or image changed get recreated.';
  if(!await confirmBox(`Run <code>${esc(label)}</code> for stack <b>${esc(c.project)}</b> on <b>${esc(c.server)}</b> (${arr.length} container${arr.length>1?'s':''})?<br><span class="small">${warn}</span>`,l,['down','stop','restart'].includes(cmd)))return;
  dlg2(`<h3>${ic('box',18)} ${esc(label)} <span class="dim small">${esc(c.project)} · ${esc(c.server)}</span></h3><pre class="term chrome" id="stko" style="max-height:60vh;overflow:auto"><span class="spin"></span> running…</pre>
    <div class="row end" style="margin-top:8px"><button class="btn ghost" id="d2no">Close</button></div>`);$('#d2no').onclick=closeDlg2;
  try{const j=await api('/api/compose',{server:c.server,name:c.name,cmd});const o=$('#stko');if(o)o.innerHTML=colorize(j.output||'(no output)')+(j.rc?`\n<span class="e">✗ exit ${j.rc}</span>`:`\n<span class="ok">✓ done</span>`);
    toast(`${esc(l)}: <b>${esc(c.project)}</b>${j.rc?' failed':''}`,j.rc?'bad':'ok');if(S.view==='list')scan(S.fserver||c.server)}
  catch(e){const o=$('#stko');if(o)o.innerHTML=`<span class="e">${esc(e.message)}</span>`}}
async function stackLogs(c){const st={tail:300,ts:false,q:''};
  dlg2(`<h3>${ic('logs',18)} Logs · stack ${esc(c.project)} <span class="dim small">${esc(c.server)} · all services</span></h3>
    <div class="row" style="gap:8px;margin-bottom:8px"><select id="skt" style="width:auto"><option value="100">last 100 each</option><option value="300" selected>last 300 each</option><option value="1000">last 1000 each</option></select>
      <label class="small" style="display:flex;gap:5px;align-items:center;margin:0"><input type="checkbox" id="skts"> timestamps</label>
      <div class="search" style="flex:1"><span>${ic('search',13)}</span><input id="skq" placeholder="Filter / highlight"></div><button class="btn sm" id="skr">${ic('restart',13)}</button><button class="btn sm ghost" id="skd" title="Download">${ic('download',13)}</button></div>
    <pre class="term chrome" id="sklo" style="height:60vh;overflow:auto"><span class="spin"></span></pre><div class="row end" style="margin-top:8px"><button class="btn ghost" id="d2no">Close</button></div>`);
  $('#mbox2').className='box xl';$('#d2no').onclick=closeDlg2;let text='';
  const show=()=>{const o=$('#sklo');if(!o)return;const q=$('#skq').value.toLowerCase();o.innerHTML=colorHL(q?text.split('\n').filter(l=>l.toLowerCase().includes(q)).join('\n'):text,$('#skq').value);o.scrollTop=o.scrollHeight};
  const load=async()=>{try{const j=await api('/api/compose',{server:c.server,name:c.name,cmd:'logs',tail:$('#skt').value,timestamps:$('#skts').checked});text=j.output||'(no logs)'}catch(e){text='ERROR: '+e.message}show()};
  $('#skt').onchange=$('#skts').onchange=$('#skr').onclick=load;$('#skq').oninput=show;
  $('#skd').onclick=()=>{const a=document.createElement('a');a.href=URL.createObjectURL(new Blob([text],{type:'text/plain'}));a.download=`${c.project}-${c.server}.log`;document.body.appendChild(a);a.click();a.remove()};load()}
// structured inspect (tables) with the raw JSON one click away
function inspectInfo(b,c,j){const i=j.info;if(!i){return false}
  const host=(c.server&&((S.fleet.find(x=>x.name===c.server)||{}).host||'').replace(/^.*@/,''))||c.server;
  const tbl=(head,rows)=>rows.length?`<table class="kt itbl"><thead><tr>${head.map(h=>`<th>${h}</th>`).join('')}</tr></thead><tbody>${rows.join('')}</tbody></table>`:'<div class="dim small" style="padding:4px 0 8px">none</div>';
  const sec=(t,ico,h)=>`<div class="isec"><h4>${ic(ico,14)} ${t}</h4>${h}</div>`;
  const kv=[['Image',i.image],['Command',(i.entrypoint?i.entrypoint+' ':'')+i.cmd],['Working dir',i.workdir],['User',i.user],['Restart policy',i.restart],['Restarts',i.restarts],['Created',i.created.replace('T',' ')],['Started',i.started.replace('T',' ')],
    ['Limits',(i.memory?fmtB(i.memory)+' memory':'no memory limit')+' · '+(i.cpus?i.cpus+' CPUs':'no CPU limit')]];
  b.innerHTML=`<div class="row end" style="margin-bottom:6px"><button class="btn sm ghost" id="iraw">${ic('code',13)} Raw JSON</button></div><div class="iwrap">
    ${i.health?`<div class="note ${i.health.status==='healthy'?'good':i.health.status==='unhealthy'?'bad':''}" style="margin-bottom:8px"><b>Health: ${esc(i.health.status||'?')}</b>${i.health.fails?` · ${i.health.fails} failing checks in a row`:''}${i.health.last?`<pre class="small" style="white-space:pre-wrap;margin:4px 0 0">${esc(i.health.last)}</pre>`:''}</div>`:''}
    ${sec('General','info',`<table class="kt itbl"><tbody>${kv.map(([k,v])=>`<tr><td class="dim nowrap">${k}</td><td class="mono small">${esc(String(v??''))}</td></tr>`).join('')}</tbody></table>`)}
    ${sec('Ports','globe',tbl(['Container','On the server',''],i.ports.map(p=>{const hp=(p.host||'').split(':').pop();return `<tr><td class="mono">${esc(p.container)}</td><td class="mono">${esc(p.host||'not published')}</td><td>${hp&&/^\d+$/.test(hp)&&p.container.endsWith('/tcp')?`<a href="http://${esc(host)}:${hp}" target="_blank" rel="noopener">open ${ic('link',11)}</a>`:''}</td></tr>`})))}
    ${sec('Environment','list',tbl(['Name','Value'],i.env.map(([k,v])=>`<tr><td class="mono small nowrap">${esc(k)}</td><td class="mono small ival">${/pass|secret|token|key/i.test(k)?`<span class="imask" data-iv="${esc(v)}">•••••• <a>show</a></span>`:esc(v)}</td></tr>`)))}
    ${sec('Mounts','disk',tbl(['Type','Source','In the container','Mode'],i.mounts.map(m=>`<tr><td>${esc(m.type||'')}</td><td class="mono small">${esc(m.src||'')}</td><td class="mono small">${esc(m.dst||'')}</td><td>${m.rw?'rw':'<b>ro</b>'}</td></tr>`)))}
    ${sec('Networks','link',tbl(['Network','IP','Aliases'],i.networks.map(n=>`<tr><td>${esc(n.name)}</td><td class="mono">${esc(n.ip||'')}</td><td class="small">${esc((n.aliases||[]).join(', '))}</td></tr>`)))}
    ${sec('Labels','tagi',tbl(['Label','Value'],i.labels.map(([k,v])=>`<tr><td class="mono small">${esc(k)}</td><td class="mono small ival">${esc(v)}</td></tr>`)))}</div>`;
  b.onclick=e=>{const m=e.target.closest('.imask');if(m){m.textContent=m.dataset.iv;m.classList.remove('imask')}};
  $('#iraw').onclick=()=>{b.onclick=null;b.innerHTML='<pre id="ins" class="term" style="flex:1"></pre>';$('#ins').innerHTML=esc(j.output).replace(/(&quot;[^&]*?&quot;)(\s*:)/g,'<span class="p">$1</span>$2').replace(/:\s(&quot;.*?&quot;)/g,': <span class="ok">$1</span>')};
  return true}
