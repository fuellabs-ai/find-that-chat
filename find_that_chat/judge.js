'use strict';
const $=s=>document.querySelector(s), status=$('#status');
function node(tag,text,cls){const el=document.createElement(tag);if(text!==undefined)el.textContent=text;if(cls)el.className=cls;return el;}
let token;
async function api(path,data){if(!token)token=(await (await fetch('/api/session',{cache:'no-store'})).json()).token;const r=await fetch(path,data===undefined?{cache:'no-store'}:{method:'POST',headers:{'Content-Type':'application/json','X-FTC-Token':token},body:JSON.stringify(data)});const out=await r.json();if(!r.ok)throw Error(out.error||'Local request failed');return out;}
function failed(e){status.textContent=e.message;}
function labelDate(s){try{return new Intl.DateTimeFormat('en-GB',{day:'numeric',month:'short',year:'numeric',timeZone:'UTC'}).format(new Date(s));}catch{return 'Date unavailable';}}
function preview(text){const parts=text.split(/\n\nassistant:\s*/);text=(parts.length>1?parts.slice(1).join('\n\n'):text).replace(/^(?:user|assistant|error):\s*/,'');const marker=text.match(/##\s+My request:\s*/i);if(marker)text=text.slice(marker.index+marker[0].length);else if(/#\s+Context from my IDE setup:/i.test(text))return 'Editor context omitted.';return text.trim().split('\n').filter(x=>x.trim()).slice(0,3).join('\n');}
function renderChat(r,judge=false){const row=node('article',undefined,'result');
 const title=r.title||'Untitled chat';
 if(judge){const label=node('label',undefined,'choice'),check=node('input');check.type='checkbox';check.name='correct';check.value=r.id;check.addEventListener('change',()=>{if(check.checked)$('#none').checked=false;});label.append(check,node('span',title));row.append(label);}else{const h=node('h2',title);h.title=title;row.append(h);}
 row.append(node('p',`${r.app==='claude'?'Claude Code':'Codex'} · ${r.date_label||labelDate(r.date)} · ${r.project_label||'Project unavailable'}`, 'meta'));
 const asked=node('p',r.asked||'User request unavailable','request');row.append(node('p','You asked','eyebrow'),asked);
 row.append(node('p','Matching passage','eyebrow'));
 const matches=r.matches||[r];
 for(const m of matches.slice(0,1)){const excerpt=node('div',undefined,'excerpt');excerpt.append(node('mark',preview(m.text)));row.append(excerpt);}
 const actions=node('div',undefined,'actions'),open=node('button','Read this part','secondary');open.type='button';actions.append(open);
 const context=node('div',undefined,'context');context.hidden=true;open.setAttribute('aria-expanded','false');
 open.addEventListener('click',async()=>{try{if(!context.hasChildNodes()){for(const hit of matches){const out=await api('/api/context',{piece:hit.piece,chat:hit.chat,file:hit.file||r.file});for(const m of out.messages){const block=node('div',undefined,'message');block.append(node('strong',m.role==='user'?'You asked':m.role==='assistant'?'Assistant':'Tool error'),node(m.match?'mark':'span',m.text));context.append(block);}}}context.hidden=!context.hidden;open.setAttribute('aria-expanded',String(!context.hidden));open.textContent=context.hidden?'Read this part':'Hide this part';}catch(e){failed(e);}});
 const copy=node('button','Continue this chat','secondary'),copied=node('p','','copied');copied.setAttribute('role','status');copy.type='button';copy.addEventListener('click',async()=>{try{const x=await api('/api/resume',{chat:r.chat,file:r.file,piece:r.piece});await navigator.clipboard.writeText(x.command);copied.textContent='Copied. Paste it into Terminal.';}catch(e){failed(e);}});copy.disabled=!r.resume_available;if(copy.disabled)copy.title='A continue command is unavailable for this chat.';actions.append(copy);
 const details=node('details',undefined,'result-details');details.append(node('summary','Details'));for(const [label,value] of [['Chat name',title],['Project folder',r.display_project||r.project],['File',r.file],['Line',r.line],['Chat id',r.display_chat||r.chat],['Parent chat',r.parent]])if(value!==undefined&&value!=='')details.append(node('p',`${label}: ${value}`,'mono'));
 row.append(actions,copied,context,details);return row;
}
$('#delete')?.addEventListener('click',async()=>{if(!confirm('Delete only ~/.find-that-chat/, including test progress? Original chat files stay in place.'))return;try{await api('/api/delete',{confirm:'delete my index'});document.querySelector('main').replaceChildren(node('h1','Index deleted'),node('p','The local server has stopped. Original chat files were not changed.'));}catch(e){failed(e);}});
let demoHidden=false;try{demoHidden=localStorage.getItem('find-that-chat.demo-hidden')==='1';}catch{}
function showDemo(show){if(!$('#how-panel'))return;$('#how-panel').hidden=!show;$('#how-link').setAttribute('aria-expanded',String(show));if(show&&!$('#how-demo').getAttribute('src'))$('#how-demo').src='/how-it-works';}
if($('#how-link')){$('#how-link').addEventListener('click',()=>{const show=$('#how-panel').hidden;showDemo(show);try{localStorage.setItem('find-that-chat.demo-hidden',show?'0':'1');}catch{}});$('#hide-demo').addEventListener('click',()=>{showDemo(false);try{localStorage.setItem('find-that-chat.demo-hidden','1');}catch{}});showDemo(!demoHidden);}
if($('#search')){
 api('/api/meta').then(x=>{for(const p of x.projects){const o=node('option',p.split('/').filter(Boolean).pop()||'Project unavailable');o.value=p;$('#project').append(o);}}).catch(failed);
 $('#search').addEventListener('submit',async e=>{e.preventDefault();showDemo(false);const b=e.submitter;b.disabled=true;status.textContent='Searching locally…';try{const filters=Object.fromEntries(['app','project','after','before'].map(k=>[k,$('#'+k).value]));const x=await api('/api/search',{query:$('#query').value,filters});$('#results').replaceChildren(...x.chats.map(r=>renderChat(r)));status.textContent=`${x.chats.length} chats · ${x.milliseconds} ms`;}catch(e){failed(e);}finally{b.disabled=false;}});
}
let current;
async function loadTest(){const s=await api('/api/test');current=s;$('#setup').hidden=s.locked;$('#judging').hidden=!s.locked||s.complete;$('#complete').hidden=!s.complete;if(!s.locked)return;if(s.complete){const r=s.results,t=node('table');const header=node('tr');for(const x of ['Method','Right chat first','Right chat in top 5'])header.append(node('th',x));t.append(header);for(const [label,m] of [['HobbyLM-Embed','embed'],['BM25 keyword','bm25']]){const tr=node('tr');for(const x of [label,`${r[m+'_top1']} / 30`,`${r[m+'_top5']} / 30`])tr.append(node('td',x));t.append(tr);}$('#numbers').replaceChildren(t);$('#verdict').textContent=r.embed_top5<r.bm25_top5?'Keyword search wins. The pass mark was not met.':r.embed_top5===r.bm25_top5?'Keyword search ties Embed. The pass mark was not met.':r.pass?'Embed passed: at least 23 of 30 in the top 5, and more than keyword search.':'Embed found more than keyword search, but did not reach 23 of 30. The pass mark was not met.';return;}
 $('#step').textContent=`2. Judge question ${s.index+1} of 30`;$('#question').textContent=s.question;$('#fingerprint').textContent=`Questions + code + index: ${s.hash}\nCode: ${s.version}`;$('#results').replaceChildren(...s.chats.map(r=>renderChat(r,true)));$('#none').checked=false;status.textContent=`${s.index} answers saved`;
}
if($('#lock')){
 $('#questions').addEventListener('input',()=>{$('#count').textContent=`${$('#questions').value.split('\n').filter(x=>x.trim()).length} / 30`;});
 $('#lock').addEventListener('submit',async e=>{e.preventDefault();const b=e.submitter;b.disabled=true;status.textContent='Locking questions, then preparing the first pool…';try{await api('/api/test/lock',{questions:$('#questions').value.split('\n').map(x=>x.trim()).filter(Boolean)});$('#questions').value='';await loadTest();}catch(e){failed(e);}finally{b.disabled=false;}});
 $('#none').addEventListener('change',()=>{if($('#none').checked)for(const c of document.querySelectorAll('[name=correct]'))c.checked=false;});
 $('#answer').addEventListener('submit',async e=>{e.preventDefault();const correct=[...document.querySelectorAll('[name=correct]:checked')].map(c=>c.value),none=$('#none').checked;if(!correct.length&&!none){status.textContent='Tick every correct chat, or none of these.';return;}const b=e.submitter;b.disabled=true;try{await api('/api/test/answer',{index:current.index,correct,none});await loadTest();window.scrollTo(0,0);}catch(e){failed(e);}finally{b.disabled=false;}});
 loadTest().catch(failed);
}
