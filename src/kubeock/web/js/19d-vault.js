// ---------- secrets & SSH vault ----------
const VLT={tab:'secrets',q:'',items:[],shown:{}};
const VKIND={secret:['Secret','lock'],login:['Login','shield'],env:['.env / variables','code'],cert:['Certificate / key','file'],note:['Secure note','edit']};
async function openVault(tab){if(tab)VLT.tab=tab;
  modal(`<div class="form vlm"><h3><span class="bigic" style="width:36px;height:36px;border-radius:11px">${ic('lock',18)}</span> Vault</h3>
   <nav class="ksub dptabs" id="vltabs"><a data-vt="secrets">${ic('lock',13)} Secrets</a><a data-vt="keys">${ic('shield',13)} SSH keys</a></nav>
   <div id="vlb" class="vlb"><div class="dim" style="padding:20px"><span class="spin"></span></div></div>
   <div class="row end" style="gap:8px;margin-top:10px"><span class="dim small grow" id="vlnote"></span><button class="btn ghost" id="mno">Close</button></div></div>`,'xwide');
  $('#mno').onclick=closeModal;$('#vltabs').onclick=e=>{const a=e.target.closest('[data-vt]');if(a){VLT.tab=a.dataset.vt;vlDraw()}};vlDraw()}
async function vlDraw(){const el=$('#vlb');if(!el)return;$$('#vltabs [data-vt]').forEach(a=>a.classList.toggle('on',a.dataset.vt===VLT.tab));
  if(VLT.tab==='keys')return vlKeys();
  let st;try{st=await api('/api/vault',{op:'status'})}catch(e){el.innerHTML=`<div class="err">${esc(e.message)}</div>`;return}
  $('#vlnote').textContent=st.unlocked?`Locks itself after ${Math.round(st.idle/60)} minutes without use, and when Kubeock quits.`:'Encrypted on this computer with your master password (scrypt + ChaCha20 + HMAC). It cannot be recovered if you forget it.';
  if(!st.exists||!st.unlocked){const mk=!st.exists;
    el.innerHTML=`<div class="vlgate"><div class="bigic">${ic('lock',24)}</div><b>${mk?'Create your vault':'The vault is locked'}</b>
      <div class="dim small">${mk?'Pick a master password (8+ characters). Kubeock never stores it — write it down somewhere safe.':'Enter your master password.'}</div>
      <input type="password" id="vlpw" placeholder="Master password" autocomplete="new-password">${mk?'<input type="password" id="vlpw2" placeholder="Repeat it" autocomplete="new-password">':''}
      <div id="vlerr" class="err"></div><button class="btn primary" id="vlgo">${ic(mk?'plus':'lock',14)} ${mk?'Create vault':'Unlock'}</button></div>`;
    const go=async()=>{const pw=$('#vlpw').value;if(mk&&pw!==$('#vlpw2').value){$('#vlerr').textContent='The two passwords are not the same';return}
      $('#vlgo').disabled=true;try{await api('/api/vault',{op:mk?'create':'unlock',password:pw});vlDraw()}catch(e){$('#vlerr').textContent=e.message;$('#vlgo').disabled=false}};
    $('#vlgo').onclick=go;el.querySelectorAll('input').forEach(i=>i.onkeydown=e=>{if(e.key==='Enter')go()});setTimeout(()=>$('#vlpw')&&$('#vlpw').focus(),30);return}
  try{VLT.items=(await api('/api/vault',{op:'list'})).items}catch(e){el.innerHTML=`<div class="err">${esc(e.message)}</div>`;return}
  const L=VLT.items.filter(i=>!VLT.q||(i.name+' '+i.kind+' '+(i.user||'')+' '+(i.url||'')+' '+(i.tags||[]).join(' ')).toLowerCase().includes(VLT.q.toLowerCase()));
  el.innerHTML=`<div class="row" style="gap:8px;align-items:center;margin-bottom:10px"><div class="search grow"><span>${ic('search',14)}</span><input id="vlq" placeholder="Search secrets…" value="${esc(VLT.q)}" autocomplete="off"></div>
     <button class="btn primary sm" id="vlnew">${ic('plus',13)} New secret</button><button class="btn ghost sm" id="vlpass" title="Change the master password">${ic('edit',13)}</button><button class="btn ghost sm" id="vllock">${ic('lock',13)} Lock</button></div>
   <div class="vllist">${L.map(i=>`<div class="vlr"><span class="acti">${ic(VKIND[i.kind][1],14)}</span><div class="actb"><div><b>${esc(i.name)}</b> <span class="actsrv">${VKIND[i.kind][0]}</span>${(i.tags||[]).map(t=>` <span class="kc-tag">${esc(t)}</span>`).join('')}</div>
       ${i.user||i.url?`<div class="dim small">${esc([i.user,i.url].filter(Boolean).join(' · '))}</div>`:''}
       ${VLT.shown[i.id]!=null?`<pre class="vlval">${esc(VLT.shown[i.id])}</pre>`:`<div class="dim small mono">${'•'.repeat(Math.min(16,Math.max(6,i.size)))}</div>`}</div>
       <div class="row" style="gap:4px"><button class="icon-btn sm" data-vc="${esc(i.id)}" title="Copy the value">${ic('copy',14)}</button><button class="icon-btn sm" data-vr="${esc(i.id)}" title="${VLT.shown[i.id]!=null?'Hide':'Show'}">${ic('search',14)}</button>
         <button class="icon-btn sm" data-ve="${esc(i.id)}" title="Edit">${ic('edit',14)}</button><button class="icon-btn sm" data-vd="${esc(i.id)}" title="Delete">${ic('trash',14)}</button></div></div>`).join('')
     ||`<div class="empty" style="padding:30px">${VLT.q?'Nothing matches':'No secrets yet — keep passwords, API tokens, .env files and certificates here instead of in notes.'}</div>`}</div>`;
  $('#vlq').oninput=e=>{VLT.q=e.target.value;const p=e.target.selectionStart;vlDraw().then(()=>{const i=$('#vlq');if(i){i.focus();i.setSelectionRange(p,p)}})};
  $('#vlnew').onclick=()=>vlEdit(null);$('#vllock').onclick=async()=>{await api('/api/vault',{op:'lock'}).catch(()=>{});VLT.shown={};vlDraw()};
  $('#vlpass').onclick=vlPasswd;
  $('#vlb .vllist').onclick=async e=>{const b=e.target.closest('button');if(!b)return;const id=b.dataset.vc||b.dataset.vr||b.dataset.ve||b.dataset.vd,it=VLT.items.find(x=>x.id===id);
    const val=async()=>(await api('/api/vault',{op:'get',id})).item.value;
    try{if(b.dataset.vc){await navigator.clipboard.writeText(await val());toast(`Copied <b>${esc(it.name)}</b>`,'ok',1800)}
      else if(b.dataset.vr){if(VLT.shown[id]!=null)delete VLT.shown[id];else VLT.shown[id]=await val();vlDraw()}
      else if(b.dataset.ve)vlEdit({...it,value:await val()});
      else if(b.dataset.vd){closeModal();if(await confirmBox(`Delete the secret <b>${esc(it.name)}</b> from the vault? This cannot be undone.`,'Delete',true)){await api('/api/vault',{op:'delete',id});delete VLT.shown[id];toast('Deleted','ok')}openVault('secrets')}}
    catch(er){toast(esc(er.message),'bad');if(/locked/.test(er.message))vlDraw()}}}
function vlEdit(it){const n=!it;it=it||{name:'',kind:'secret',user:'',url:'',tags:[],value:''};
  $('#vlb').innerHTML=`<div class="form" style="padding:0"><div class="row" style="gap:8px"><input id="ven" placeholder="Name, e.g. prod DB password" value="${esc(it.name)}" style="flex:2">
      <select id="vek" style="width:auto">${Object.entries(VKIND).map(([k,[l]])=>`<option value="${k}" ${k===it.kind?'selected':''}>${l}</option>`).join('')}</select></div>
    <div class="row" style="gap:8px;margin-top:8px"><input id="veu" placeholder="User (optional)" value="${esc(it.user||'')}"><input id="veurl" placeholder="Server / URL (optional)" value="${esc(it.url||'')}"><input id="vet" placeholder="tags, comma separated" value="${esc((it.tags||[]).join(', '))}"></div>
    <textarea id="vev" class="mono" rows="7" spellcheck="false" placeholder="The secret value — a password, a token, a whole .env file, a certificate…" style="margin-top:8px">${esc(it.value||'')}</textarea>
    <div id="veerr" class="err"></div><div class="row end" style="gap:8px;margin-top:8px"><button class="btn ghost" id="veback">Back</button><button class="btn primary" id="vesave">${ic('check',14)} ${n?'Add to vault':'Save'}</button></div></div>`;
  $('#veback').onclick=vlDraw;$('#ven').focus();
  $('#vesave').onclick=async()=>{try{await api('/api/vault',{op:'save',id:it.id,name:$('#ven').value,kind:$('#vek').value,user:$('#veu').value,url:$('#veurl').value,
      tags:$('#vet').value.split(',').map(x=>x.trim()).filter(Boolean),value:$('#vev').value});delete VLT.shown[it.id];toast('Saved in the vault','ok');vlDraw()}catch(e){$('#veerr').textContent=e.message}}}
function vlPasswd(){$('#vlb').innerHTML=`<div class="vlgate"><b>Change the master password</b><input type="password" id="vp0" placeholder="Current master password"><input type="password" id="vp1" placeholder="New master password (8+)"><input type="password" id="vp2" placeholder="Repeat the new one">
    <div id="vperr" class="err"></div><div class="row" style="gap:8px"><button class="btn ghost" id="vpb">Back</button><button class="btn primary" id="vpgo">Change</button></div></div>`;
  $('#vpb').onclick=vlDraw;$('#vp0').focus();
  $('#vpgo').onclick=async()=>{if($('#vp1').value!==$('#vp2').value){$('#vperr').textContent='The new passwords are not the same';return}
    try{await api('/api/vault',{op:'passwd',password:$('#vp0').value,new:$('#vp1').value});toast('Master password changed','ok');vlDraw()}catch(e){$('#vperr').textContent=e.message}}}
// ---- SSH keys ----
async function vlKeys(){const el=$('#vlb');let j;try{j=await api('/api/sshkeys',{op:'list'})}catch(e){el.innerHTML=`<div class="err">${esc(e.message)}</div>`;return}
  $('#vlnote').textContent=`Public keys in ${j.dir}. Private keys never leave this computer.`;
  let srv=[];try{srv=(await api('/api/index',{})).servers.map(s=>s.name)}catch(_){}
  el.innerHTML=`<div class="row end" style="margin-bottom:10px"><button class="btn primary sm" id="vkgen">${ic('plus',13)} New SSH key</button></div>
   <div class="vllist">${j.keys.map(k=>`<div class="vlr"><span class="acti">${ic('shield',14)}</span><div class="actb"><div><b>${esc(k.name)}</b> <span class="actsrv">${esc(k.type.replace('ssh-',''))} ${esc(k.bits)}</span>${k.private?'':' <span class="kc-tag" title="Only the .pub file is here">public only</span>'}</div>
       <div class="dim small mono">${esc(k.fingerprint)}${k.comment?' · '+esc(k.comment):''}</div></div>
       <div class="row" style="gap:4px"><button class="btn sm" data-kc="${esc(k.name)}">${ic('copy',12)} Copy public key</button>
       <select data-ks="${esc(k.name)}" style="width:auto;max-width:150px"><option value="">Add to server…</option>${srv.map(s=>`<option>${esc(s)}</option>`).join('')}</select></div></div>`).join('')
     ||'<div class="empty" style="padding:30px">No SSH keys in ~/.ssh yet.</div>'}</div>`;
  $('#vkgen').onclick=vlGen;
  el.querySelector('.vllist').onclick=async e=>{const b=e.target.closest('[data-kc]');if(!b)return;const k=j.keys.find(x=>x.name===b.dataset.kc);await navigator.clipboard.writeText(k.public);toast('Public key copied','ok',1800)};
  el.querySelector('.vllist').onchange=async e=>{const s=e.target.closest('[data-ks]');if(!s||!s.value)return;const srvn=s.value,kn=s.dataset.ks;s.value='';closeModal();
    const ok=await confirmBox(`Add the public key <b>${esc(kn)}</b> to <code>~/.ssh/authorized_keys</code> on <b>${esc(srvn)}</b>? Anyone with the matching private key can then log in there.`,'Add key');
    if(ok){try{const r=await api('/api/sshkeys',{op:'install',server:srvn,name:kn});toast(`${esc(srvn)}: ${esc(r.output)}`,'ok')}catch(er){toast(esc(er.message),'bad')}}openVault('keys')}}
function vlGen(){$('#vlb').innerHTML=`<div class="vlgate"><b>New SSH key (ed25519)</b><input id="vgn" placeholder="File name, e.g. id_ed25519_work" value="id_ed25519_kubeock"><input id="vgc" placeholder="Comment, e.g. you@laptop" value="kubeock">
   <input type="password" id="vgp" placeholder="Passphrase (optional)" autocomplete="new-password"><div class="dim small">Saved in ~/.ssh on this computer. An existing file is never overwritten.</div>
   <div id="vgerr" class="err"></div><div class="row" style="gap:8px"><button class="btn ghost" id="vgb">Back</button><button class="btn primary" id="vggo">Create key</button></div></div>`;
  $('#vgb').onclick=vlDraw;
  $('#vggo').onclick=async()=>{$('#vggo').disabled=true;try{const r=await api('/api/sshkeys',{op:'generate',name:$('#vgn').value.trim(),comment:$('#vgc').value,passphrase:$('#vgp').value});toast(`Key <b>${esc(r.name)}</b> created`,'ok');vlDraw()}
    catch(e){$('#vgerr').textContent=e.message;$('#vggo').disabled=false}}}
