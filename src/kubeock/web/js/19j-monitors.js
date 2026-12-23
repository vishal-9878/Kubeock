// ---------- uptime monitors: URLs + SSL certificates ----------
const MN={list:[],t:null};
async function openMonitors(){
  modal(`<div class="form mnm"><h3><span class="bigic" style="width:36px;height:36px;border-radius:11px">${ic('globe',18)}</span> Monitors <span class="dim small" style="font-weight:400">websites, APIs and SSL certificates — checked while Kubeock runs</span></h3>
    <div id="mnf"></div><div id="mnl"><div class="uisk"><i></i><i></i><i></i><i></i><span class="dim small"><span class="spin"></span> loading…</span></div></div>
    <div class="row" style="gap:8px;margin-top:12px;align-items:center"><span class="small dim grow" id="mnsum"></span><button class="btn ghost" id="mno">Close</button><button class="btn primary" id="mnadd">${ic('plus',14)} Add monitor</button></div></div>`,'xwide');
  $('#mno').onclick=()=>{clearInterval(MN.t);closeModal()};$('#mnadd').onclick=()=>mnForm(null);
  await mnLoad();clearInterval(MN.t);MN.t=setInterval(()=>{if(!$('#mnl'))return clearInterval(MN.t);mnLoad()},20000)}
async function mnLoad(){try{MN.list=(await api('/api/monitors',{op:'list'})).monitors;AL.mon=MN.list}catch(e){if($('#mnl'))$('#mnl').innerHTML=`<div class="err">${esc(e.message)}</div>`;return}mnDraw()}
function mnState(m){const l=m.last;if(!m.on)return['dim','paused'];if(!l)return['dim','waiting'];if(l.ok)return['ok',m.type==='ssl'?`valid ${Math.floor(l.days)} days`:'up'];
  return m.type==='ssl'&&l.days!=null&&l.days>3?['warn',`expires in ${Math.floor(l.days)} days`]:['bad',m.type==='ssl'?'problem':'down']}
function mnSpark(m){const s=m.spark||[];if(!s.length)return '<span class="dim small">no data yet</span>';const mx=Math.max(...s.map(p=>p[2]||0),1);
  return `<div class="mnsp" title="last ${s.length} checks">${s.map(p=>`<i class="${p[1]?'':'bad'}" style="height:${p[1]&&p[2]!=null?Math.max(12,Math.round(p[2]/mx*100)):100}%" title="${esc(new Date(p[0]*1000).toLocaleTimeString())} · ${p[1]?(p[2]!=null?p[2]+' ms':'ok'):'failed'}"></i>`).join('')}</div>`}
function mnDraw(){const el=$('#mnl');if(!el)return;const L=MN.list,down=L.filter(m=>m.on&&m.last&&!m.last.ok).length;
  $('#mnsum').innerHTML=L.length?`${L.length} monitor${L.length>1?'s':''} · ${down?`<b style="color:var(--bad)">${down} with problems</b>`:'<b style="color:var(--ok)">all good</b>'}`:'';
  if(!L.length){el.innerHTML=`<div class="empty ecard"><div class="bigic">${ic('globe',22)}</div><b>No monitors yet</b><div class="emsg">Add your websites and APIs (status code, response time, a word that must be on the page) and the domains whose SSL certificates should not expire. Problems show in the bell and go to your alert channels.</div></div>`;return}
  el.innerHTML=`<div class="mnlist">${L.map(m=>{const [st,txt]=mnState(m),l=m.last;
    return `<div class="mnc ${st}"><div class="mnh"><span class="ddot ${st}"></span><b>${esc(m.name)}</b><span class="mnst ${st}">${esc(txt)}</span><span class="grow"></span>
        <button class="icon-btn sm" data-mnc="${m.id}" title="Check now">${ic('restart',13)}</button><button class="icon-btn sm" data-mne="${m.id}" title="Edit">${ic('edit',13)}</button><button class="icon-btn sm" data-mnd="${m.id}" title="Delete">${ic('trash',13)}</button></div>
      <div class="dim small mono mnurl">${esc(m.type==='ssl'?`${m.host}:${m.port}`:m.url)}${m.via?` · via ${esc(m.via)}`:''} · every ${m.every<60?m.every+' min':m.every/60+' h'}</div>
      ${m.type==='http'?`<div class="mnrow"><div><span class="dim small">uptime 24h</span><b>${m.uptime!=null?m.uptime+'%':'—'}</b></div><div><span class="dim small">avg</span><b>${m.avg_ms!=null?m.avg_ms+' ms':'—'}</b></div><div><span class="dim small">last</span><b>${l&&l.ms!=null?l.ms+' ms':'—'}</b></div>${mnSpark(m)}</div>`
        :`<div class="mnrow"><div><span class="dim small">expires</span><b>${l&&l.exp?esc(new Date(l.exp*1000).toLocaleDateString()):'—'}</b></div><div><span class="dim small">days left</span><b>${l&&l.days!=null?Math.floor(l.days):'—'}</b></div><div><span class="dim small">issuer</span><b>${esc(l&&l.issuer||'—')}</b></div></div>`}
      ${l&&!l.ok?`<div class="mnerr small">${ic('alert',12)} ${esc(l.err)}${m.down_since?` · since ${esc(ago(m.down_since*1000))}`:''}</div>`:''}
      <div class="dim small">${l?`checked ${esc(ago(l.t*1000))}`:'not checked yet'}</div></div>`}).join('')}</div>`;
  el.onclick=async e=>{const b=e.target.closest('button');if(!b)return;
    if(b.dataset.mnc){b.disabled=true;b.innerHTML='<span class="spin" style="width:12px;height:12px"></span>';try{await api('/api/monitors',{op:'check',id:b.dataset.mnc})}catch(er){toast(esc(er.message),'bad')}return mnLoad()}
    if(b.dataset.mne)return mnForm(MN.list.find(m=>m.id===b.dataset.mne));
    if(b.dataset.mnd){if(!sure2(b,'Delete this monitor and its history?'))return;try{await api('/api/monitors',{op:'delete',id:b.dataset.mnd});toast('Monitor deleted','ok')}catch(er){toast(esc(er.message),'bad')}return mnLoad()}}}
function mnForm(m){const f=$('#mnf');if(!f)return;let t=m?m.type:'http';const srv=((D.idx||{}).servers||[]).map(s=>s.name).sort(byName);
  const draw=()=>{f.innerHTML=`<div class="alchform"><div class="row" style="gap:6px;margin-bottom:8px"><button class="fccat ${t==='http'?'on':''}" data-mnt="http" ${m?'disabled':''}>${ic('globe',12)} Website / API</button><button class="fccat ${t==='ssl'?'on':''}" data-mnt="ssl" ${m?'disabled':''}>${ic('lock',12)} SSL certificate</button></div>
    <div class="row" style="gap:8px;flex-wrap:wrap">
      ${t==='http'?`<input id="mf_url" placeholder="https://example.com/health" value="${esc(m?m.url:'')}" style="flex:2;min-width:240px">`:`<input id="mf_host" placeholder="example.com (or example.com:8443)" value="${esc(m?m.host+(m.port!==443?':'+m.port:''):'')}" style="flex:2;min-width:220px">`}
      <input id="mf_name" placeholder="Name (optional)" value="${esc(m?m.name:'')}" style="flex:1;min-width:140px"></div>
    <div class="row" style="gap:10px;flex-wrap:wrap;margin-top:8px;align-items:center">
      ${t==='http'?`<label class="small">every <input id="mf_every" type="number" min="1" max="1440" value="${m?m.every:5}" style="width:70px!important"> min</label>
        <label class="small">expect <input id="mf_expect" value="${esc(m?m.expect:'2xx-3xx')}" style="width:100px!important" title="2xx-3xx, or codes like 200,204"></label>
        <label class="small">timeout <input id="mf_timeout" type="number" min="2" max="60" value="${m?m.timeout:10}" style="width:60px!important"> s</label>
        <input id="mf_keyword" placeholder="word that must be on the page (optional)" value="${esc(m?m.keyword:'')}" style="flex:1;min-width:200px">`
       :`<label class="small">warn when fewer than <input id="mf_warn" type="number" min="1" max="180" value="${m?m.warn:14}" style="width:64px!important"> days left</label>`}
      <label class="small">check from <select id="mf_via" style="width:auto"><option value="">this computer</option>${srv.map(s=>`<option ${m&&m.via===s?'selected':''}>${esc(s)}</option>`).join('')}</select></label></div>
    <div class="row end" style="gap:8px;margin-top:8px"><span id="mf_err" class="err grow small"></span><button class="btn sm ghost" id="mf_x">Cancel</button><button class="btn sm primary" id="mf_ok">${ic('check',12)} ${m?'Save':'Add and check'}</button></div></div>`;
    f.querySelectorAll('[data-mnt]').forEach(b=>b.onclick=()=>{t=b.dataset.mnt;draw()});$('#mf_x').onclick=()=>f.innerHTML='';
    $('#mf_ok').onclick=async()=>{const v=id=>{const x=$('#mf_'+id);return x?x.value.trim():undefined};$('#mf_ok').disabled=true;
      try{await api('/api/monitors',{op:'save',id:m?m.id:'',type:t,url:v('url'),host:v('host'),name:v('name'),every:+v('every')||(t==='ssl'?360:5),expect:v('expect'),timeout:+v('timeout')||10,keyword:v('keyword'),warn:+v('warn')||14,via:v('via'),on:m?m.on:true});
        f.innerHTML='';toast('Monitor saved','ok');mnLoad()}catch(e){$('#mf_err').textContent=e.message;$('#mf_ok').disabled=false}}};
  draw()}
