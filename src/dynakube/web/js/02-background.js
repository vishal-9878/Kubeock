// ---------- interactive background: drifting particles that the mouse pulls into an orbit; a click sends a ripple ----------
// Runs only in the main window; server tabs (iframes) forward their mouse here. Pauses when hidden, slows down when idle.
const FX=EMBED?null:(()=>{
  const cv=$('#fx'),bg=document.querySelector('.bg'),cx=cv&&cv.getContext('2d');
  let COLS=['91,91,246','63,124,247','30,167,255','30,167,255','168,180,255'];
  function recolor(){const cs=getComputedStyle(document.documentElement),g=k=>cs.getPropertyValue(k).trim().replace(/\s/g,'');
    const a=g('--a1rgb'),m=g('--amid'),b=g('--a2rgb');if(a&&m&&b){COLS=[a,m,b,b,'168,180,255'];for(const arr of [P,ST,BB,FF,FL,GX])for(const p of arr)p.c=rc();SPR={};if(mode==='flow')cx.clearRect(0,0,W,H)}}
  const rc=()=>COLS[Math.random()*COLS.length|0];
  const MODES=['network','stars','bubbles','aurora','fireflies','flow','galaxy','solar','planet'];
  let mode=(()=>{try{const v=localStorage.getItem('dynakube.fxs');return MODES.includes(v)?v:'network'}catch(_){return 'network'}})();
  let FDT=1,ST=[],BB=[],FF=[],FL=[],GX=[],SS=[],CM=[],PA={},SPR={},warp=0,spin=0,ox=0,oy=0,wt=0,tick=0;
  const reduce=matchMedia('(prefers-reduced-motion: reduce)').matches;
  let on=(()=>{try{return localStorage.getItem('dynakube.fx')!=='0'}catch(_){return true}})();
  let W=0,H=0,dpr=1,P=[],R=[],raf=0,last=0,idle=0,odd=false;
  const m={x:-999,y:-999,tx:-999,ty:-999,in:false,t:0};
  function size(){dpr=Math.min(devicePixelRatio||1,mode==='planet'?2:1.5);W=innerWidth;H=innerHeight;cv.width=W*dpr;cv.height=H*dpr;cx.setTransform(dpr,0,0,dpr,0,0);
    init();if(!raf)draw(performance.now(),true)}
  function init(){
    if(mode==='network'){const n=Math.max(30,Math.min(100,Math.round(W*H/18000)));
      while(P.length<n){const a=Math.random()*6.283,v=.08+Math.random()*.22;
        P.push({x:Math.random()*W,y:Math.random()*H,vx:0,vy:0,bx:Math.cos(a)*v,by:Math.sin(a)*v,r:.7+Math.random()*1.6,c:rc(),tw:Math.random()*6.283})}
      P.length=n}
    else if(mode==='stars'){const n=Math.round(Math.max(160,Math.min(450,W*H/4500)));ox=W/2;oy=H/2;
      while(ST.length<n)ST.push(star(true));ST.length=n}
    else if(mode==='bubbles'){const n=Math.round(Math.max(18,Math.min(60,W*H/28000)));BB=BB.filter(b=>!b.pop);
      while(BB.length<n)BB.push(bub(true));BB.length=n}
    else if(mode==='fireflies'){const n=Math.round(Math.max(30,Math.min(80,W*H/18000)));while(FF.length<n)FF.push(fly());FF.length=n}
    else if(mode==='flow'){const n=Math.round(Math.max(250,Math.min(700,W*H/2200)));while(FL.length<n)FL.push(flp());FL.length=n;cx.clearRect(0,0,W,H)}
    else if(mode==='galaxy'){const n=Math.round(Math.max(1200,Math.min(2600,W*H/450)));ox=W/2;oy=H/2;while(GX.length<n)GX.push(gstar());GX.length=n}
    if(mode==='solar'||mode==='planet'){const n=Math.round(Math.max(120,Math.min(380,W*H/5000)));SS=[];for(let i=0;i<n;i++)SS.push({x:Math.random()*W,y:Math.random()*H,r:Math.random()<.08?1.6:Math.random()*1.1+.3,tw:Math.random()*6.283,f:.02+Math.random()*.04,d:Math.random()});
      ox=W/2;oy=H/2;CM=[];if(mode==='planet'){JS=[];NEB=null}if(mode==='solar'&&!PL[0].a)PL.forEach((p,i)=>p.a=Math.random()*6.283)}}
  // ---- network: drifting points joined by lines, swirling around the mouse
  function netStep(dt){const RA=260,mx=m.x,my=m.y,near=m.in;
    for(const p of P){
      if(near){const dx=mx-p.x,dy=my-p.y,d=Math.hypot(dx,dy)||1;
        if(d<RA){const f=(1-d/RA);
          const pull=d<46?-.9:.55;                                  // pulled in, but kept off the cursor itself
          p.vx+=(dx/d*pull - dy/d*.75)*f*.09*dt;p.vy+=(dy/d*pull + dx/d*.75)*f*.09*dt}}   // + a sideways push = a swirl
      for(const r of R){const dx=p.x-r.x,dy=p.y-r.y,d=Math.hypot(dx,dy)||1,w=Math.abs(d-r.rad);
        if(w<40){const f=(1-w/40)*r.a*.8*dt;p.vx+=dx/d*f;p.vy+=dy/d*f}}
      p.vx*=Math.pow(.955,dt);p.vy*=Math.pow(.955,dt);
      p.x+=(p.vx+p.bx)*dt;p.y+=(p.vy+p.by)*dt;p.tw+=.03*dt;
      if(p.x<-20)p.x=W+20;else if(p.x>W+20)p.x=-20;if(p.y<-20)p.y=H+20;else if(p.y>H+20)p.y=-20}}
  function netRender(){const L=118,L2=L*L,mx=m.x,my=m.y,near=m.in;
    cx.lineWidth=1;
    for(let i=0;i<P.length;i++){const a=P[i];
      for(let j=i+1;j<P.length;j++){const b=P[j],dx=a.x-b.x,dy=a.y-b.y,d2=dx*dx+dy*dy;if(d2>L2)continue;
        let al=(1-Math.sqrt(d2)/L)*.16;
        if(near){const md=Math.hypot((a.x+b.x)/2-mx,(a.y+b.y)/2-my);if(md<220)al+= (1-md/220)*.32}
        cx.strokeStyle=`rgba(${a.c},${al.toFixed(3)})`;cx.beginPath();cx.moveTo(a.x,a.y);cx.lineTo(b.x,b.y);cx.stroke()}}
    if(near)for(const p of P){const d=Math.hypot(p.x-mx,p.y-my);if(d<200){
      cx.strokeStyle=`rgba(${p.c},${((1-d/200)*.6).toFixed(3)})`;cx.beginPath();cx.moveTo(p.x,p.y);cx.lineTo(mx,my);cx.stroke()}}
    for(const p of P){const tw=.55+.45*Math.sin(p.tw),boost=near?Math.max(0,1-Math.hypot(p.x-mx,p.y-my)/200):0;
      cx.fillStyle=`rgba(${p.c},${(.06+.1*boost)*tw+.03})`;cx.beginPath();cx.arc(p.x,p.y,p.r*4+boost*3,0,6.283);cx.fill();
      cx.fillStyle=`rgba(${p.c},${Math.min(1,.45*tw+.25+boost*.5).toFixed(3)})`;cx.beginPath();cx.arc(p.x,p.y,p.r+boost*.8,0,6.283);cx.fill()}}
  // ---- stars: flying through a starfield; the mouse steers, a click is a short warp
  function star(any){return{x:(Math.random()-.5)*W*2.4,y:(Math.random()-.5)*H*2.4,z:any?1+Math.random()*W:W,pz:0,c:rc()}}
  function starStep(dt){ox+=((m.in?W/2-(m.x-W/2)*.35:W/2)-ox)*.04*dt;oy+=((m.in?H/2-(m.y-H/2)*.35:H/2)-oy)*.04*dt;
    const sp=(1.6+warp*26)*dt;for(const s of ST){s.pz=s.z;s.z-=sp;if(s.z<1){Object.assign(s,star(false));s.pz=s.z}}warp*=Math.pow(.94,dt)}
  function starRender(){const k=W*.5;cx.lineCap='round';
    for(const s of ST){const x=ox+s.x/s.z*k,y=oy+s.y/s.z*k;if(x<-50||x>W+50||y<-50||y>H+50)continue;
      const px=ox+s.x/s.pz*k,py=oy+s.y/s.pz*k,f=1-s.z/W,a=Math.min(1,.3+f*1.1);
      cx.strokeStyle=`rgba(${s.c},${(a*.75).toFixed(3)})`;cx.lineWidth=.6+f*2.4;cx.beginPath();cx.moveTo(px,py);cx.lineTo(x,y);cx.stroke();
      cx.fillStyle=`rgba(${s.c},${a.toFixed(3)})`;cx.beginPath();cx.arc(x,y,.6+f*1.6,0,6.283);cx.fill();
      if(f>.55){cx.fillStyle=`rgba(${s.c},${((f-.55)*.3).toFixed(3)})`;cx.beginPath();cx.arc(x,y,f*6,0,6.283);cx.fill()}}}
  // ---- bubbles: soft bubbles rising; the mouse pushes them away, a click blows a few small ones
  function bub(any,x,y){const r=6+Math.random()**2*44;return{x:x??Math.random()*W,y:y??(any?Math.random()*H:H+r+Math.random()*60),r,vx:0,vy:0,
    sp:.18+Math.random()*.3+(r<14?.25:0),ph:Math.random()*6.283,c:rc()}}
  function bubStep(dt){const mx=m.x,my=m.y;
    for(const b of BB){b.ph+=.015*dt;
      if(m.in){const dx=b.x-mx,dy=b.y-my,d=Math.hypot(dx,dy)||1,RA=b.r+150;if(d<RA){const f=(1-d/RA)*.35*dt;b.vx+=dx/d*f;b.vy+=dy/d*f}}
      b.vx*=Math.pow(.95,dt);b.vy*=Math.pow(.95,dt);b.x+=(b.vx+Math.sin(b.ph)*.3)*dt;b.y+=(b.vy-b.sp)*dt;
      if(b.x<-b.r-20)b.x=W+b.r;else if(b.x>W+b.r+20)b.x=-b.r}
    BB=BB.filter(b=>{if(b.y>-b.r-20)return true;if(b.pop)return false;Object.assign(b,bub(false));return true})}
  function bubRender(){for(const b of BB){const near=m.in?Math.max(0,1-Math.hypot(b.x-m.x,b.y-m.y)/(b.r+160)):0;
    const g=cx.createRadialGradient(b.x-b.r*.35,b.y-b.r*.35,b.r*.05,b.x,b.y,b.r);
    g.addColorStop(0,`rgba(${b.c},${(.22+near*.2).toFixed(3)})`);g.addColorStop(.7,`rgba(${b.c},${(.07+near*.08).toFixed(3)})`);g.addColorStop(1,`rgba(${b.c},0)`);
    cx.fillStyle=g;cx.beginPath();cx.arc(b.x,b.y,b.r,0,6.283);cx.fill();
    cx.strokeStyle=`rgba(${b.c},${(.22+near*.35).toFixed(3)})`;cx.lineWidth=1;cx.beginPath();cx.arc(b.x,b.y,b.r,0,6.283);cx.stroke();
    cx.fillStyle=`rgba(255,255,255,${(.12+near*.2).toFixed(3)})`;cx.beginPath();cx.arc(b.x-b.r*.4,b.y-b.r*.4,Math.max(1,b.r*.14),0,6.283);cx.fill()}}
  // ---- aurora: glowing curtains of light that sway; they bend towards the mouse and light up under it
  function auroraRender(){const st=8;
    for(let k=0;k<3;k++){const c=COLS[[0,2,1][k]],base=H*(.28+k*.16),amp=38+k*14,pts=[];
      for(let x=-st;x<=W+st;x+=st){let y=base+Math.sin(x*.0019+wt*(.55+k*.18)+k*2.1)*amp+Math.sin(x*.0047-wt*.8+k)*amp*.45;
        if(m.in){const dx=x-m.x;y+=(Math.max(base-160,Math.min(base+160,m.y))-y)*.35*Math.exp(-dx*dx/45000)}
        for(const r of R){const w=Math.abs(Math.hypot(x-r.x,y-r.y)-r.rad);if(w<60)y-=(1-w/60)*r.a*26}
        const near=m.in?Math.max(0,1-Math.hypot(x-m.x,(y-m.y)*.6)/260):0;
        const h=70+(Math.sin(x*.006+wt*1.3+k*4)*.5+.5)*(Math.sin(x*.0023-wt*.5+k)*.5+.5)*170+k*18+near*70;
        pts.push([x,y,h,near])}
      const g=cx.createLinearGradient(0,base-amp-260,0,base+amp+14);
      g.addColorStop(0,`rgba(${c},0)`);g.addColorStop(.5,`rgba(${c},.08)`);g.addColorStop(.88,`rgba(${c},.26)`);g.addColorStop(1,`rgba(${c},0)`);
      cx.fillStyle=g;cx.beginPath();pts.forEach(([x,y,h],i)=>i?cx.lineTo(x,y-h):cx.moveTo(x,y-h));
      for(let i=pts.length-1;i>=0;i--)cx.lineTo(pts[i][0],pts[i][1]+8);cx.closePath();cx.fill();
      cx.strokeStyle=g;cx.lineWidth=1.2;                         // fine vertical rays for the curtain texture
      for(let i=0;i<pts.length;i++){const [x,y,h,near]=pts[i],f=.5+.5*Math.sin(i*1.7+wt*2.2+k*3);
        cx.globalAlpha=Math.min(.9,.25+f*.45+near*.4);cx.beginPath();cx.moveTo(x+(f-.5)*4,y-h*(.55+f*.45));cx.lineTo(x,y+4);cx.stroke()}
      cx.globalAlpha=1;cx.beginPath();pts.forEach(([x,y],i)=>i?cx.lineTo(x,y):cx.moveTo(x,y));cx.strokeStyle=`rgba(${c},.32)`;cx.lineWidth=1.5;cx.stroke()}}
  // ---- fireflies: soft glowing dots that wander and blink; they gather around the mouse, a click scatters them
  function sprite(c){if(SPR[c])return SPR[c];const o=document.createElement('canvas');o.width=o.height=64;const g2=o.getContext('2d'),gr=g2.createRadialGradient(32,32,0,32,32,32);
    gr.addColorStop(0,`rgba(255,255,255,.95)`);gr.addColorStop(.12,`rgba(${c},.9)`);gr.addColorStop(.4,`rgba(${c},.25)`);gr.addColorStop(1,`rgba(${c},0)`);g2.fillStyle=gr;g2.fillRect(0,0,64,64);return SPR[c]=o}
  function fly(){return{x:Math.random()*W,y:Math.random()*H,vx:0,vy:0,a:Math.random()*6.283,s:.25+Math.random()*.45,ph:Math.random()*6.283,f:.02+Math.random()*.03,r:5+Math.random()*9,c:Math.random()<.35?'255,206,92':rc()}}
  function flyStep(dt){for(const p of FF){p.a+=(Math.random()-.5)*.25*dt;p.ph+=p.f*dt;
      let ax=Math.cos(p.a)*p.s*.06,ay=Math.sin(p.a)*p.s*.06;
      if(m.in){const dx=m.x-p.x,dy=m.y-p.y,d=Math.hypot(dx,dy)||1;if(d<320){const f=(1-d/320);ax+=(dx/d*(d<70?-.6:.35)-dy/d*.5)*f*.05;ay+=(dy/d*(d<70?-.6:.35)+dx/d*.5)*f*.05}}
      for(const r of R){const dx=p.x-r.x,dy=p.y-r.y,d=Math.hypot(dx,dy)||1;if(Math.abs(d-r.rad)<50){ax+=dx/d*r.a*.5;ay+=dy/d*r.a*.5}}
      p.vx=(p.vx+ax*dt)*Math.pow(.96,dt);p.vy=(p.vy+ay*dt)*Math.pow(.96,dt);p.x+=(p.vx+Math.cos(p.a)*p.s*.4)*dt;p.y+=(p.vy+Math.sin(p.a)*p.s*.4)*dt;
      if(p.x<-30)p.x=W+30;else if(p.x>W+30)p.x=-30;if(p.y<-30)p.y=H+30;else if(p.y>H+30)p.y=-30}}
  function flyRender(){for(const p of FF){const b=Math.pow(.5+.5*Math.sin(p.ph),2),near=m.in?Math.max(0,1-Math.hypot(p.x-m.x,p.y-m.y)/260):0,
      sz=p.r*(1.4+b*1.6+near*1.2);cx.globalAlpha=Math.min(1,.15+b*.75+near*.3);cx.drawImage(sprite(p.c),p.x-sz,p.y-sz,sz*2,sz*2)}cx.globalAlpha=1}
  // ---- flow: thousands of fine trails following an invisible current; the current swirls around the mouse
  function flp(x,y){return{x:x??Math.random()*W,y:y??Math.random()*H,px:0,py:0,life:60+Math.random()*240,v:.8+Math.random()*1.2,c:rc()}}
  function flowStep(dt){for(const p of FL){p.px=p.x;p.py=p.y;
      let a=Math.sin(p.x*.0024+wt*.35)*Math.cos(p.y*.0029-wt*.25)*2.4+Math.sin((p.x+p.y)*.0011+wt*.2)*1.4;
      let vx=Math.cos(a)*p.v,vy=Math.sin(a)*p.v;
      if(m.in){const dx=p.x-m.x,dy=p.y-m.y,d=Math.hypot(dx,dy)||1;if(d<260){const f=(1-d/260)*2.2;vx+=(-dy/d)*f-dx/d*f*.25;vy+=(dx/d)*f-dy/d*f*.25}}
      p.x+=vx*dt;p.y+=vy*dt;p.life-=dt;
      if(p.life<0||p.x<-5||p.x>W+5||p.y<-5||p.y>H+5){Object.assign(p,flp());p.px=p.x;p.py=p.y}}}
  function flowRender(){cx.globalCompositeOperation='destination-out';cx.fillStyle='rgba(0,0,0,.075)';cx.fillRect(0,0,W,H);cx.globalCompositeOperation='source-over';
    cx.lineWidth=1.1;cx.lineCap='round';const by={};for(const p of FL)(by[p.c]=by[p.c]||[]).push(p);
    for(const c in by){cx.strokeStyle=`rgba(${c},.55)`;cx.beginPath();for(const p of by[c]){cx.moveTo(p.px,p.py);cx.lineTo(p.x,p.y)}cx.stroke()}}
  // ---- galaxy: a slowly turning spiral galaxy; its centre drifts towards the mouse, a click gives it a spin
  function gstar(){const arm=Math.random()*2|0,r=Math.pow(Math.random(),1.35),sc=(Math.random()-.5)*(.75-.45*r)+(Math.random()-.5)*.25;
    return{r,a:arm*Math.PI+r*5.6+sc*1.9,z:Math.random(),c:r<.14?'255,236,205':rc(),s:Math.random()<.04?3:Math.random()<.3?1.6:1}}
  function galStep(dt){ox+=((m.in?W/2+(m.x-W/2)*.3:W/2)-ox)*.03*dt;oy+=((m.in?H/2+(m.y-H/2)*.3:H/2)-oy)*.03*dt;wt+=spin*.03*dt;spin*=Math.pow(.96,dt)}
  function galRender(){const Rm=Math.min(W,H)*.68,t=wt*.6,tilt=.5,rot=-.35;
    const g=cx.createRadialGradient(ox,oy,0,ox,oy,Rm*.45);g.addColorStop(0,`rgba(255,240,222,.35)`);g.addColorStop(.18,`rgba(${COLS[1]},.16)`);g.addColorStop(.6,`rgba(${COLS[0]},.05)`);g.addColorStop(1,`rgba(${COLS[0]},0)`);
    cx.fillStyle=g;cx.beginPath();cx.ellipse(ox,oy,Rm*.45,Rm*.45*tilt,rot,0,6.283);cx.fill();
    const ca=Math.cos(rot),sa=Math.sin(rot),big=[];
    for(const p of GX){const ang=p.a+t*(1.7-p.r*1.15),x0=Math.cos(ang)*p.r*Rm,y0=Math.sin(ang)*p.r*Rm*tilt,x=ox+x0*ca-y0*sa,y=oy+x0*sa+y0*ca;
      if(x<-6||x>W+6||y<-6||y>H+6)continue;
      if(p.s>2){big.push(p,x,y);continue}
      cx.fillStyle=`rgba(${p.c},${(.3+p.z*.65).toFixed(2)})`;cx.fillRect(x,y,p.s*1.2,p.s*1.2)}
    for(let i=0;i<big.length;i+=3){const p=big[i],sz=4+p.z*6;cx.globalAlpha=.55+p.z*.45;cx.drawImage(sprite(p.c),big[i+1]-sz,big[i+2]-sz,sz*2,sz*2)}cx.globalAlpha=1}
  // ---- shared for the space styles: twinkling stars with parallax, comets / shooting stars
  function spaceStars(par){for(const s of SS){s.tw+=s.f;const x=s.x-(m.in?(m.x-W/2)*par*s.d:0),y=s.y-(m.in?(m.y-H/2)*par*s.d:0),a=.25+.55*(.5+.5*Math.sin(s.tw));
      cx.fillStyle=`rgba(${s.r>1.4?'255,236,200':'220,228,255'},${a.toFixed(2)})`;cx.fillRect(x,y,s.r,s.r)}}
  function comet(x,y,ang){const a=ang??(Math.PI*.15+Math.random()*Math.PI*.2),v=9+Math.random()*6;CM.push({x,y,vx:Math.cos(a)*v,vy:Math.sin(a)*v,life:1})}
  function comets(dt){for(const c of CM){c.x+=c.vx*dt;c.y+=c.vy*dt;c.life-=.012*dt;
      const g=cx.createLinearGradient(c.x,c.y,c.x-c.vx*9,c.y-c.vy*9);g.addColorStop(0,`rgba(255,255,255,${(c.life*.95).toFixed(2)})`);g.addColorStop(.3,`rgba(${COLS[2]},${(c.life*.45).toFixed(2)})`);g.addColorStop(1,`rgba(${COLS[0]},0)`);
      cx.strokeStyle=g;cx.lineWidth=2;cx.lineCap='round';cx.beginPath();cx.moveTo(c.x,c.y);cx.lineTo(c.x-c.vx*9,c.y-c.vy*9);cx.stroke();
      cx.fillStyle=`rgba(255,255,255,${c.life.toFixed(2)})`;cx.beginPath();cx.arc(c.x,c.y,1.8,0,6.283);cx.fill()}
    CM=CM.filter(c=>c.life>0&&c.x>-200&&c.x<W+200&&c.y>-200&&c.y<H+200);
    if(Math.random()<.004*dt&&CM.length<3)comet(Math.random()*W*.7,-20)}
  function sphere(x,y,r,col,lx,ly,dark){const g=cx.createRadialGradient(x+lx*r*.45,y+ly*r*.45,r*.08,x,y,r);
    g.addColorStop(0,`rgba(255,255,255,.55)`);g.addColorStop(.18,col);g.addColorStop(.75,col);g.addColorStop(1,`rgba(0,0,0,${dark??.75})`);
    cx.fillStyle=g;cx.beginPath();cx.arc(x,y,r,0,6.283);cx.fill()}
  // ---- solar system: the sun and eight planets on tilted orbits; hover a planet for its name, a click sends a comet
  const PL=[{n:'Mercury',r:.11,s:3,c:'#a7a39d',sp:2.4},{n:'Venus',r:.16,s:5,c:'#e7c47c',sp:1.6},{n:'Earth',r:.22,s:5.6,c:'#4a8ee6',sp:1.25,moon:1},
    {n:'Mars',r:.28,s:4.2,c:'#d2643d',sp:1},{n:'Jupiter',r:.39,s:12,c:'#d8a270',sp:.55,bands:1},{n:'Saturn',r:.5,s:10,c:'#e2c88e',sp:.42,ring:1},
    {n:'Uranus',r:.6,s:7,c:'#8bd6dd',sp:.3,ring:2},{n:'Neptune',r:.69,s:7,c:'#4c6fe2',sp:.24}];
  function solarRender(dt){spaceStars(.012);const tilt=.36,Rx=Math.min(W*.68,H*1.55);
    ox+=((m.in?W/2-(m.x-W/2)*.06:W/2)-ox)*.03*dt;oy+=((m.in?H*.52-(m.y-H/2)*.06:H*.52)-oy)*.03*dt;
    cx.lineWidth=1;for(const p of PL){cx.strokeStyle=`rgba(${COLS[1]},.10)`;cx.beginPath();cx.ellipse(ox,oy,p.r*Rx,p.r*Rx*tilt,0,0,6.283);cx.stroke()}
    const pos=PL.map(p=>{p.a+=.0016*p.sp*dt*(1+spin*6);const x=ox+Math.cos(p.a)*p.r*Rx,y=oy+Math.sin(p.a)*p.r*Rx*tilt,z=Math.sin(p.a);return{p,x,y,z,s:p.s*1.55*(Math.min(W,H)/850)*(.8+.3*(z+1)/2)}});
    spin*=Math.pow(.97,dt);
    const drawP=o=>{const {p,x,y,s}=o,dx=ox-x,dy=oy-y,dl=Math.hypot(dx,dy)||1,lx=dx/dl,ly=dy/dl;
      if(p.ring){cx.strokeStyle=p.ring===1?'rgba(226,200,142,.55)':'rgba(160,220,230,.4)';cx.lineWidth=p.ring===1?s*.35:1.2;cx.beginPath();cx.ellipse(x,y,s*2.1,s*2.1*.32,-.35,Math.PI,2*Math.PI);cx.stroke()}
      sphere(x,y,s,p.c,lx,ly);
      if(p.bands){cx.save();cx.beginPath();cx.arc(x,y,s,0,6.283);cx.clip();for(let i=-3;i<=3;i++){cx.fillStyle=i%2?'rgba(120,70,40,.28)':'rgba(255,240,220,.12)';cx.fillRect(x-s,y+i*s*.26-s*.08,s*2,s*.16)}cx.restore()}
      if(p.ring){cx.strokeStyle=p.ring===1?'rgba(240,220,170,.75)':'rgba(170,230,240,.55)';cx.lineWidth=p.ring===1?s*.35:1.2;cx.beginPath();cx.ellipse(x,y,s*2.1,s*2.1*.32,-.35,0,Math.PI);cx.stroke()}
      if(p.moon){const ma=p.a*12,mx=x+Math.cos(ma)*s*2.4,my=y+Math.sin(ma)*s*2.4*.45;sphere(mx,my,Math.max(1.2,s*.27),'#c9c9c9',(ox-mx)/dl,(oy-my)/dl)}
      if(m.in&&Math.hypot(m.x-x,m.y-y)<s+16){cx.font='600 12px Inter,system-ui,sans-serif';cx.fillStyle='rgba(255,255,255,.9)';cx.fillText(p.n,x+s+6,y-s-4)}};
    pos.filter(o=>o.z<0).sort((a,b)=>a.z-b.z).forEach(drawP);
    const sr=Math.min(W,H)*.045,pul=1+Math.sin(wt*3)*.04,g=cx.createRadialGradient(ox,oy,0,ox,oy,sr*6*pul);
    g.addColorStop(0,'rgba(255,250,225,1)');g.addColorStop(.12,'rgba(255,214,110,.95)');g.addColorStop(.3,'rgba(255,160,60,.35)');g.addColorStop(1,'rgba(255,120,40,0)');
    cx.fillStyle=g;cx.beginPath();cx.arc(ox,oy,sr*6*pul,0,6.283);cx.fill();
    pos.filter(o=>o.z>=0).sort((a,b)=>a.z-b.z).forEach(drawP);
    comets(dt)}
  // ---- space journey (mode 'planet'): the app is a spaceship flying through the galaxy; new planets come towards it
  // and pass by. Planet surfaces are generated (value-noise textures, lighting, atmosphere, rings) at 512 px for a sharp look.
  const HP=new Uint8Array(512);(()=>{const p=[...Array(256).keys()];for(let i=255;i>0;i--){const j=Math.random()*(i+1)|0;[p[i],p[j]]=[p[j],p[i]]}for(let i=0;i<512;i++)HP[i]=p[i&255]})();
  function vn(x,y){const xi=Math.floor(x),yi=Math.floor(y),xf=x-xi,yf=y-yi,u=xf*xf*(3-2*xf),v=yf*yf*(3-2*yf),h=(i,j)=>HP[(HP[i&255]+(j&255))&511]/255;
    const a=h(xi,yi),b=h(xi+1,yi),c=h(xi,yi+1),d=h(xi+1,yi+1);return a+(b-a)*u+(c-a)*v+(a-b-c+d)*u*v}
  function fbm(x,y,o){let s=0,a=.5,f=1;for(let i=0;i<o;i++){s+=a*vn(x*f,y*f);f*=2.03;a*=.5}return s}
  const mixc=(a,b,t)=>[a[0]+(b[0]-a[0])*t,a[1]+(b[1]-a[1])*t,a[2]+(b[2]-a[2])*t];
  const PTYPES=['gas','earth','rock','ice','lava','gas','alien'];
  function makePlanet(type){const S=512,ring=type==='gas'&&Math.random()<.65||type==='ice'&&Math.random()<.3,D=ring?Math.round(S*.42):Math.round(S*.78),r=D/2;   // glow (1.22 r) and rings (2.25 r) stay inside the sprite
    const body=document.createElement('canvas');body.width=body.height=D;const bx=body.getContext('2d'),img=bx.createImageData(D,D),px=img.data;
    const ox2=Math.random()*100,oy2=Math.random()*100,L=[-.62,-.48,.62],ll=Math.hypot(...L);L[0]/=ll;L[1]/=ll;L[2]/=ll;
    const pal={gas:[[214,170,120],[160,100,70],[236,214,176],[120,80,60],[200,150,110]],gas2:[[120,150,220],[70,90,170],[180,200,240],[50,60,130],[150,170,230]],
      rock:[[120,104,92],[205,185,160]],ice:[[210,236,250],[140,195,230]],alien:[[150,90,220],[60,200,200]]};
    const g2=Math.random()<.5?pal.gas:pal.gas2,tilt=(Math.random()-.5)*.5,ct=Math.cos(tilt),st=Math.sin(tilt);
    const craters=[];if(type==='rock'||type==='ice')for(let i=0;i<26;i++)craters.push([Math.random()*2-1,Math.random()*2-1,.03+Math.random()**2*.16]);
    for(let y=0;y<D;y++)for(let x=0;x<D;x++){let nx=(x+.5)/r-1,ny=(y+.5)/r-1;const d2=nx*nx+ny*ny;if(d2>1)continue;const nz=Math.sqrt(1-d2);
      const tx=nx*ct-ny*st,ty=nx*st+ny*ct,u=tx/(nz+.7)*1.7+ox2,v=ty/(nz+.7)*1.7+oy2;let c,emit=0,spec=0;
      if(type==='gas'){const t=ty*7+fbm(u*1.6,v*6,5)*2.2+fbm(u*4,v*14,3)*.6,k=(Math.sin(t*1.7)*.5+.5),k2=(Math.sin(t*3.1+1)*.5+.5);c=mixc(mixc(g2[0],g2[2],k),mixc(g2[1],g2[3],k2),.45);
        const sx=u-ox2-.4,sy=v-oy2+.5;if(sx*sx*3+sy*sy*14<.05)c=mixc(c,[200,90,60],.6)}
      else if(type==='earth'){const h=fbm(u*1.4,v*1.4,6);if(h>.53){const t=fbm(u*5+9,v*5,4);c=mixc([70,120,60],[170,150,100],Math.min(1,(h-.53)*6+t*.4));if(Math.abs(ty)>.82)c=[235,240,245]}
        else{c=mixc([10,40,110],[30,90,170],h/.53);spec=1}const cl=fbm(u*2.2+40,v*3,5);if(cl>.55)c=mixc(c,[250,250,252],Math.min(1,(cl-.55)*4))}
      else if(type==='rock'||type==='ice'){const P=type==='rock'?pal.rock:pal.ice,h=fbm(u*2.5,v*2.5,6);c=mixc(P[0],P[1],h);
        for(const [cx2,cy2,cr] of craters){const dd=Math.hypot(tx-cx2,ty-cy2)/cr;if(dd<1){c=mixc(c,P[0].map(z=>z*.55),(1-dd)*.55);if(dd>.82)c=mixc(c,P[1].map(z=>Math.min(255,z*1.15)),.5)}}
        if(type==='ice'&&Math.abs(fbm(u*3,v*3,4)-.5)<.012)c=mixc(c,[90,150,190],.6)}
      else if(type==='lava'){const h=fbm(u*2.2,v*2.2,6);c=mixc([30,20,20],[70,50,45],h);const cr=Math.abs(fbm(u*3.5+3,v*3.5,5)-.5);if(cr<.035){emit=1-cr/.035}}
      else{const t=fbm(u*1.8,v*1.8,6),k=Math.sin(t*9)*.5+.5;c=mixc(pal.alien[0],pal.alien[1],k)}
      const dif=Math.max(0,nx*L[0]+ny*L[1]+nz*L[2]),sh=.1+1.05*Math.pow(dif,.7),limb=.62+.38*nz;
      let R=c[0]*sh*limb,G=c[1]*sh*limb,B=c[2]*sh*limb;
      if(spec){const hx=nx-L[0],hy=ny-L[1],hz=nz-L[2]+1,hl=Math.hypot(hx,hy,hz)||1,sp=Math.pow(Math.max(0,hz/hl),60)*.6;R+=255*sp;G+=255*sp;B+=255*sp}
      if(emit){R=R*(1-emit)+255*emit;G=G*(1-emit)+(120+80*emit)*emit;B=B*(1-emit)+40*emit}
      const o=(y*D+x)*4,edge=Math.min(1,(1-Math.sqrt(d2))*r*.9);px[o]=R;px[o+1]=G;px[o+2]=B;px[o+3]=255*edge}
    bx.putImageData(img,0,0);
    const cv2=document.createElement('canvas');cv2.width=cv2.height=S;const sx=cv2.getContext('2d'),C=S/2;
    const atm={gas:'255,210,160',earth:'120,180,255',rock:'200,200,210',ice:'170,230,255',lava:'255,120,60',alien:'190,140,255'}[type];
    const ag=sx.createRadialGradient(C,C,r*.92,C,C,r*1.22);ag.addColorStop(0,`rgba(${atm},${type==='rock'?.22:.55})`);ag.addColorStop(1,`rgba(${atm},0)`);
    sx.fillStyle=ag;sx.beginPath();sx.arc(C,C,r*1.22,0,6.283);sx.fill();
    const rt=-.38+Math.random()*.25,rings=ring?[...Array(9)].map((_,i)=>[1.35+i*.11,.08+Math.random()*.06,Math.random()]):[];
    const drawRings=(a0,a1)=>{for(const [k,w,b] of rings){sx.strokeStyle=`rgba(${type==='ice'?'200,225,240':'225,205,165'},${(.18+b*.4).toFixed(2)})`;sx.lineWidth=r*w;sx.beginPath();sx.ellipse(C,C,r*k,r*k*.28,rt,a0,a1);sx.stroke()}};
    if(ring)drawRings(Math.PI,2*Math.PI);
    sx.drawImage(body,C-r,C-r);
    if(ring)drawRings(0,Math.PI);
    return {img:cv2,br:r/S}}
  let JS=[],JP=[],NEB=null,jboost=0,jnext=0,jq=[];
  function jInit(){const n=Math.round(Math.max(500,Math.min(1100,W*H/1700)));JS=[];for(let i=0;i<n;i++)JS.push(jstar(true));NEB=null;
    if(!JP.length){jq=[];spawnPlanet(.9,true)}jnext=240}
  function jstar(any){return{x:(Math.random()-.5)*3,y:(Math.random()-.5)*3,z:any?Math.random()*1+.02:1,pz:0,t:Math.random()<.15?1:0}}
  let jlast='';
  function spawnPlanet(z,now){let type;do{type=PTYPES[Math.random()*PTYPES.length|0]}while(type===jlast);jlast=type;
    const side=Math.random()<.5?-1:1,zz=z??1.6,p={type,z:zz,x:side*(.16+Math.random()*.42)*zz,y:(Math.random()-.5)*.5*zz,r:.07+Math.random()*.13,sp:null,a:0};
    JP.push(p);const go=()=>{p.sp=makePlanet(type)};now?go():setTimeout(go,30)}
  function nebula(){const c2=document.createElement('canvas'),w=Math.ceil(W/3),h=Math.ceil(H/3);c2.width=w;c2.height=h;const g=c2.getContext('2d');
    for(let i=0;i<7;i++){const x=Math.random()*w,y=Math.random()*h,rr=(.25+Math.random()*.45)*Math.max(w,h),cc=COLS[i%3],gr=g.createRadialGradient(x,y,0,x,y,rr);
      gr.addColorStop(0,`rgba(${cc},${(.10+Math.random()*.08).toFixed(2)})`);gr.addColorStop(.5,`rgba(${cc},.04)`);gr.addColorStop(1,`rgba(${cc},0)`);g.fillStyle=gr;g.fillRect(0,0,w,h)}
    const id=g.getImageData(0,0,w,h),d=id.data;for(let y=0;y<h;y++)for(let x=0;x<w;x++){const n=fbm(x/90,y/90,5),k=Math.max(0,n-.42)*1.9,o=(y*w+x)*4;d[o+3]=Math.min(255,d[o+3]*(.35+k*1.6))}
    g.putImageData(id,0,0);return c2}
  function planetRender(dt){if(!JS.length)jInit();if(!NEB)NEB=nebula();
    const F=W*.62,v=.0024*(1+jboost*12)*dt;jboost*=Math.pow(.965,dt);
    ox+=((m.in?W/2-(m.x-W/2)*.18:W/2)-ox)*.035*dt;oy+=((m.in?H/2-(m.y-H/2)*.18:H/2)-oy)*.035*dt;
    cx.globalAlpha=.9;cx.drawImage(NEB,(ox-W/2)*.15-W*.05,(oy-H/2)*.15-H*.05,W*1.1,H*1.1);cx.globalAlpha=1;
    cx.lineCap='round';
    for(const s of JS){s.pz=s.z;s.z-=v;if(s.z<.02){Object.assign(s,jstar(false));s.pz=s.z;continue}
      const x=ox+s.x/s.z*F,y=oy+s.y/s.z*F;if(x<-20||x>W+20||y<-20||y>H+20){if(s.z<.5){Object.assign(s,jstar(false));s.pz=s.z}continue}
      const px=ox+s.x/s.pz*F,py=oy+s.y/s.pz*F,f=Math.min(1,.28+(1-s.z)*1.1),w=.5+f*1.7;
      cx.strokeStyle=s.t?`rgba(255,226,190,${(f*.95).toFixed(2)})`:`rgba(215,228,255,${(f*.9).toFixed(2)})`;cx.lineWidth=w;cx.beginPath();cx.moveTo(px,py);cx.lineTo(x,y);cx.stroke()}
    JP.sort((a,b)=>b.z-a.z);
    for(const p of JP){p.z-=v*.55;if(!p.sp)continue;const sr=p.r/p.z*F,x=ox+p.x/p.z*F,y=oy+p.y/p.z*F,size=sr/p.sp.br;
      if(x+size<-50||x-size>W+50||y+size<-50||y-size>H+50){p.gone=p.z<.6;continue}
      cx.globalAlpha=Math.min(1,(1.75-p.z)*3);cx.drawImage(p.sp.img,x-size/2,y-size/2,size,size);cx.globalAlpha=1}
    JP=JP.filter(p=>!p.gone&&p.z>p.r*1.1);
    jnext-=dt*(1+jboost*6);if(jnext<=0&&JP.length<3){spawnPlanet();jnext=260+Math.random()*380}
    const vg=cx.createRadialGradient(W/2,H/2,Math.min(W,H)*.35,W/2,H/2,Math.max(W,H)*.75);vg.addColorStop(0,'rgba(0,0,0,0)');vg.addColorStop(1,'rgba(0,0,0,.45)');cx.fillStyle=vg;cx.fillRect(0,0,W,H);
    comets(dt)}
  function step(dt){
    if(mode==='network')netStep(dt);else if(mode==='stars')starStep(dt);else if(mode==='bubbles')bubStep(dt);
    else if(mode==='aurora')wt+=.01*dt;else if(mode==='fireflies')flyStep(dt);else if(mode==='flow'){wt+=.01*dt;flowStep(dt)}else if(mode==='galaxy'){wt+=.004*dt;galStep(dt)}else if(mode==='solar'||mode==='planet'){wt+=.01*dt;FDT=dt}
    tick++;for(const r of R){r.rad+=6*dt;r.a*=Math.pow(.955,dt)}R=R.filter(r=>r.a>.02)}
  function render(){if(mode==='flow')return flowRender();cx.clearRect(0,0,W,H);
    if(mode==='network')netRender();else if(mode==='stars')starRender();else if(mode==='bubbles')bubRender();else if(mode==='aurora')auroraRender();else if(mode==='fireflies')flyRender();else if(mode==='solar')solarRender(FDT);else if(mode==='planet')planetRender(FDT);else galRender();
    if(mode!=='aurora')for(const r of R){cx.strokeStyle=`rgba(${COLS[0]},${(r.a*.5).toFixed(3)})`;cx.lineWidth=1.5;cx.beginPath();cx.arc(r.x,r.y,r.rad,0,6.283);cx.stroke()}}
  function draw(t,once){
    if(!on||document.hidden){raf=0;return}
    const dt=Math.min(3,(t-(last||t))/16.67)||1;last=t;
    idle=m.in||R.length?0:idle+dt;odd=!odd;
    if(!(idle>300&&odd)){                                       // after ~5 s without the mouse: every other frame
      if(!reduce)step(odd&&idle>300?dt*2:dt);
      m.x+=(m.tx-m.x)*.18;m.y+=(m.ty-m.y)*.18;
      bg.style.setProperty('--mx',m.x.toFixed(1)+'px');bg.style.setProperty('--my',m.y.toFixed(1)+'px');
      render()}
    raf=(reduce||once)?0:requestAnimationFrame(draw)}
  function kick(){if(on&&!raf&&!reduce&&!document.hidden){last=0;raf=requestAnimationFrame(draw)}}
  function move(x,y){if(!m.in&&m.x<-900){m.x=x;m.y=y}m.tx=x;m.ty=y;m.in=true;bg.style.setProperty('--mo','1');kick();if(reduce)draw(performance.now(),true)}
  function leave(){m.in=false;bg.style.setProperty('--mo','0')}
  function click(x,y){if(!on||reduce)return;R.push({x,y,rad:4,a:1});if(R.length>4)R.shift();
    if(mode==='stars')warp=1;
    if(mode==='galaxy'||mode==='solar')spin=1;
    if(mode==='solar')comet(x,y,Math.atan2(H/2-y,W/2-x)+(Math.random()-.5)*.6);
    if(mode==='planet')jboost=1;
    if(mode==='flow')for(const p of FL.slice(0,60)){Object.assign(p,flp(x+(Math.random()-.5)*30,y+(Math.random()-.5)*30));p.px=p.x;p.py=p.y}
    if(mode==='bubbles')for(let i=0;i<6&&BB.length<120;i++){const b=bub(false,x,y),a=Math.random()*6.283;b.r=3+Math.random()*7;b.vx=Math.cos(a)*3;b.vy=Math.sin(a)*3;b.pop=1;BB.push(b)}
    kick()}
  function setMode(v){if(!MODES.includes(v))return;const hd=(v==='planet')!==(mode==='planet');mode=v;cx.clearRect(0,0,W,H);try{localStorage.setItem('dynakube.fxs',v)}catch(_){}if(on){if(hd)size();else init();if(!raf)draw(performance.now(),true)}}
  function set(v){on=v;document.body.classList.toggle('nofx',!on);try{localStorage.setItem('dynakube.fx',on?'1':'0')}catch(_){}
    if(on){size();kick()}else{cancelAnimationFrame(raf);raf=0}}
  if(!cx)return {move(){},leave(){},click(){},recolor(){},set(){},setMode(){},modes:MODES};
  addEventListener('resize',()=>on&&size());
  addEventListener('mousemove',e=>move(e.clientX,e.clientY),{passive:true});
  document.addEventListener('mouseleave',leave);
  addEventListener('pointerdown',e=>click(e.clientX,e.clientY),{passive:true});
  document.addEventListener('visibilitychange',kick);
  set(on);recolor();
  return {move,leave,click,recolor,set,setMode,modes:MODES,get on(){return on},get mode(){return mode}}})();
window.FX=FX;
if(EMBED){   // a server tab: hand the mouse to the main window's background
  const at=e=>{const r=frameElement.getBoundingClientRect();return [e.clientX+r.left,e.clientY+r.top]};
  addEventListener('mousemove',e=>{try{parent.FX&&parent.FX.move(...at(e))}catch(_){}},{passive:true});
  addEventListener('pointerdown',e=>{try{parent.FX&&parent.FX.click(...at(e))}catch(_){}},{passive:true});
  document.addEventListener('mouseleave',()=>{try{parent.FX&&parent.FX.leave()}catch(_){}})}

