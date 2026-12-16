import {ChatWorkbench,node} from './workbench.js';
const $=s=>document.querySelector(s),status=$('#status');
async function api(path,data){const r=await fetch(path,data===undefined?{cache:'no-store'}:{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(data)});const x=await r.json();if(!r.ok)throw Error(x.error||'Local request failed. Try again.');return x;}
const widget=new ChatWorkbench($('#results'),{context:r=>api('/api/context',{piece:r.piece,chat:r.chat,file:r.file,index_mode:r.index_mode}),continueChat:async r=>{const x=await api('/api/resume',{chat:r.chat,file:r.file,piece:r.piece,index_mode:r.index_mode});await navigator.clipboard.writeText(x.command);}});
let searched=false,hidden=false,ready=false,busy=false,generation=-1,lastResultMode=null,lastState={};try{hidden=localStorage.getItem('find-that-chat.demo-hidden')==='1';}catch{}
function showDemo(show){$('#how-panel').hidden=!show;$('#how-link').setAttribute('aria-expanded',String(show));if(show&&!$('#how-demo').src)$('#how-demo').src='/how-it-works';}
showDemo(!hidden);$('#hide-demo').onclick=()=>{showDemo(false);try{localStorage.setItem('find-that-chat.demo-hidden','1');}catch{}};$('#how-link').onclick=()=>{const show=$('#how-panel').hidden;showDemo(show);try{localStorage.setItem('find-that-chat.demo-hidden',show?'0':'1');}catch{}};
function enable(value){ready=value;$('#search .search-submit').disabled=!value||busy;$('#query').disabled=!value;}
async function meta(){const selected=$('#project').value;const x=await api('/api/meta');$('#project').replaceChildren(node('option','All projects'));$('#project').firstChild.value='';for(const p of x.projects){const o=node('option',p.split('/').filter(Boolean).pop()||'Project unavailable');o.value=p;$('#project').append(o);}if([...$('#project').options].some(o=>o.value===selected))$('#project').value=selected;}
function plural(n,word){return `${n.toLocaleString()} ${word}${n===1?'':'s'}`;}
function estimate(seconds){return seconds==null?'Measuring speed on this laptop…':seconds<60?`About ${plural(Math.max(1,Math.ceil(seconds)),'second')}`:`About ${plural(Math.ceil(seconds/60),'minute')}`;}
async function poll(){try{
 const s=await api('/api/status');lastState=s;modelStatus(s);if(searched&&!busy&&s.mode&&lastResultMode!==s.mode)$('#search').requestSubmit();const scanning=['indexing','pausing','paused'].includes(s.state);
 $('#progress').hidden=s.state==='ready';$('#progress-bar').hidden=s.state==='error';
 $('#scan-summary').textContent=s.state==='ready'?s.label||'Search ready.':`${(s.chat_count||0).toLocaleString()} chats found. ${s.eta_seconds!=null?estimate(s.eta_seconds)+' remaining.':'Measuring speed on this laptop…'}`;
 $('#older').hidden=!!s.older_enabled||!s.older_count||!['ready','indexing','pausing','paused'].includes(s.state);
 $('#older-estimate').textContent=$('#older').hidden?'':`${plural(s.older_count,'older chat')} · ${estimate(s.older_eta_seconds)}`;
 $('#pause-scan').hidden=!scanning;$('#pause-scan').textContent=s.state==='paused'?'Resume scan':s.state==='pausing'?'Pausing…':'Pause scan';$('#pause-scan').disabled=s.state==='pausing';$('#pause-scan').dataset.paused=String(s.state==='paused');
 if(s.state==='error'){$('#progress-title').textContent='Setup or scan stopped';$('#progress-label').textContent=s.label||'The local index could not finish. Check free space and the model cache, then run uvx --python 3.12 --from git+https://github.com/fuellabs-ai/find-that-chat@v0.1.0 find-that-chat again.';enable(!!s.searchable);}
 else {
 enable(s.state==='ready'||!!s.searchable);
 $('#progress-title').textContent=s.state==='downloading'?'Downloading the search model':s.state==='paused'?'Scan paused':s.searchable?'Search is ready. Chats are still being added.':'Building your local index';
 $('#progress-label').textContent=s.label||'Checking source files…';
 const bar=$('#progress-bar');if(s.total>0){bar.max=s.total;bar.value=s.done||0;}else bar.removeAttribute('value');
 if(s.state!=='ready')showDemo(false);
 if(s.state==='ready'||s.searchable&&s.published_vectors!==generation){await meta();generation=s.published_vectors;}
 }
 setTimeout(poll,700);
 }catch{enable(false);status.textContent='The local server is unavailable. Run uvx --python 3.12 --from git+https://github.com/fuellabs-ai/find-that-chat@v0.1.0 find-that-chat, then reload this page.';}}
$('#older').onclick=async()=>{try{await api('/api/older',{});$('#older').hidden=true;}catch(e){status.textContent=e.message;}};
$('#pause-scan').onclick=async()=>{try{await api($('#pause-scan').dataset.paused==='true'?'/api/resume-scan':'/api/pause',{});}catch(e){status.textContent=e.message;}};

poll();
$('#search').onsubmit=async e=>{e.preventDefault();if(!ready||busy)return;busy=true;enable(true);searched=true;showDemo(false);status.textContent='Searching on this computer…';$('#count').textContent='';try{const filters=Object.fromEntries(['app','project','after','before'].map(k=>[k,$('#'+k).value]));const x=await api('/api/search',{query:$('#query').value,filters});widget.render(x.chats);lastResultMode=x.mode||lastState.mode;modelStatus(lastState);$('#results').hidden=!x.chats.length;$('#empty').hidden=!!x.chats.length;$('#count').textContent=x.chats.length?`${x.chats.length} possible conversations`:'';status.textContent='';}catch{status.textContent='Search could not finish. Check the local server and try again.';}finally{busy=false;enable(true);}};
$('#reset-filters').onclick=()=>{for(const k of ['app','project','after','before'])$('#'+k).value='';$('#search').requestSubmit();};
$('#delete').onclick=async()=>{if(!confirm('Delete only ~/.find-that-chat/, including test progress? Original chat files stay in place.'))return;try{await api('/api/delete',{confirm:'delete my index'});document.querySelector('main').replaceChildren(node('h1','Index deleted'),node('p','The local server has stopped. Original chat files were not changed.'));}catch{status.textContent='Could not delete the index. Run uvx --python 3.12 --from git+https://github.com/fuellabs-ai/find-that-chat@v0.1.0 find-that-chat and try again.';}};
document.addEventListener('keydown',e=>{const editing=e.target.matches('input,textarea,select');if(e.key==='/'&&!editing){e.preventDefault();$('#query').focus();$('#query').select();}else if(e.key==='Escape'&&widget.opened){e.preventDefault();widget.back();}else if((!editing||e.target.id==='query'&&(e.key==='ArrowDown'||e.key==='ArrowUp'))&&searched&&!$('#results').hidden){if(e.key==='ArrowDown'||e.key==='ArrowUp'){e.preventDefault();widget.move(e.key==='ArrowDown'?1:-1);}else if(e.key==='Enter'&&!e.target.matches('button,summary,a')){e.preventDefault();widget.open(widget.active,true);}}});

function modelStatus(s){
 const state=s.model_state||'off',active=['checking','downloading','scanning','cancelling','removing'].includes(state),retry=['cancelled','error'].includes(state);
 const displayed=searched&&lastResultMode?lastResultMode:s.mode;
 $('#search-mode').textContent=displayed==='embed'?'Powered by HobbyLM-Embed (140M)':'Keyword search. Finds exact words only.';
 $('#model-explanation').textContent=`Downloads HobbyLM-Embed once (${s.model_mb||145} MB). Runs on your laptop. Your chats stay here.`;
 const available=!!s.meaning_available;
 $('#ranking-mode').hidden=!available;
 $('#by-meaning').setAttribute('aria-pressed',String(s.mode==='embed'));$('#exact-words').setAttribute('aria-pressed',String(s.mode==='keyword'));
 $('.meaning-choice').hidden=active||retry||available;
 $('.meaning-controls').hidden=available&&!active&&!retry;
 $('#model-progress').hidden=!(active||retry);$('#model-label').textContent=s.model_label||'';
 $('#model-bar').hidden=!active;const bar=$('#model-bar');if(s.model_total>0){bar.max=s.model_total;bar.value=s.model_done||0;}else bar.removeAttribute('value');
 $('#cancel-model').hidden=!active;$('#cancel-model').disabled=['cancelling','removing'].includes(state);
 $('#resume-model').hidden=!retry;$('#remove-model').disabled=state==='off';
}
for(const [id,path] of [['enable-model','enable'],['resume-model','enable'],['cancel-model','cancel'],['remove-model','remove']]){
 $('#'+id).onclick=async()=>{try{await api('/api/model/'+path,{});}catch(e){status.textContent=e.message;}};
}

for(const [id,mode] of [['by-meaning','embed'],['exact-words','keyword']]){
 $('#'+id).onclick=async()=>{try{const x=await api('/api/mode',{mode});if(!x.accepted)return;lastState={...lastState,mode:x.mode};modelStatus(lastState);if(searched)$('#search').requestSubmit();}catch(e){status.textContent=e.message;}};
}
