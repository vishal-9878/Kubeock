// ---------- MySQL / MariaDB: export, import ----------
const DB={};
function openDb(server){Object.assign(DB,{server,data:null,files:null,sys:false,busy:false});
  modal(`<h3><span class="bigic" style="width:36px;height:36px;border-radius:11px">${ic('disk',18)}</span> Databases · ${esc(server)}</h3>
   <p class="small mut" style="margin:2px 0 0">MySQL / MariaDB in Docker containers or installed on the server. Export makes a <code>.sql.gz</code> backup on the server that you can download; import loads a <code>.sql</code> or <code>.sql.gz</code> file.</p>
   <div id="dbbody" style="margin-top:10px"><div class="uisk"><i></i><i></i><i></i><i></i><span class="dim small"><span class="spin"></span> looking for databases…</span></div></div>
   <div id="dbpane"></div>
   <div class="dbsec"><div class="row" style="gap:8px"><b>${ic('folder',14)} Backup files on the server</b><span class="dim small mono" id="dbdir" style="min-width:0;overflow:hidden;text-overflow:ellipsis;white-space:nowrap;direction:rtl;text-align:left"></span><span class="grow"></span>
     <button class="btn sm" id="dbup" title="Upload a .sql or .sql.gz file from this computer, then import it">${ic('upload',13)} Upload .sql…</button><input type="file" id="dbfile" accept=".sql,.gz" class="hidden">
     <button class="btn sm" id="dbref" title="Refresh">${ic('restart',13)}</button></div><div id="dbfiles" class="fblist" style="max-height:30vh"></div></div>
   <div class="row end" style="margin-top:10px"><button class="btn ghost" id="mno">Close</button></div>`,'xl');
  $('#mno').onclick=async()=>{if(DB.busy&&!await confirm2('An export or import is still running. Close this window anyway? It keeps running on the server.','Close'))return;closeModal()};
  $('#dbref').onclick=()=>{dbLoad();dbFiles()};
  $('#dbup').onclick=()=>$('#dbfile').click();
  $('#dbfile').onchange=e=>{const f=e.target.files[0];e.target.value='';if(f)dbImportForm(null,null,{local:f})};
  $('#dbbody').onclick=dbClick;$('#dbfiles').onclick=dbClick;
  dbLoad();dbFiles()}
async function dbLoad(){try{DB.data=await api('/api/db_list',{server:DB.server})}
  catch(e){if($('#dbbody'))$('#dbbody').innerHTML=`<div class="note bad">${esc(e.message)}</div>`;return}
  dbRender()}
async function dbFiles(){try{const j=await api('/api/db_files',{server:DB.server});DB.files=j.files;if($('#dbdir'))$('#dbdir').textContent=j.dir}
  catch(e){if($('#dbfiles'))$('#dbfiles').innerHTML=`<div class="note bad" style="margin:10px">${esc(e.message)}</div>`;return}
  const el=$('#dbfiles');if(!el)return;
  el.innerHTML=DB.files.length?DB.files.map(f=>`<div class="dbrow" data-file="${esc(f.name)}"><span class="mono" title="${esc(f.name)}">${esc(f.name)}</span>
     <span class="dim small">${fmtB(f.size)}</span><span class="dim small">${new Date(f.mtime*1000).toLocaleString()}</span>
     <span class="dbacts"><button class="btn sm primary" data-da="dl">${ic('download',13)} Download</button><button class="btn sm" data-da="rest" title="Put this backup back into its database">${ic('restart',13)} Restore…</button><button class="btn sm ghost" data-da="imp" title="Import into any database">${ic('upload',13)} Import…</button><button class="btn sm" data-da="rm" title="Delete this file from the server">${ic('x',13)}</button></span></div>`).join('')
   :'<div class="mut small" style="padding:14px">No backups yet. Exports are saved here.</div>'}
const dbInst=id=>(DB.data&&DB.data.instances.find(i=>i.inst===id));
function dbRender(){const el=$('#dbbody');if(!el||!DB.data)return;const d=DB.data;
  if(!d.instances.length){el.innerHTML=`<div class="note warn">No MySQL or MariaDB found on ${esc(DB.server)}: no running container from a mysql / mariadb / percona image, and no MySQL server installed on the host.
     ${d.hostcli?`<div class="row" style="margin-top:8px"><button class="btn sm" data-da="login" data-inst="host">${ic('lock',13)} Connect to a MySQL server…</button><span class="dim small">e.g. a managed database (RDS) reachable from this server</span></div>`:''}</div>`;return}
  el.innerHTML=d.instances.map(i=>{const dbs=i.dbs.filter(x=>DB.sys||!x.system),hid=i.dbs.length-dbs.length;
    return `<div class="dbinst" data-inst="${esc(i.inst)}"><div class="row" style="gap:8px;flex-wrap:wrap">
      <b>${esc(i.label)}</b><span class="tag mut">${i.kind==='host'?'on the server':'container'}</span>
      <span class="dim small mono" title="${esc(i.image)}">${esc(i.version?(/mariadb/i.test(i.version)?'MariaDB ':'MySQL ')+i.version.replace(/-.*$/,''):i.image)}${i.user?' · '+esc(i.user):''}</span>
      <span class="grow"></span>
      ${i.ok?`<button class="btn sm" data-da="query" title="Run SQL here and see the results as a table (read-only unless you allow changes)">${ic('code',13)} Query</button><button class="btn sm" data-da="shell" title="Open the mysql command line in the terminal">${ic('term',13)} SQL shell</button><button class="btn sm" data-da="expall" title="All databases in one file">${ic('download',13)} Export all</button><button class="btn sm" data-da="imp">${ic('upload',13)} Import…</button>`:''}
      <button class="btn sm ghost" data-da="login" title="Use a different MySQL user">${ic('lock',13)} ${i.login?'Login: '+esc(i.login.sudo&&!i.login.user?'sudo':i.login.user||'default'):'Log in…'}</button></div>
     ${i.ok?`<div class="fblist" style="margin-top:8px;max-height:34vh">${dbs.map(x=>`<div class="dbrow" data-db="${esc(x.name)}"><span class="mono" title="${esc(x.name)}">${ic('disk',13)} ${esc(x.name)}${x.system?' <span class="tag mut">system</span>':''}</span>
        <span class="dim small">${fmtB(x.size)}</span><span class="dim small">${x.tables} table${x.tables===1?'':'s'}</span>
        <span class="dbacts"><button class="btn sm ghost" data-da="query" title="Run SQL on this database">${ic('code',13)} Query</button><button class="btn sm ghost" data-da="shell" title="mysql command line with this database selected">${ic('term',13)}</button><button class="btn sm primary" data-da="exp">${ic('download',13)} Export</button><button class="btn sm" data-da="imp">${ic('upload',13)} Import…</button></span></div>`).join('')
        ||'<div class="mut small" style="padding:12px">No databases yet. Use Import… to create one from a file.</div>'}</div>
        ${hid||DB.sys?`<label class="small dim" style="display:flex;gap:6px;align-items:center;margin-top:6px;cursor:pointer"><input type="checkbox" data-da="sys" ${DB.sys?'checked':''}> show system databases (${i.dbs.filter(x=>x.system).length})</label>`:''}`
      :`<div class="note ${i.need_login?'warn':'bad'}" style="margin-top:8px">${i.need_login?'Could not log in automatically. ':''}<span class="mono small" style="white-space:pre-wrap">${esc(i.error)}</span>
        ${i.need_login?`<div style="margin-top:8px"><button class="btn sm primary" data-da="login">${ic('lock',13)} Log in…</button></div>`:''}</div>`}</div>`}).join('')
   +(d.hostcli&&!d.instances.some(i=>i.inst==='host')?`<div class="row" style="margin-top:8px"><button class="btn sm ghost" data-da="login" data-inst="host">${ic('lock',13)} Connect to another MySQL server…</button></div>`:'')}
function dbClick(e){const b=e.target.closest('[data-da]');if(!b)return;const a=b.dataset.da;
  if(a==='sys'){DB.sys=b.checked;dbRender();return}
  const box=b.closest('[data-inst]'),inst=b.dataset.inst||(box&&box.dataset.inst),row=b.closest('[data-db]'),fr=b.closest('[data-file]');
  if(a==='login')return dbLoginForm(inst);
  if(a==='query')return dbQuery(inst,row?row.dataset.db:'');
  if(a==='rest')return dbRestoreFile(fr.dataset.file);
  if(a==='shell'){const i=dbInst(inst);closeModal();openTerm(DB.server,{db:inst,dbn:row?row.dataset.db:'',dbl:i?i.label:'mysql'});return}
  if(a==='exp'||a==='expall')return dbExport(inst,a==='exp'?row.dataset.db:'');
  if(a==='imp')return dbImportForm(fr?null:inst,row?row.dataset.db:null,fr?{file:fr.dataset.file}:{});
  if(a==='dl'){const x=document.createElement('a');x.href=dlUrl(DB.server,$('#dbdir').textContent+'/'+fr.dataset.file);x.download=fr.dataset.file;document.body.appendChild(x);x.click();x.remove();return}
  if(a==='rm')return dbRm(fr.dataset.file)}
function dbPane(h){const p=$('#dbpane');if(!p)return null;p.innerHTML=h?`<div class="dbsec note">${h}</div>`:'';if(h)p.scrollIntoView({block:'nearest',behavior:'smooth'});return p}
function dbLoginForm(inst){const i=dbInst(inst)||{inst:'host',label:'MySQL server',kind:'host'},l=i.login||{},host=inst==='host';
  dbPane(`<b>${ic('lock',14)} Log in to ${esc(i.label)}</b>
   <div class="form"><div class="two" style="grid-template-columns:1fr 1fr"><div><label>MySQL user</label><input id="dbu" value="${esc(l.user||(host?'':'root'))}" placeholder="${host?'empty = your ~/.my.cnf':'root'}" autocomplete="off" spellcheck="false"></div>
     <div><label>Password</label><input id="dbp" type="password" autocomplete="off"></div></div>
     ${host?`<div class="two"><div><label>Database host <span class="dim">(empty = this server)</span></label><input id="dbh" value="${esc(l.host||'')}" placeholder="e.g. mydb.xxxx.rds.amazonaws.com" spellcheck="false"></div><div><label>Port</label><input id="dbpt" value="${esc(l.port||'')}" placeholder="3306"></div></div>
     <label style="display:flex;gap:8px;align-items:center;cursor:pointer"><input type="checkbox" id="dbsu" ${l.sudo?'checked':''}> Run mysql with sudo <span class="dim">(Ubuntu/Debian: root logs in through the socket, no password)</span></label>`:''}</div>
   <p class="small dim" style="margin:8px 0 0">${ic('lock',11)} The password stays in Kubeock's memory only (forgotten when Kubeock closes) and is passed to mysql without appearing in any command line.</p>
   <div class="row end" style="gap:8px;margin-top:8px">${i.login?'<button class="btn ghost" id="dbfg">Forget login</button>':''}<button class="btn ghost" id="dbcx">Cancel</button><button class="btn primary" id="dbgo">${ic('check',14)} Log in</button></div>`);
  $('#dbcx').onclick=()=>dbPane('');
  if($('#dbfg'))$('#dbfg').onclick=async()=>{await api('/api/db_login',{server:DB.server,inst,forget:true}).catch(()=>{});dbPane('');dbLoad()};
  $('#dbp').onkeydown=e=>{if(e.key==='Enter')$('#dbgo').click()};setTimeout(()=>($('#dbu').value?$('#dbp'):$('#dbu')).focus(),30);
  $('#dbgo').onclick=async()=>{const b=$('#dbgo');b.disabled=true;b.innerHTML='<span class="spin"></span> Checking…';
    try{await api('/api/db_login',{server:DB.server,inst,user:$('#dbu').value,pw:$('#dbp').value,host:host?$('#dbh').value:'',port:host?$('#dbpt').value:'',sudo:host&&$('#dbsu').checked});
      dbPane('');toast('Logged in','ok');dbLoad()}
    catch(e){b.disabled=false;b.innerHTML=ic('check',14)+' Log in';toast(esc(e.message).replace(/\n/g,'<br>'),'bad',8000)}}}
async function dbExport(inst,db){if(DB.busy){toast('Wait for the running export or import to finish','info');return}
  const i=dbInst(inst),job=Math.random().toString(36).slice(2),what=db?`<code>${esc(db)}</code>`:'all databases';
  DB.busy=true;dbPane(`<b><span class="spin"></span> Exporting ${what} from ${esc(i.label)}…</b><div class="small dim" id="dbprog" style="margin-top:6px">starting mysqldump</div>`);
  const t0=Date.now(),tm=setInterval(async()=>{try{const j=await api('/api/db_progress',{job});if(j.size!=null&&$('#dbprog'))$('#dbprog').textContent=`${fmtB(j.size)} written (compressed) · ${Math.round((Date.now()-t0)/1000)}s`}catch(_){}},1500);
  try{const r=await api('/api/db_export',{server:DB.server,inst,db,job});clearInterval(tm);DB.busy=false;
    dbPane(`<div class="row" style="gap:8px;flex-wrap:wrap"><b style="color:var(--ok)">${ic('check',14)} Exported ${what}</b><span class="dim small">${fmtB(r.size)} in ${Math.round((Date.now()-t0)/1000)}s</span><span class="grow"></span>
      <button class="btn sm primary" id="dbdl">${ic('download',13)} Download to this computer</button><button class="btn sm ghost" id="dbok">OK</button></div>
      <div class="small dim mono" style="margin-top:6px">Saved on the server: ${esc(r.path)}</div>${r.warn?`<pre class="term" style="max-height:20vh;overflow:auto;margin-top:8px">${esc(r.warn)}</pre>`:''}`);
    $('#dbdl').onclick=()=>{const x=document.createElement('a');x.href=dlUrl(DB.server,r.path);x.download=r.name;document.body.appendChild(x);x.click();x.remove()};
    $('#dbok').onclick=()=>dbPane('');dbFiles()}
  catch(e){clearInterval(tm);DB.busy=false;dbPane(`<b style="color:var(--bad)">${ic('alert',14)} Export failed</b><pre class="term" style="max-height:30vh;overflow:auto;margin-top:8px">${esc(e.message)}</pre><div class="row end"><button class="btn sm ghost" id="dbok">OK</button></div>`);$('#dbok').onclick=()=>dbPane('')}}
function dbImportForm(inst,db,src){const ins=(DB.data?DB.data.instances:[]).filter(i=>i.ok);
  if(!ins.length){toast('No database you are logged in to on this server','info');return}
  inst=inst&&dbInst(inst)&&dbInst(inst).ok?inst:ins[0].inst;
  const files=DB.files||[];
  dbPane(`<b>${ic('upload',14)} Import a .sql file</b>
   <div class="form"><div class="two" style="grid-template-columns:1fr 1fr">
    <div><label>File</label><select id="disrc" style="width:100%">${src.local?`<option value="@local" selected>From this computer: ${esc(src.local.name)} (${fmtB(src.local.size)})</option>`:''}
      ${files.map(f=>`<option value="${esc(f.name)}" ${src.file===f.name?'selected':''}>${esc(f.name)} · ${fmtB(f.size)}</option>`).join('')}<option value="@pick">Choose a file on this computer…</option></select></div>
    <div><label>Into</label><select id="diinst" style="width:100%">${ins.map(i=>`<option value="${esc(i.inst)}" ${i.inst===inst?'selected':''}>${esc(i.label)}</option>`).join('')}</select></div></div>
    <div class="two" style="grid-template-columns:1fr 1fr"><div><label>Database</label><select id="didb" style="width:100%"></select></div>
     <div id="dinewbox" class="hidden"><label>New database name</label><input id="dinew" placeholder="e.g. shop_staging" spellcheck="false" autocomplete="off"></div></div>
    <label style="display:flex;gap:8px;align-items:center;cursor:pointer" id="dibkl"><input type="checkbox" id="dibk" checked> Back up this database first <span class="dim">(saved with the other backups, so you can go back)</span></label></div>
   <div id="dichk" class="small" style="margin-top:8px"></div>
   <div class="row end" style="gap:8px;margin-top:8px"><button class="btn ghost" id="dicx">Cancel</button><button class="btn primary" id="digo">${ic('upload',14)} Import</button></div>`);
  let local=src.local||null;
  const fill=()=>{const i=dbInst($('#diinst').value),cur=$('#didb').value||db;
    $('#didb').innerHTML=i.dbs.filter(x=>!x.system).map(x=>`<option value="${esc(x.name)}" ${x.name===cur?'selected':''}>${esc(x.name)}</option>`).join('')+'<option value="@new">+ New database…</option><option value="@whole">Every database in the file (as the file says)</option>';
    if(!i.dbs.some(x=>!x.system&&x.name===cur))$('#didb').value=i.dbs.some(x=>!x.system)?$('#didb').options[0].value:'@new';side()};
  const side=()=>{const nw=$('#didb').value==='@new',wh=$('#didb').value==='@whole';$('#dinewbox').classList.toggle('hidden',!nw);$('#dibk').disabled=nw;$('#dibkl').style.opacity=nw?.5:1;if(nw)setTimeout(()=>$('#dinew').focus(),20);
    $('#dibkl').lastChild.textContent=wh?' (all databases are backed up into one file first)':' (saved with the other backups, so you can go back)';
    $('#dibkl').childNodes[1].textContent=wh?' Back up all databases first ':' Back up this database first '};
  $('#diinst').onchange=fill;$('#didb').onchange=side;fill();
  $('#disrc').onchange=()=>{if($('#disrc').value!=='@pick')return;const inp=document.createElement('input');inp.type='file';inp.accept='.sql,.gz';
    inp.onchange=()=>{const f=inp.files[0];if(!f){$('#disrc').selectedIndex=0;return}local=f;const o=$('#disrc').querySelector('option[value="@local"]')||document.createElement('option');
      o.value='@local';o.textContent=`From this computer: ${f.name} (${fmtB(f.size)})`;$('#disrc').prepend(o);$('#disrc').value='@local'};inp.click()};
  $('#dicx').onclick=()=>dbPane('');
  $('#digo').onclick=()=>dbImport(local)}
async function dbImport(local){if(DB.busy){toast('Wait for the running export or import to finish','info');return}
  const srcv=$('#disrc').value,inst=$('#diinst').value,i=dbInst(inst),nw=$('#didb').value==='@new',db=nw?$('#dinew').value.trim():$('#didb').value,backup=!nw&&$('#dibk').checked;
  if(srcv==='@pick'||(srcv==='@local'&&!local)){toast('Choose a file first','info');return}
  if(!db){toast('Type a name for the new database','info');$('#dinew').focus();return}
  const fname=srcv==='@local'?local.name:srcv;
  if(!/\.sql(\.gz)?$/i.test(fname)){toast('Only .sql or .sql.gz files can be imported','bad');return}
  if(db==='@whole')return dbWhole(local,srcv,inst,$('#dibk').checked);
  if(nw&&i.dbs.some(x=>x.name===db)){toast(`A database named ${esc(db)} already exists — pick it from the list instead`,'bad');return}
  const st=h=>{if($('#dichk'))$('#dichk').innerHTML=h},btn=$('#digo');DB.busy=true;btn.disabled=true;
  try{let name=fname;
    if(srcv==='@local'){const dir=(await api('/api/db_files',{server:DB.server,mk:1})).dir;
      let chk=await api('/api/upcheck',{server:DB.server,dir,names:[name]}),over=false;
      if(chk.exists.length){DB.busy=false;if(!await confirm2(`<code>${esc(name)}</code> is already in <code>${esc(chk.path)}</code>. Replace it with the file from this computer?`,'Replace'))throw new Error('');DB.busy=true;over=true}
      st(`<div class="upl"><b>${esc(name)}</b><div class="mbar"><i id="dibar" style="width:0%;background:var(--a1)"></i></div><span class="dim mono" id="dipct">uploading</span></div>`);
      await upOne(chk.ticket,local,over,p=>{if($('#dibar'))$('#dibar').style.width=(p*100).toFixed(1)+'%';if($('#dipct'))$('#dipct').textContent=p>=1?'checking…':Math.round(p*100)+'%'});dbFiles()}
    st('<span class="spin"></span> checking the file…');
    const c=await api('/api/db_import',{server:DB.server,inst,db,file:name,check:true});
    const sw=c.switches.length?`<div class="note warn" style="margin-top:8px"><b>This file picks its own database</b>, so its data may go there instead of <code>${esc(db)}</code>:<pre class="term" style="margin:6px 0 0">${c.switches.map(esc).join('\n')}</pre></div>`:'';
    st('');DB.busy=false;
    if(!await confirm2(`Import <code>${esc(name)}</code> (${fmtB(c.size)}) into ${nw?'the new database':'the database'} <b>${esc(db)}</b> on <b>${esc(i.label)}</b>?
       ${nw?'':`<br><br>Tables in the file <b>replace</b> the tables with the same name in <b>${esc(db)}</b>. ${backup?'A backup is made first.':'<b style="color:var(--warn)">No backup will be made.</b>'}`}${sw}`,'Import'))throw new Error('');
    DB.busy=true;const t0=Date.now();st(`<span class="spin"></span> ${backup?'backing up '+esc(db)+', then ':''}importing… <span id="ditm"></span>`);
    const tm=setInterval(()=>{if($('#ditm'))$('#ditm').textContent=Math.round((Date.now()-t0)/1000)+'s'},1000);
    let r;try{r=await api('/api/db_import',{server:DB.server,inst,db,file:name,create:nw,backup})}finally{clearInterval(tm)}
    DB.busy=false;dbPane(`<div class="row" style="gap:8px;flex-wrap:wrap"><b style="color:var(--ok)">${ic('check',14)} Imported ${esc(name)} into ${esc(db)}</b><span class="dim small">${r.secs}s</span><span class="grow"></span><button class="btn sm ghost" id="dbok">OK</button></div>
      ${r.backup?`<div class="small dim mono" style="margin-top:6px">Backup from before: ${esc(r.backup.path)} (${fmtB(r.backup.size)})</div>`:''}${r.warn?`<pre class="term" style="max-height:20vh;overflow:auto;margin-top:8px">${esc(r.warn)}</pre>`:''}`);
    $('#dbok').onclick=()=>dbPane('');toast(`Imported into <b>${esc(db)}</b>`,'ok');dbLoad();dbFiles()}
  catch(e){DB.busy=false;if(btn)btn.disabled=false;if(!e.message){st('');return}
    st(`<div class="note bad"><b>Import failed</b><pre class="term" style="max-height:30vh;overflow:auto;margin:6px 0 0;white-space:pre-wrap">${esc(e.message)}</pre></div>`);dbLoad()}}

// ---------- restore an Kubeock backup / a whole dump ----------
function dbRestoreFile(file){const ins=(DB.data?DB.data.instances:[]).filter(i=>i.ok);
  if(!ins.length){toast('No database you are logged in to on this server','info');return}
  const safe=x=>x.replace(/[^A-Za-z0-9_.-]+/g,'_').replace(/^[._]+|[._]+$/g,'')||'db';
  const pre=file.replace(/-\d{8}-\d{6}\.sql(\.gz)?$/i,'');let inst=ins[0].inst,db=null;
  for(const i of ins){const L=safe(i.kind==='host'?DB.server:i.label);
    for(const suf of [L,L+'-before-import',L+'-before-restore'])if(pre.endsWith('-'+suf)){inst=i.inst;db=pre.slice(0,-suf.length-1);break}if(db)break}
  if(db==='all-databases'){dbImportForm(inst,null,{file});$('#didb').value='@whole';$('#didb').onchange();return}
  const i=dbInst(inst),hit=db&&i.dbs.find(x=>!x.system&&safe(x.name)===db);
  dbImportForm(inst,hit?hit.name:null,{file});
  if(db&&!hit){$('#didb').value='@new';$('#didb').onchange();$('#dinew').value=db}}
async function dbWhole(local,srcv,inst,backup){const i=dbInst(inst),st=h=>{if($('#dichk'))$('#dichk').innerHTML=h},btn=$('#digo');
  let name=srcv==='@local'?local.name:srcv;DB.busy=true;btn.disabled=true;
  try{if(srcv==='@local'){const dir=(await api('/api/db_files',{server:DB.server,mk:1})).dir;
      let chk=await api('/api/upcheck',{server:DB.server,dir,names:[name]}),over=false;
      if(chk.exists.length){DB.busy=false;if(!await confirm2(`<code>${esc(name)}</code> is already in <code>${esc(chk.path)}</code>. Replace it with the file from this computer?`,'Replace'))throw new Error('');DB.busy=true;over=true}
      st(`<div class="upl"><b>${esc(name)}</b><div class="mbar"><i id="dibar" style="width:0%;background:var(--a1)"></i></div><span class="dim mono" id="dipct">uploading</span></div>`);
      await upOne(chk.ticket,local,over,p=>{if($('#dibar'))$('#dibar').style.width=(p*100).toFixed(1)+'%';if($('#dipct'))$('#dipct').textContent=p>=1?'done':Math.round(p*100)+'%'});dbFiles()}
    DB.busy=false;
    if(!await confirm2(`Restore <code>${esc(name)}</code> on <b>${esc(i.label)}</b> exactly as the file says?<br><br>Every database in the file is created if missing, and its tables <b>replace</b> the tables with the same name. ${backup?'All databases are backed up first.':'<b style="color:var(--warn)">No backup will be made.</b>'}`,'Restore'))throw new Error('');
    DB.busy=true;const t0=Date.now();st(`<span class="spin"></span> ${backup?'backing up all databases, then ':''}restoring… <span id="ditm"></span>`);
    const tm=setInterval(()=>{if($('#ditm'))$('#ditm').textContent=Math.round((Date.now()-t0)/1000)+'s'},1000);
    let r;try{r=await api('/api/db_restore',{server:DB.server,inst,file:name,backup})}finally{clearInterval(tm)}
    DB.busy=false;dbPane(`<div class="row" style="gap:8px;flex-wrap:wrap"><b style="color:var(--ok)">${ic('check',14)} Restored ${esc(name)}</b><span class="dim small">${r.secs}s</span><span class="grow"></span><button class="btn sm ghost" id="dbok">OK</button></div>
      ${r.backup?`<div class="small dim mono" style="margin-top:6px">Backup from before: ${esc(r.backup.path)} (${fmtB(r.backup.size)})</div>`:''}${r.warn?`<pre class="term" style="max-height:20vh;overflow:auto;margin-top:8px">${esc(r.warn)}</pre>`:''}`);
    $('#dbok').onclick=()=>dbPane('');toast('Restored '+esc(name),'ok');dbLoad();dbFiles()}
  catch(e){DB.busy=false;if(btn)btn.disabled=false;if(!e.message){st('');return}
    st(`<div class="note bad"><b>Restore failed</b><pre class="term" style="max-height:30vh;overflow:auto;margin:6px 0 0;white-space:pre-wrap">${esc(e.message)}</pre></div>`);dbLoad()}}

// ---------- SQL query runner ----------
function sqlHist(){try{return JSON.parse(localStorage.getItem('kubeock.sqlhist')||'[]')}catch(_){return[]}}
function dbQuery(inst,db){const i=dbInst(inst);if(!i||!i.ok){toast('Log in to this database first','info');return}
  const H=sqlHist();
  dbPane(`<div class="row" style="gap:8px;flex-wrap:wrap;align-items:center"><b>${ic('code',14)} SQL query · ${esc(i.label)}</b><span class="grow"></span>
     <select id="dqdb" title="Database the query runs in"><option value="">(no database)</option>${i.dbs.map(x=>`<option value="${esc(x.name)}" ${x.name===db?'selected':''}>${esc(x.name)}${x.system?' (system)':''}</option>`).join('')}</select>
     <select id="dqlim" title="Rows shown per result"><option value="100">100 rows</option><option value="1000" selected>1,000 rows</option><option value="5000">5,000 rows</option></select>
     ${H.length?`<select id="dqhist" style="max-width:200px" title="Recent queries"><option value="">Recent…</option>${H.map((h,k)=>`<option value="${k}">${esc(h.sql.replace(/\s+/g,' ').slice(0,70))}</option>`).join('')}</select>`:''}
     <label class="toggle" title="Off: only SELECT / SHOW / DESCRIBE / EXPLAIN, inside a read-only transaction"><input type="checkbox" id="dqw"><span></span>Allow changes</label></div>
   <textarea id="dqsql" class="mono" rows="6" spellcheck="false" placeholder="SELECT * FROM users ORDER BY id DESC LIMIT 20;      (Ctrl+Enter runs)" style="width:100%;box-sizing:border-box;margin-top:8px;resize:vertical;font-size:12.5px"></textarea>
   <div class="row" style="gap:8px;margin-top:6px;align-items:center"><span id="dqinfo" class="small dim grow">Read-only: nothing can be changed. Several statements: separate them with ;</span>
     <button class="btn ghost sm" id="dqcx">Close</button><button class="btn primary sm" id="dqgo">${ic('play',12)} Run <span class="dim" style="font-weight:400">Ctrl+Enter</span></button></div>
   <div id="dqres"></div>`);
  const ta=$('#dqsql'),w=$('#dqw');setTimeout(()=>ta.focus(),30);
  w.onchange=()=>{ta.classList.toggle('dqwrite',w.checked);$('#dqinfo').innerHTML=w.checked?`<span style="color:var(--warn)">${ic('alert',12)} Changes are saved right away — there is no undo.</span> Risky statements (DROP, TRUNCATE, DELETE without WHERE…) ask again.`:'Read-only: nothing can be changed. Several statements: separate them with ;'};
  if($('#dqhist'))$('#dqhist').onchange=e=>{const h=H[+e.target.value];if(h){ta.value=h.sql;if(h.db!=null&&[...$('#dqdb').options].some(o=>o.value===h.db))$('#dqdb').value=h.db}e.target.value='';ta.focus()};
  ta.onkeydown=e=>{if(e.key==='Enter'&&(e.ctrlKey||e.metaKey)){e.preventDefault();$('#dqgo').click()}};
  $('#dqcx').onclick=()=>dbPane('');
  $('#dqgo').onclick=async()=>{const sql=ta.value.trim();if(!sql){ta.focus();return}const b=$('#dqgo'),res=$('#dqres');b.disabled=true;
    res.innerHTML='<div class="small dim" style="margin-top:8px"><span class="spin"></span> running…</div>';
    try{const r=await api('/api/db_query',{server:DB.server,inst,db:$('#dqdb').value,sql,write:w.checked,limit:+$('#dqlim').value});
      const h=sqlHist().filter(x=>x.sql!==sql);h.unshift({sql,db:$('#dqdb').value});try{localStorage.setItem('kubeock.sqlhist',JSON.stringify(h.slice(0,30)))}catch(_){}
      DB.qres=r.results;
      res.innerHTML=`<div class="small dim" style="margin-top:8px">${r.statements} statement${r.statements==1?'':'s'} · ${r.ms} ms${r.write?' · <span style="color:var(--warn)">changes allowed</span>':' · read-only'}${r.truncated?' · <span style="color:var(--warn)">output was cut off</span>':''}</div>`
        +(r.error?`<div class="note bad" style="margin-top:8px"><b>Error</b>${r.results.length?' (the statements before it ran)':''}<pre class="term" style="margin:6px 0 0;white-space:pre-wrap">${esc(r.error)}</pre></div>`:'')
        +r.results.map((t,k)=>`<div class="dqbox"><div class="row" style="gap:8px;align-items:center"><span class="mono small dim grow" title="${esc(t.statement)}" style="overflow:hidden;text-overflow:ellipsis;white-space:nowrap">${esc(t.statement)}</span>
            <span class="small"><b>${t.rows.length+t.more}</b> row${t.rows.length+t.more==1?'':'s'}${t.more?` <span class="dim">(showing ${t.rows.length})</span>`:''}</span>
            ${t.rows.length?`<button class="btn ghost sm" data-qcsv="${k}" title="Copy as CSV">${ic('copy',12)} CSV</button><button class="btn ghost sm" data-qdl="${k}" title="Download as .csv">${ic('download',12)}</button>`:''}</div>
          ${t.cols.length?`<div class="dqwrap"><table class="qtable"><thead><tr>${t.cols.map(c=>`<th>${esc(c)}</th>`).join('')}</tr></thead><tbody>${t.rows.map(rw=>`<tr>${rw.map(v=>v===null?'<td class="qnull">NULL</td>':`<td title="${esc(v.length>60?v.slice(0,1000):'')}">${esc(v)}</td>`).join('')}</tr>`).join('')}</tbody></table></div>`:'<div class="small dim" style="padding:6px 2px">No rows.</div>'}</div>`).join('')
        +(!r.error&&!r.results.length?'<div class="small" style="margin-top:8px;color:var(--ok)">'+ic('check',13)+' Done. No rows returned.</div>':'');
      res.onclick=async e=>{const c=e.target.closest('[data-qcsv]'),d=e.target.closest('[data-qdl]');if(!c&&!d)return;const t=DB.qres[+(c||d).dataset[c?'qcsv':'qdl']];
        const cell=v=>v===null?'':/[",\n\r]/.test(v)?'"'+v.replace(/"/g,'""')+'"':v,csv=[t.cols,...t.rows].map(r=>r.map(cell).join(',')).join('\n');
        if(c){try{await navigator.clipboard.writeText(csv);toast(`Copied ${t.rows.length} rows as CSV`,'ok')}catch(_){toast('Could not copy','bad')}}
        else{const a=document.createElement('a');a.href=URL.createObjectURL(new Blob([csv],{type:'text/csv'}));a.download=`query-${new Date().toISOString().slice(0,19).replace(/[T:]/g,'-')}.csv`;document.body.appendChild(a);a.click();a.remove()}}}
    catch(e){res.innerHTML=e.message.startsWith('Cancelled')?'':`<div class="note bad" style="margin-top:8px"><pre class="term" style="margin:0;white-space:pre-wrap">${esc(e.message)}</pre></div>`}
    finally{b.disabled=false}}}
async function dbRm(name){if(!await confirm2(`Delete the backup file <code>${esc(name)}</code> from the server? This can't be undone.`,'Delete'))return;
  try{await api('/api/db_rmfile',{server:DB.server,name});toast('Deleted '+esc(name),'ok')}catch(e){toast(esc(e.message),'bad')}dbFiles()}

