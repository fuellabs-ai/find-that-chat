// Original CC0 fern texture, reconstructed as a botanical silhouette, not tiles.
const source=new URL('./assets/fern.jpg',import.meta.url);
let picture;
const load=()=>picture||(picture=new Promise(resolve=>{const img=new Image();img.onload=()=>resolve(img);img.onerror=()=>resolve(null);img.src=source.href;}));
let seed=148;
const random=()=>{seed=(seed*1664525+1013904223)>>>0;return seed/4294967296;};
const fronds=[{x:585,y:35,bend:30,n:9,span:192},{x:160,y:155,bend:-28,n:6,span:130},{x:850,y:165,bend:24,n:6,span:128}];
const center=(f,t)=>({x:480+(f.x-480)*t+f.bend*Math.sin(t*Math.PI),y:510+(f.y-510)*t});
const fragments=[];
for(const [branch,f] of fronds.entries()){
 const length=Math.hypot(f.x-480,f.y-510),ax=(f.x-480)/length,ay=(f.y-510)/length;
 for(let j=0;j<f.n;j++){
  const t=.12+j*.79/(f.n-1),c=center(f,t),span=Math.sin(t*Math.PI)**.72*f.span*(.9+random()*.1);
  for(const side of [-1,1]){
   const dx=-ay*side*span+ax*34,dy=ax*side*span+ay*34;
   for(const piece of (branch===0?[0,1]:[0])){
    const u=branch===0?(piece?.82:.31):.54;
    const w=branch===0?(piece?span*.37+9:Math.abs(dx)*.9+15):Math.abs(dx)*.8+17;
    const h=branch===0?(piece?9+random()*12:25+random()*12):Math.abs(dy)*.3+13+random()*7;
    fragments.push({x:c.x+dx*u-w/2+(random()-.5)*7,y:c.y+dy*u-h/2+(random()-.5)*7,w,h,branch,t});
   }
  }
 }
}
// Smaller detached edge fragments let the silhouette dissolve into page space.
for(let i=0;i<12;i++){
 const f=fronds[0],t=.2+i*.065,c=center(f,t),side=i%2?1:-1,spread=Math.sin(t*Math.PI)**.72*f.span;
 fragments.push({x:c.x+side*(spread+10+random()*24),y:c.y-30+random()*20,w:5+random()*14,h:4+random()*9,branch:0,t});
}
fragments.forEach((p,i)=>p.number=i+1);
fragments.sort((a,b)=>b.y-a.y);
export function nature(host,{scan=false}={}){
 const canvas=document.createElement('canvas');canvas.width=960;canvas.height=540;
 canvas.setAttribute('role','img');canvas.setAttribute('aria-label','A fern silhouette assembled from 72 uneven rectangular fragments, with scattered fictional words and passage numbers.');host.append(canvas);
 host.dataset.fragmentCount=String(fragments.length);
 const context=canvas.getContext('2d');let image,done=0,total=0,revealed=scan?0:fragments.length,frame=0;
 function draw(){
  frame=0;if(!context)return;context.clearRect(0,0,960,540);let visible=0,labels=0;
  const shown=image?fragments.slice(0,revealed):[];
  // Only stems beneath saved fragments are drawn; zero saved is fully empty.
  context.strokeStyle='#648347';context.lineWidth=2;
  for(const [branch,f] of fronds.entries()){
   const tips=shown.filter(p=>p.branch===branch).map(p=>p.t);if(!tips.length)continue;
   context.beginPath();context.moveTo(480,510);
   for(let t=0;t<=Math.max(...tips);t+=.02){const p=center(f,t);context.lineTo(p.x,p.y);}context.stroke();
  }
  for(const p of shown){
   const sx=Math.max(0,Math.min(image.width-1,p.x/960*image.width)),sy=Math.max(0,Math.min(image.height-1,p.y/540*image.height));
   context.drawImage(image,sx,sy,Math.min(p.w/960*image.width,image.width-sx),Math.min(p.h/540*image.height,image.height-sy),p.x,p.y,p.w,p.h);visible++;
  }
  if(!scan&&image){
   const font=Math.max(22,10*960/Math.max(300,host.clientWidth));context.font=font+'px "Geist Mono",monospace';
   // Loose words have no label backgrounds or borders.
   context.fillStyle=getComputedStyle(host).getPropertyValue('--muted').trim()||'#59644f';
   for(const [x,y,text] of [[28,105,'cookie 08→'],[28,255,'focus 33→'],[52,442,'route 57→'],[740,75,'queue 21→'],[740,285,'printer 14→'],[720,480,'cache 72→']]){
    const width=context.measureText(text).width;
    if(fragments.some(p=>x<p.x+p.w+8&&x+width>p.x-8&&y>p.y-8&&y-font<p.y+p.h+8))continue;
    context.fillText(text,x,y);labels++;
   }
   context.fillStyle='#f3f4e9';
   const places=fragments.filter(p=>p.branch===0&&p.w>context.measureText('index 01→').width+14&&p.h>font+3).sort((a,b)=>b.w-a.w);
   for(const [i,p] of places.slice(0,2).entries()){context.fillText((i?'index ':'session ')+String(p.number).padStart(2,'0')+'→',p.x+6,p.y+p.h/2+font*.32,p.w-12);labels++;}
  }
  host.dataset.pieces=String(visible);host.dataset.done=String(done);host.dataset.total=String(total);host.dataset.labels=String(labels);
 }
 const schedule=()=>{if(!frame)frame=requestAnimationFrame(draw);};
 load().then(img=>{image=img;schedule();});document.fonts?.ready.then(schedule);
 new ResizeObserver(schedule).observe(host);
 const shell=host.closest('.workspace');if(shell)new MutationObserver(schedule).observe(shell,{attributes:true,attributeFilter:['data-theme']});
 matchMedia('(prefers-color-scheme: dark)').addEventListener('change',schedule);
 return {update(count,of){
  const next=Math.max(0,Number(count)||0),target=Math.max(0,Number(of)||0);
  // New saves reveal pieces. Revised estimates alone never reveal or erase any.
  if(next<done||next===0)revealed=0;
  if(next>done)revealed=Math.max(revealed,Math.min(fragments.length,Math.max(1,Math.floor(next/Math.max(next,target,1)*fragments.length))));
  if(next!==done||target!==total){done=next;total=target;schedule();}
 },draw};
}
