import {mountWorkspace} from '/embedtools/find-that-chat/workspace.js';
let corpus;
const check=(r,f)=>!Object.entries(f||{}).some(([k,v])=>v&&(k==='after'?r.date<v:k==='before'?r.date>v:r[k]!==v));
const adapter={
 async recent({filters}){return {chats:corpus.chats.filter(r=>check(r,filters)).slice(0,7),mode:'keyword'};},
 async search({query,by,filters},signal){
  const candidates=corpus.chats.map((r,i)=>({r,i})).filter(({r})=>check(r,filters));let ranked;
  if(by==='words'){const words=[...new Set(query.toLowerCase().match(/\w+/g)||[])];ranked=candidates.map(x=>({...x,score:words.reduce((s,w)=>s+(x.r.text.toLowerCase().includes(w)?1:0),0)})).filter(x=>x.score).sort((a,b)=>b.score-a.score||a.i-b.i);}
  else{const response=await fetch('/embedtools/api/embed',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({texts:[query],kind:'query'}),signal});if(!response.ok)throw Error('The sample server is unavailable. Exact-word results are still available.');const vector=(await response.json()).vectors?.[0];if(!vector||vector.length!==512)throw Error('The sample server returned an invalid result.');ranked=candidates.map(x=>({...x,score:corpus.vectors[x.i].reduce((s,v,j)=>s+v*vector[j],0)})).sort((a,b)=>b.score-a.score||a.i-b.i);}
  return {chats:ranked.slice(0,5).map(x=>x.r),mode:by==='words'?'keyword':'embed'};
 },
 async conversation(row){return {messages:row.messages.map((m,seq)=>({...m,seq})),before:null,after:null};},
 async resume(row){return {command:'# Made-up example only: '+(row.app==='claude'?'claude --resume example-chat':'codex resume example-chat')};},
 async action(){return {accepted:false,note:'Install ftc on your computer to change local settings.'};}
};
const response=await fetch('/embedtools/find-that-chat/sample.json');corpus=await response.json();
const app=mountWorkspace(document.querySelector('#workspace-root'),adapter,{sample:true});window.sampleDemo=app;
app.status({meaning_available:true,model_saved:true,model_state:'ready'});app.meta({projects:[...new Set(corpus.chats.map(r=>r.project))]});
const initial='why were users getting logged out?';
// Wait for actual meaning results. A slow request must not be cancelled by
// opening the word-search result first. User input always takes control.
const preview=new MutationObserver(()=>{
 if(app.query!==initial||app.opened){preview.disconnect();return;}
 const meaning=document.querySelector('#search-mode').textContent==='Search by meaning';
 const failed=!!document.querySelector('#status').textContent;
 if(meaning||failed){preview.disconnect();if(app.rows.length)app.open(0);}
});
preview.observe(document.querySelector('#workspace-root'),{childList:true,subtree:true,characterData:true});
document.querySelector('#query').addEventListener('input',()=>preview.disconnect(),{once:true});
document.querySelector('#query').value=initial;await app.search();
