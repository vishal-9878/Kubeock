// ---------- security center: read-only checks of every server ----------
const SC={res:null,t:0,sel:null};
async function openSecurity(){
  modal(`<div class="form scm"><h3><span class="bigic" style="width:36px;height:36px;border-radius:11px">${ic('shield',18)}</span> Security <span class="dim small" style="font-weight:400">read-only check of every server — nothing is changed</span></h3>
    <div id="scb"></div>
    <div class="row" style="gap:8px;margin-top:12px;align-items:center"><span class="small dim grow" id="scsum"></span><button class="btn ghost" id="scre">${ic('restart',14)} Check again</button><button class="btn ghost" id="mno">Close</button></div></div>`,'xwide');
  $('#mno').onclick=closeModal;$('#scre').onclick=()=>scScan();
  if(SC.res&&Date.now()-SC.t<10*60e3)scList();else scScan()}
async function scScan(){const b=$('#scb');if(!b)return;b.innerHTML=`<div class="dim" style="padding:30px;text-align:center"><span class="spin"></span> Checking logins, ports, firewall, updates and SSH settings on every server…</div>`;
  try{const srv=((D.idx||{}).servers||[]).map(s=>s.name);SC.res=(await api('/api/security',srv.length?{servers:srv}:{})).results;SC.t=Date.now();SC.sel=null;scList()}catch(e){b.innerHTML=`<div class="err">${esc(e.message)}</div>`}}
const scCol=s=>s>=85?'ok':s>=60?'warn':'bad';
function scList(){const b=$('#scb');if(!b)return;const R=SC.res,ok=R.filter(r=>!r.error).sort((a,b)=>a.score-b.score),bad=R.filter(r=>r.error);
  const nb=ok.reduce((a,r)=>a+r.findings.filter(f=>f.sev==='bad').length,0);
  $('#scsum').innerHTML=`${ok.length} server${ok.length===1?'':'s'} checked ${ago(SC.t)}${nb?` · <b style="color:var(--bad)">${nb} serious finding${nb>1?'s':''}</b>`:''}`;
  b.innerHTML=`<div class="fcwrap" style="margin-top:0"><table class="fct sct"><thead><tr><th>Server</th><th>Score</th><th>Findings</th><th>Failed SSH (24h)</th><th>Public ports</th><th>Firewall</th><th>Updates</th><th>Reboot</th></tr></thead><tbody>
    ${ok.map(r=>{const fb=r.findings.filter(f=>f.sev==='bad').length,fw=r.findings.length-fb,pub=r.ports.filter(p=>p.public).length;
      return `<tr data-scs="${esc(r.server)}" class="click"><td><b>${esc(r.server)}</b><div class="dim small">${esc(r.os)}</div></td>
        <td><span class="scscore ${scCol(r.score)}">${r.score}</span></td>
        <td>${fb?`<span class="gst bad">${fb} serious</span> `:''}${fw?`<span class="gst warn">${fw} warning${fw>1?'s':''}</span>`:''}${!r.findings.length?'<span class="gst ok">none</span>':''}</td>
        <td class="mono ${r.failed_total>=500?'bad':r.failed_total>=20?'warn':''}">${r.failed_total}</td><td class="mono">${pub}</td>
        <td>${r.firewall.on?`<span class="gst ok">${esc(r.firewall.name||'on')}</span>`:'<span class="gst bad">off</span>'}</td>
        <td class="mono">${r.updates.tool?`${r.updates.security?`<b class="bad">${r.updates.security} security</b> / `:''}${r.updates.all}`:'—'}</td>
        <td>${r.reboot?'<span class="gst warn">needed</span>':'—'}</td></tr>`}).join('')}
    ${bad.map(r=>`<tr class="err"><td><b>${esc(r.server)}</b></td><td colspan="7" class="dim">${esc(r.error)}${r.need_sudo?` <button class="btn sm" data-scu="${esc(r.server)}">${ic('lock',12)} Unlock</button>`:''}</td></tr>`).join('')}
    </tbody></table></div><div class="dim small" style="margin-top:6px">Click a server for the details and how to fix each finding.</div>`;
  b.onclick=async e=>{const u=e.target.closest('[data-scu]');if(u){if(await askSudo(u.dataset.scu))scScan();return}const r=e.target.closest('[data-scs]');if(r)scOne(SC.res.find(x=>x.server===r.dataset.scs))}}
function scOne(r){const b=$('#scb');const pub=r.ports.filter(p=>p.public),loc=r.ports.filter(p=>!p.public);
  b.innerHTML=`<div class="row" style="gap:10px;align-items:center;margin-bottom:10px"><button class="btn sm ghost" id="scback">${ic('back',13)} All servers</button>
      <span class="scscore ${scCol(r.score)}">${r.score}</span><b>${esc(r.server)}</b><span class="dim small">${esc(r.os)} · kernel ${esc(r.kernel)} · ${esc(r.uptime)}</span></div>
    ${r.elevated?'':'<div class="note warn small" style="margin-bottom:8px">Checked without sudo — failed logins, process names and the firewall may be missing. Unlock sudo for this server and check again.</div>'}
    ${r.findings.length?r.findings.map(f=>`<div class="pdprob ${f.sev}"><div class="pdch"><span class="ddot ${f.sev}"></span><b>${esc(f.title)}</b></div><div>${esc(f.why)}</div><div class="pdfix small" style="margin-top:6px">${ic('info',12)} ${esc(f.fix)}</div></div>`).join('')
      :`<div class="note small" style="margin-bottom:10px">${ic('check',13)} Nothing found — SSH is locked down, a firewall is on, no pending security updates.</div>`}
    <div class="pdgrid"><section><h4>${ic('plug',13)} Listening ports <span class="dim small">${pub.length} public · ${loc.length} local only</span></h4>
        <div class="fcwrap" style="margin-top:0;max-height:260px"><table class="fct"><thead><tr><th>Port</th><th>Proto</th><th>Process</th><th>Address</th></tr></thead><tbody>
        ${r.ports.map(p=>`<tr><td class="mono"><b>${p.port}</b></td><td class="small">${esc(p.proto)}</td><td class="small">${esc(p.proc||'—')}</td><td class="small">${p.public?`<span class="gst warn">public</span> `:''}<span class="dim mono">${esc(p.addr)}</span></td></tr>`).join('')}</tbody></table></div></section>
      <section><h4>${ic('lock',13)} SSH</h4><div class="scgrid small">
          <span>Root login</span><b class="${r.sshd.permitrootlogin==='yes'?'bad':''}">${esc(r.sshd.permitrootlogin||'?')}</b>
          <span>Password login</span><b class="${r.sshd.passwordauthentication==='yes'?'warn':''}">${esc(r.sshd.passwordauthentication||'?')}</b>
          <span>Port</span><b>${esc(r.sshd.port||'22')}</b><span>Logins (24h)</span><b>${r.accepted} ok · ${r.failed_total} failed</b></div>
        ${r.failed.length?`<h4 style="margin-top:10px">${ic('alert',13)} Failed logins by address</h4><div class="scips">${r.failed.map(f=>`<span class="mono small">${esc(f.ip)} <b>${f.n}×</b></span>`).join('')}</div>`:''}
        ${r.docker.length?`<h4 style="margin-top:10px">${ic('box',13)} Risky containers</h4>${r.docker.map(x=>`<div class="small"><b>${esc(x.name)}</b> <span class="dim">${esc(x.why.join(', '))}</span></div>`).join('')}`:''}</section></div>`;
  $('#scback').onclick=scList}
