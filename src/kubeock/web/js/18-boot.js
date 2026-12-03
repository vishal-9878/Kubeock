if(EMBED&&new URLSearchParams(location.search).get('page')==='k8s'){document.body.classList.add('embed');      // a cluster tab
  const cid=new URLSearchParams(location.search).get('server');S.page='k8s';
  openTerm=(...a)=>parent.openTerm(...a);goHome=async()=>{if(await k8CloseD())parent.wtCloseFrame(window)};
  window.wtActive=on=>{if(!on)kStop();else if(K.cid){kStart();k8Load(true)}};
  (async()=>{setView('k8s');try{const j=await api('/api/k8s_clusters');Object.assign(K,{clusters:j.clusters,kubectl:j.kubectl,helm:j.helm,known:j.known})}catch(e){toast(esc(e.message),'bad')}
    if(!K.clusters.some(c=>c.id===cid)){$('#k8v').innerHTML=`<div class="k8home"><div class="note warn">This cluster is not in your kubeconfig / Kubeock any more.</div></div>`;return}
    k8Open(cid)})()}
else if(EMBED){document.body.classList.add('embed');const P=new URLSearchParams(location.search),srv=P.get('server');
  S.page=P.get('page')==='pm2'?'pm2':'docker';
  openTerm=(...a)=>parent.openTerm(...a);           // one terminal panel for all tabs, in the main window
  goHome=async()=>{if(await closeDetail())parent.wtCloseFrame(window)};
  const os=openServer;openServer=(n,t)=>{os(n,t);try{parent.wtLabel(window,n,S.page)}catch(_){}};
  window.wtGoto=g=>{if(g.pu){S.pendingP={user:g.pu,name:g.pn};if(S.mode==='pm2'){const p=pm2Procs().find(x=>x.user===g.pu&&x.name===g.pn);if(p){S.pendingP=null;pselect(p)}else pm2Scan()}}
    if(g.c)scan(srv).then(()=>{const x=S.containers.find(y=>y.server===srv&&y.name===g.c);if(x&&(!S.sel||S.sel.name!==x.name))select(x)})};
  window.wtActive=on=>{if(!on)stopLive();else if(S.view==='list'&&$('#flive').checked&&!S.liveTimer)startLive()};
  (async()=>{const ld=pg=>api('/api/servers',{page:pg,only:srv});
    try{const j=await ld(S.page);if(!j.servers.some(x=>x.name===srv)){const e=(await ld(S.page==='pm2'?'docker':'pm2')).servers.find(x=>x.name===srv);if(e)j.servers.push(e)}
      if(P.get('pu'))S.pendingP={user:P.get('pu'),name:P.get('pn')};
      applyPage(j);openServer(srv);if(P.get('c'))wtGoto({c:P.get('c')})}catch(e){toast(esc(e.message),'bad')}})();
}else{(()=>{let v='dash';try{v=localStorage.getItem('kubeock.view')||'dash'}catch(_){}return v==='dash'?openDash():loadHome()})().then(()=>wtRender());wtRestore()}
