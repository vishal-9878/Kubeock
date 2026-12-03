// ---------- AI assistant: questions about your infrastructure (read-only tools, off by default) ----------
const AS={id:null,log:[],st:null,busy:false};
const ASQ=['Which containers are stopped or crashing?','Which pods restarted in the last 24 hours and why?','Which servers have a disk over 80%?','Any errors in the logs in the last hour?','Is any website or certificate down?'];
const ASTL={list_servers:'servers',list_containers:'containers',list_pm2:'PM2',list_clusters:'clusters',k8s_problems:'pod problems',k8s_overview:'cluster overview',search_logs:'logs',metrics:'metrics',monitors:'monitors',activity:'activity'};
async function openAssistant(){try{AS.st=await api('/api/assistant',{op:'status'})}catch(e){toast(esc(e.message),'bad');return}
  if(!AS.st.on||!AS.st.sdk)return asSettings();
  modal(`<div class="form asm"><h3><span class="bigic" style="width:36px;height:36px;border-radius:11px">${ic('send',18)}</span> Ask about your infrastructure <span class="dim small" style="font-weight:400">read-only · ${esc(AS.st.model)}</span>
      <span class="grow"></span><button class="icon-btn" id="asnew" title="New conversation">${ic('plus',15)}</button><button class="icon-btn" id="ascfg" title="Assistant settings">${ic('cog',15)}</button></h3>
    <div id="aslog" class="aslog"></div>
    <div class="asbar"><textarea id="asq" rows="1" placeholder="e.g. Why does the api container keep restarting?"></textarea><button class="btn primary" id="asgo">${ic('send',14)}</button></div>
    <div class="dim small" style="margin-top:6px">It can look at servers, containers, PM2, pods, logs, metrics, monitors and activity — and cannot change anything. What it reads is sent to Anthropic's API.</div>
    <div class="row end" style="margin-top:8px"><button class="btn ghost" id="mno">Close</button></div></div>`,'xwide');
  $('#mno').onclick=closeModal;$('#ascfg').onclick=asSettings;$('#asnew').onclick=async()=>{if(AS.id)api('/api/assistant',{op:'forget',id:AS.id}).catch(()=>{});AS.id=null;AS.log=[];asDraw()};
  const q=$('#asq');q.onkeydown=e=>{if(e.key==='Enter'&&!e.shiftKey){e.preventDefault();asSend()}};q.oninput=()=>{q.style.height='auto';q.style.height=Math.min(140,q.scrollHeight)+'px'};
  $('#asgo').onclick=asSend;asDraw();q.focus()}
function asMd(t){let h=esc(t);const lines=h.split('\n'),out=[];let tbl=null,ul=false;
  const inl=s=>s.replace(/`([^`]+)`/g,'<code>$1</code>').replace(/\*\*([^*]+)\*\*/g,'<b>$1</b>');
  for(const l of lines){if(/^\s*\|.*\|\s*$/.test(l)){if(/^\s*\|[\s:|-]+\|\s*$/.test(l))continue;const cells=l.trim().slice(1,-1).split('|').map(c=>inl(c.trim()));
      if(!tbl){tbl=[];out.push(null)}tbl.push(cells);out[out.length-1]={tbl};continue}tbl=null;
    if(/^\s*[-*] /.test(l)){if(!ul){out.push('<ul>');ul=true}out.push('<li>'+inl(l.replace(/^\s*[-*] /,''))+'</li>');continue}
    if(ul){out.push('</ul>');ul=false}
    out.push(/^#{1,4} /.test(l)?'<b>'+inl(l.replace(/^#+ /,''))+'</b><br>':inl(l)+'<br>')}
  if(ul)out.push('</ul>');
  return out.map(x=>x&&x.tbl?`<table class="fct astbl">${x.tbl.map((r,i)=>`<tr>${r.map(c=>i?`<td>${c}</td>`:`<th>${c}</th>`).join('')}</tr>`).join('')}</table>`:x).join('').replace(/(<br>){3,}/g,'<br><br>')}
function asDraw(){const el=$('#aslog');if(!el)return;
  el.innerHTML=AS.log.length?AS.log.map(m=>m.q?`<div class="asq">${esc(m.q)}</div>`:m.busy?`<div class="asa"><span class="spin" style="width:12px;height:12px"></span> looking it up…</div>`
      :`<div class="asa ${m.err?'err':''}">${m.err?esc(m.err):asMd(m.a)}${m.calls&&m.calls.length?`<div class="ascalls">${ic('search',11)} looked at ${[...new Set(m.calls.map(c=>ASTL[c.tool]||c.tool))].map(esc).join(', ')}${m.calls.some(c=>!c.ok)?' <span class="kc-warn">(some lookups failed)</span>':''}</div>`:''}</div>`).join('')
    :`<div class="asempty"><b>Ask anything about your servers, containers and clusters</b><div class="asex">${ASQ.map(q=>`<button class="fccat" data-asx="${esc(q)}">${esc(q)}</button>`).join('')}</div></div>`;
  el.querySelectorAll('[data-asx]').forEach(b=>b.onclick=()=>{$('#asq').value=b.dataset.asx;asSend()});el.scrollTop=el.scrollHeight}
async function asSend(){const q=$('#asq').value.trim();if(!q||AS.busy)return;$('#asq').value='';$('#asq').style.height='auto';
  AS.busy=true;AS.log.push({q},{busy:true});asDraw();const pend=AS.log[AS.log.length-1];
  try{const j=await api('/api/assistant',{op:'ask',id:AS.id,q});AS.id=j.id;Object.assign(pend,{busy:false,a:j.text,calls:j.calls})}
  catch(e){Object.assign(pend,{busy:false,err:e.message})}
  AS.busy=false;asDraw()}
async function asSettings(){let st=AS.st;try{st=AS.st=await api('/api/assistant',{op:'status'})}catch(_){}
  modal(`<div class="form"><h3><span class="bigic" style="width:36px;height:36px;border-radius:11px">${ic('send',18)}</span> AI assistant</h3>
    <p class="small" style="margin-top:-2px">Ask questions about your infrastructure in plain language. It answers by <b>reading</b> what Kubeock sees — servers, containers, PM2, Kubernetes pods, logs, metrics, monitors, activity — and <b>cannot change anything</b>.</p>
    <div class="note warn small">What it reads (names, statuses, log lines) is sent to <b>Anthropic's API</b> to answer you, using your own API key and billed to it. It is off until you turn it on.</div>
    ${st.sdk?'':`<div class="note bad small" style="margin-top:8px">${ic('alert',13)} Needs the <code>anthropic</code> Python package on this computer: run <code>pip install anthropic</code> (in the Python Kubeock uses), then restart Kubeock.</div>`}
    <label class="toggle" style="margin-top:10px"><input type="checkbox" id="as_on" ${st.on?'checked':''}><span></span><div><b>Turn the assistant on</b></div></label>
    <label style="margin-top:8px">API key <span class="dim small">${st.has_key?'— a key is set (leave empty to keep it)':'— or leave empty to use ANTHROPIC_API_KEY / <code>ant auth login</code>'}</span></label>
    <input id="as_key" type="password" autocomplete="off" placeholder="${st.has_key?'••••••••':'sk-ant-…'}">
    <label style="margin-top:8px">Model</label><input id="as_model" value="${esc(st.model)}">
    <div class="dim small" style="margin-top:4px">Saved on this computer only (file readable by you only). Conversations are kept in memory until Kubeock closes.</div>
    <div class="row end" style="gap:8px;margin-top:12px">${st.has_key?'<button class="btn ghost" id="as_forget">Forget the saved key</button>':''}<span class="grow"></span><button class="btn ghost" id="mno">Cancel</button><button class="btn primary" id="myes">${ic('check',14)} Save</button></div></div>`);
  $('#mno').onclick=closeModal;
  if($('#as_forget'))$('#as_forget').onclick=async()=>{try{await api('/api/assistant',{op:'cfg',on:$('#as_on').checked,model:$('#as_model').value,forget_key:true});toast('Key removed','ok');asSettings()}catch(e){toast(esc(e.message),'bad')}};
  $('#myes').onclick=async()=>{try{const j=await api('/api/assistant',{op:'cfg',on:$('#as_on').checked,key:$('#as_key').value,model:$('#as_model').value});
      toast(j.on?'Assistant on':'Assistant off','ok');if(j.on&&st.sdk)openAssistant();else closeModal()}catch(e){toast(esc(e.message),'bad')}}}
