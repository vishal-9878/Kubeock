// ---------- alert channels, maintenance mode, monitor alerts ----------
var AL={ch:[],maint:{},mon:[],fc:[],t:0};
const ALCH={telegram:['send','Telegram'],slack:['send','Slack'],discord:['send','Discord'],webhook:['link','Webhook']};
async function alLoadSrv(){if(EMBED)return;try{const [a,m,x,k]=await Promise.all([raw('/api/alerts',{op:'get'}),raw('/api/monitors',{op:'list'}),raw('/api/metrics',{op:'summary'}),raw('/api/kubeconfig',{op:'expiring'})]);if(k&&k.ok)AL.kc=k.expiring||[];if(x.ok)AL.fc=x.servers.filter(s=>s.full_in!=null&&s.full_in<14);
    if(a.ok){AL.ch=a.channels;AL.maint=a.maint}if(m.ok)AL.mon=m.monitors;AL.t=Date.now()}catch(_){}
  if(!ALT&&AL.ch.some(c=>c.on))alWatch()}
const alInMaint=s=>!!(s&&AL.maint[s]&&AL.maint[s]*1000>Date.now());
function alMonAlerts(){const A=[];for(const e of AL.kc||[])A.push({lv:e.days<7?'bad':'warn',t:e.days<0?`Kubeconfig ${e.ctx}: ${e.what} expired`:`Kubeconfig ${e.ctx}: ${e.what} expires in ${Math.max(0,Math.floor(e.days))} days`,s:'update it in Kubeconfig',go:{kc:1}});for(const s of AL.fc)A.push({lv:s.full_in<3?'bad':'warn',t:`Disk on ${s.server} full in ~${Math.max(1,Math.round(s.full_in))} days`,s:`growing ${s.slope}% a day`,go:{srv:s.server}});for(const m of AL.mon){const l=m.last;if(!m.on||!l||l.ok)continue;
    if(m.type==='ssl')A.push({lv:l.days!=null&&l.days>3?'warn':'bad',t:l.days!=null&&l.days>0?`SSL ${m.host}: expires in ${Math.floor(l.days)} days`:`SSL ${m.host}: ${l.err}`,s:m.name,go:{mon:m.id}});
    else A.push({lv:'bad',t:`${m.name} is down`,s:l.err||('HTTP '+l.code),go:{mon:m.id}})}return A}
// send the new alerts to the alert channels (servers in maintenance are dropped there too)
async function alSend(list){if(!AL.ch.some(c=>c.on)||!list.length)return;
  try{const j=await api('/api/alerts',{op:'notify',alerts:list.map(a=>({lv:a.lv,t:a.t,s:a.s,server:a.go&&a.go.srv||''}))});
    const bad=(j.sent||[]).filter(x=>!x.ok);if(bad.length)toast(`Could not send alerts to ${bad.map(x=>esc((AL.ch.find(c=>c.id===x.id)||{}).name||'a channel')).join(', ')}: ${esc(bad[0].error)}`,'bad',8000)}catch(_){}}
function alExtra(){const el=$('#alx');if(!el)return;const srv=((D.idx||{}).servers||[]).map(s=>s.name).sort(byName),mt=Object.entries(AL.maint).filter(([,t])=>t*1000>Date.now());
  el.innerHTML=`<div class="alsec"><div class="alsech"><b>${ic('send',14)} Send alerts to</b><span class="dim small">Telegram, Slack, Discord or any webhook — new alerts are posted while Kubeock watches</span><span class="grow"></span><button class="btn sm" id="alchadd">${ic('plus',12)} Add channel</button></div>
    <div id="alchf"></div>
    ${AL.ch.length?`<div class="alchl">${AL.ch.map(c=>`<div class="alch"><label class="toggle"><input type="checkbox" data-alon="${c.id}" ${c.on?'checked':''}><span></span></label>
        <span class="alcht">${ic(ALCH[c.type][0],13)} <b>${esc(c.name)}</b> <span class="dim small">${esc(ALCH[c.type][1])} · ${esc(c.type==='telegram'?`chat ${c.chat} · ${c.token}`:c.url)} · ${c.min==='bad'?'errors only':'warnings + errors'}</span></span>
        <span class="grow"></span><button class="btn sm ghost" data-altest="${c.id}">Test</button><button class="icon-btn sm" data-aled="${c.id}" title="Edit">${ic('edit',13)}</button><button class="icon-btn sm" data-aldel="${c.id}" title="Remove">${ic('trash',13)}</button></div>`).join('')}</div>`
      :'<div class="dim small" style="padding:6px 2px">No channels yet — alerts only show here and as desktop notifications.</div>'}</div>
  <div class="alsec"><div class="alsech"><b>${ic('cog',14)} Maintenance mode</b><span class="dim small">no alerts for a server while you work on it</span></div>
    ${mt.length?mt.map(([s,t])=>`<div class="alch"><span class="ddot warn"></span><b>${esc(s)}</b><span class="dim small">until ${esc(new Date(t*1000).toLocaleString([],{weekday:'short',hour:'2-digit',minute:'2-digit'}))}</span><span class="grow"></span><button class="btn sm ghost" data-alend="${esc(s)}">End now</button></div>`).join(''):''}
    <div class="row" style="gap:8px;align-items:center;margin-top:6px"><select id="almsrv" style="width:auto;max-width:220px">${srv.map(s=>`<option>${esc(s)}</option>`).join('')||'<option value="">no servers</option>'}</select>
      <select id="almmin" style="width:auto">${[[30,'30 minutes'],[60,'1 hour'],[120,'2 hours'],[240,'4 hours'],[480,'8 hours'],[1440,'24 hours']].map(([v,l])=>`<option value="${v}">${l}</option>`).join('')}</select>
      <button class="btn sm" id="almgo" ${srv.length?'':'disabled'}>${ic('clock',12)} Start maintenance</button></div></div>`;
  $('#alchadd').onclick=()=>alChForm(null);
  $('#almgo').onclick=async()=>{try{await api('/api/alerts',{op:'maint_set',server:$('#almsrv').value,minutes:+$('#almmin').value});await alLoadSrv();alExtra();if(D.idx)renderDash();toast(`Maintenance on for <b>${esc($('#almsrv').value)}</b>`,'ok')}catch(e){toast(esc(e.message),'bad')}};
  el.onclick=async e=>{const b=e.target.closest('button');if(!b)return;
    if(b.dataset.alend){try{await api('/api/alerts',{op:'maint_set',server:b.dataset.alend,minutes:0});await alLoadSrv();alExtra();if(D.idx)renderDash()}catch(er){toast(esc(er.message),'bad')}}
    if(b.dataset.altest){b.disabled=true;try{await api('/api/alerts',{op:'test',id:b.dataset.altest});toast('Test message sent','ok')}catch(er){toast(esc(er.message),'bad')}b.disabled=false}
    if(b.dataset.aled)alChForm(AL.ch.find(c=>c.id===b.dataset.aled));
    if(b.dataset.aldel){const c=AL.ch.find(x=>x.id===b.dataset.aldel);if(!sure2(b,`Remove ${c.name}?`))return;try{await api('/api/alerts',{op:'delete_channel',id:c.id});await alLoadSrv();alExtra()}catch(er){toast(esc(er.message),'bad')}}};
  el.onchange=async e=>{const id=e.target.dataset.alon;if(!id)return;const c=AL.ch.find(x=>x.id===id);try{await api('/api/alerts',{op:'save_channel',id,type:c.type,name:c.name,min:c.min,chat:c.chat,on:e.target.checked});await alLoadSrv()}catch(er){toast(esc(er.message),'bad');alExtra()}}}
// two-step inline confirm on the button itself (no dialog over the settings dialog)
function sure2(b,msg){if(b.dataset.sure)return true;b.dataset.sure=1;const t=b.innerHTML;b.innerHTML='Sure?';b.title=msg;setTimeout(()=>{if(b.isConnected){delete b.dataset.sure;b.innerHTML=t}},3000);return false}
function alChForm(c){const f=$('#alchf');if(!f)return;const t=c?c.type:'telegram';
  const fields=t=>t==='telegram'?`<input id="alcf_token" type="password" placeholder="${c?'bot token (leave empty to keep '+esc(c.token)+')':'bot token from @BotFather — 123456789:AA…'}" autocomplete="off"><input id="alcf_chat" placeholder="chat id — 123456789, -100… or @channel" value="${esc(c?c.chat||'':'')}">`
    :`<input id="alcf_url" type="password" placeholder="${c?'webhook URL (leave empty to keep the saved one)':t==='slack'?'https://hooks.slack.com/services/…':t==='discord'?'https://discord.com/api/webhooks/…':'https://… (receives a JSON POST)'}" autocomplete="off">`;
  f.innerHTML=`<div class="alchform"><div class="row" style="gap:8px;flex-wrap:wrap"><select id="alcf_type" style="width:auto" ${c?'disabled':''}>${Object.entries(ALCH).map(([k,[,l]])=>`<option value="${k}" ${k===t?'selected':''}>${l}</option>`).join('')}</select>
      <input id="alcf_name" placeholder="Name, e.g. On-call" value="${esc(c?c.name:'')}" style="flex:1;min-width:140px">
      <select id="alcf_min" style="width:auto"><option value="warn">Warnings + errors</option><option value="bad" ${c&&c.min==='bad'?'selected':''}>Errors only</option></select></div>
    <div class="row" id="alcf_f" style="gap:8px;flex-wrap:wrap;margin-top:6px">${fields(t)}</div>
    <div class="row end" style="gap:8px;margin-top:8px"><span id="alcf_err" class="err grow small"></span><button class="btn sm ghost" id="alcf_x">Cancel</button><button class="btn sm primary" id="alcf_ok">${ic('check',12)} Save channel</button></div></div>`;
  $('#alcf_type').onchange=e=>{$('#alcf_f').innerHTML=fields(e.target.value)};$('#alcf_x').onclick=()=>f.innerHTML='';
  $('#alcf_ok').onclick=async()=>{const ty=$('#alcf_type').value,v=id=>{const x=$('#alcf_'+id);return x?x.value.trim():''};
    try{await api('/api/alerts',{op:'save_channel',id:c?c.id:'',type:ty,name:v('name'),min:v('min'),token:v('token'),chat:v('chat'),url:v('url'),on:c?c.on:true});
      await alLoadSrv();alExtra();toast('Channel saved — press Test to check it','ok')}catch(e){$('#alcf_err').textContent=e.message}}}
if(!EMBED&&!OD){setTimeout(alLoadSrv,1500);setInterval(alLoadSrv,60000)}
