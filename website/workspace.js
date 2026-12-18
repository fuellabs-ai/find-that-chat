import {nature} from './nature.js';
// Installed app and public sample share this exact component. Content is text.
export const node=(tag,text,cls)=>{const el=document.createElement(tag);if(text!==undefined)el.textContent=text;if(cls)el.className=cls;return el;};
const appName=chat=>chat.app==='claude'?'Claude Code':'Codex';
const speaker=(chat,row)=>row.role==='user'?'You':row.role==='error'?'Tool error':chat.app==='claude'?'Claude':'Codex';
const projectPath=chat=>chat.display_project??chat.project??'';
const dateFormat=new Intl.DateTimeFormat('en-GB',{day:'numeric',month:'short',year:'numeric'});
const timeFormat=new Intl.DateTimeFormat('en-GB',{hour:'2-digit',minute:'2-digit'});
function timestamp(value){
 if(!value || !/^\d{4}-\d\d-\d\d(?:[T ]|$)/.test(value))return '';
 const dayOnly=value.length===10,date=new Date(dayOnly?value+'T00:00:00':value);
 if(!Number.isFinite(date.valueOf()))return '';
 return dateFormat.format(date)+(dayOnly?'':' · '+timeFormat.format(date));
}

// Keep short labels unless another project shares that folder name.
function folderLabels(paths){
 const parts=new Map(),counts=new Map();
 for(const path of new Set(paths)){
  if(!path)continue;
  const names=path.split('/').filter(Boolean);
  const choices=names.map((_,i)=>names.slice(-i-1).join('/'));
  parts.set(path,choices);
  for(const name of choices)counts.set(name,(counts.get(name)||0)+1);
 }
 return new Map([...parts].map(([path,choices])=>[path,choices.find(name=>counts.get(name)===1)||path]));
}

// Treat the transcript as quoted text even when a chat contains HTML, links or code fences.
function mdLabel(text){
 return text.replace(/\s+/g,' ').replace(/[\\\x60*_[\]<>#!&~|]/g,'\\$&');
}
function mdTurn(chat,row,text){
 const date=timestamp(row.date);
 let fence='~~~';
 for(const match of text.matchAll(/~{3,}/g))if(match[0].length>=fence.length)fence=match[0]+'~';
 return '## '+speaker(chat,row)+(date?' · '+date:'')+'\n\n'+fence+'text\n'+text+'\n'+fence+'\n\n';
}
// The server uses SQLite substr(), which counts Unicode code points, not UTF-16 units.
function nextOffset(chunk){return (chunk.text_offset||0)+Array.from(chunk.text).length;}

export function mountWorkspace(root,adapter,{sample=false}={}){
 const template=document.createElement('template');
 // Constant application chrome only. Untrusted values never enter HTML strings.
 template.innerHTML=`<div class="workspace">
  <header class="app-header"><a class="app-name" href="#">find-that-chat<span>by Fuel Labs</span></a>
  <button id="settings-toggle" type="button" aria-haspopup="dialog"><svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="m10 2-.6 2.3-2.1 1.2L5 5l-2 3.5 1.6 1.8v3.4L3 15.5 5 19l2.3-.5 2.1 1.2L10 22h4l.6-2.3 2.1-1.2 2.3.5 2-3.5-1.6-1.8v-3.4L21 8.5 19 5l-2.3.5-2.1-1.2L14 2Z"/><circle cx="12" cy="12" r="3.4"/></svg>Settings</button></header>
  <main class="app-main"><div class="search-home"><h1>Find that chat.</h1>
  <form id="search" role="search"><label class="sr-only" for="query">Find a Claude Code or Codex conversation</label><div class="query-box"><svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.6" aria-hidden="true"><circle cx="10.5" cy="10.5" r="6.5"/><path d="m16 16 4.5 4.5"/></svg><input id="query" type="search" placeholder="what were we doing about the zebra printer?" maxlength="2000" autocomplete="off" autofocus>
  <button class="search-submit" aria-label="Search conversations">Search<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M4 12h16m-7-7 7 7-7 7"/></svg></button></div></form>
  <div class="search-caption"><span id="search-mode">Exact-word search</span><button id="enable-model" class="quiet" type="button">Search by meaning · download 145 MB</button></div><div id="status" class="status-line" role="status" aria-live="polite"></div></div>
  <section class="library" aria-label="Conversations"><div class="library-toolbar"><h2 id="list-title">Recent chats</h2><div class="library-tools"><label class="sr-only" for="project">Project</label><select id="project"><option value="">All projects</option></select>
  <button id="filters-toggle" type="button" aria-expanded="false" aria-controls="filters"><svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M3 7h3m5 0h10M3 17h10m5 0h3"/><circle cx="8.5" cy="7" r="2.5"/><circle cx="15.5" cy="17" r="2.5"/></svg>Filters</button></div></div>
  <div id="filters" class="filters" hidden><label>App<select id="app"><option value="">All apps</option><option value="claude">Claude Code</option><option value="codex">Codex</option></select></label><label>From<input id="after" type="date"></label><label>Through<input id="before" type="date"></label><button id="reset-filters" type="button">Clear filters</button></div>
  <div class="reading-layout"><div class="result-column"><div id="results" role="list" aria-label="Conversation results"></div><div id="empty" class="empty-state" hidden><h3>No conversations found</h3><p>Try different words or clear the filters.</p></div></div>
  <section id="reader" class="reader" aria-label="Read conversation" hidden><header class="reader-header">
  <button id="back" class="quiet" type="button"><svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M20 12H4m7-7-7 7 7 7"/></svg>Back to results</button>
  <h2 id="reader-title"></h2><p id="reader-meta"></p>
  <div class="reader-actions">
   <button id="continue" class="continue" type="button" disabled><svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="m5 6 6 6-6 6m9 0h5"/></svg>Copy resume command</button>
   <button id="download-md" type="button" title="Save this chat’s indexed messages as Markdown"><svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M12 3v12m-5-5 5 5 5-5M4 16v4h16v-4"/></svg>Download .md</button>
  </div>
  <p id="copy-note" role="status" aria-live="polite"></p></header><div id="conversation" class="conversation" tabindex="0" aria-label="Original conversation"></div></section></div></section></main>
  <footer class="app-footer"><span id="scan-summary" role="status">Your chats stay on this laptop.</span><span class="key-help"><kbd>/</kbd> search <kbd>↑</kbd><kbd>↓</kbd> move <kbd>Enter</kbd> read <kbd>Esc</kbd> back</span></footer>
  <dialog id="settings" aria-labelledby="settings-title"><div class="settings-top"><h2 id="settings-title">Settings</h2><button id="settings-close" type="button">Close</button></div><label class="setting-row">Appearance<select id="theme"><option value="system">System</option><option value="light">Light</option><option value="dark">Dark</option></select></label><div class="setting-block"><h3>Search by meaning</h3><p id="model-label">Optional model. Everything runs on your laptop.</p><progress id="model-bar" aria-label="Model download or scan progress" hidden></progress><div class="setting-actions"><button id="scan-model" type="button">Start meaning scan</button><button id="cancel-model" type="button">Pause scan</button><button id="resume-model" type="button">Resume scan</button><button id="remove-model" type="button">Remove model</button></div></div><div class="setting-block"><h3>History</h3><p>The last 30 days are included by default.</p><button id="older" type="button">Add older chats</button><p id="older-estimate"></p></div><div class="setting-block"><h3>Local index</h3><p>Common secret formats are masked. Original chat files are read-only.</p><button id="delete" type="button">Delete index</button></div><nav class="settings-links" aria-label="More about find-that-chat"><a href="/how-it-works" target="_blank" rel="noopener">How it works</a><a href="/test" target="_blank" rel="noopener">Compare search methods</a></nav></dialog></div>`;
 root.replaceChildren(template.content.cloneNode(true));
 const $=s=>root.querySelector(s),shell=$('.workspace'),input=$('#query'),results=$('#results'),reader=$('#reader');
 const home=$('.search-home'),header=$('.app-header'),main=$('.app-main'),toolbar=$('.library-toolbar'),backButton=$('#back');
 const heading=node('div',undefined,'reader-heading');heading.append($('#reader-title'),$('#reader-meta'));
 backButton.after(heading);
 const clear=node('button',undefined,'clear-query');clear.type='button';clear.id='clear-query';clear.setAttribute('aria-label','Clear search');clear.hidden=true;
 clear.innerHTML='<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.6" aria-hidden="true"><path d="m7 7 10 10M17 7 7 17"/></svg>';
 $('.search-submit').before(clear);
 const filterPanel=$('#filters'),projectLabel=node('label','Project');projectLabel.append($('#project'));filterPanel.prepend(projectLabel);$('.library-tools label[for=project]').remove();
 const methodLabel=node('label','Search by'),method=node('select');method.id='method';method.append(new Option('Automatic','auto'),new Option('Exact words','words'),new Option('Meaning','meaning'));methodLabel.append(method);filterPanel.append(methodLabel);
 const firstNature=node('figure',undefined,'app-nature nature-art');firstNature.hidden=true;home.prepend(firstNature);nature(firstNature);
 const scanNature=node('figure',undefined,'scan-nature nature-art');scanNature.hidden=true;const scanCaption=node('figcaption');scanNature.append(scanCaption);home.append(scanNature);const progressNature=nature(scanNature,{scan:true});
 function syncNature(){const empty=!input.value.trim()&&!rows.length&&!opened,scanning=state.model_state==='scanning';shell.classList.toggle('is-empty',empty);firstNature.hidden=!empty||scanning;scanNature.hidden=!scanning||!!input.value.trim()||!!opened;}
 function excerpt(text){
  const terms=[...new Set((input.value.toLowerCase().match(/[\p{L}\p{N}_]+/gu)||[]).filter(w=>w.length>1))].slice(0,30);
  const lines=String(text||'').split('\n').map(x=>x.replace(/^(user|assistant):\s*/i,'')).filter(Boolean);
  const line=lines.reduce((best,x)=>terms.filter(w=>x.toLowerCase().includes(w)).length>terms.filter(w=>best.toLowerCase().includes(w)).length?x:best,lines[0]||'');
  const positions=terms.map(w=>line.toLowerCase().indexOf(w)).filter(i=>i>=0),start=positions.length?Math.max(0,Math.min(...positions)-48):0;
  const visible=(start?'…':'')+line.slice(start,start+220)+(line.length>start+220?'…':'');
  const fragment=document.createDocumentFragment();let offset=0;
  while(offset<visible.length){const lower=visible.toLowerCase(),matches=terms.map(w=>[lower.indexOf(w,offset),w]).filter(([i])=>i>=offset).sort((a,b)=>a[0]-b[0]||b[1].length-a[1].length);if(!matches.length){fragment.append(document.createTextNode(visible.slice(offset)));break;}const [at,word]=matches[0];fragment.append(document.createTextNode(visible.slice(offset,at)),node('mark',visible.slice(at,at+word.length)));offset=at+word.length;}
  return fragment;
 }

 let rows=[],active=-1,opened=null,command=null,revision=0,readRevision=0,controllers=[],timer,state={},stage=0;
 const note=$('#copy-note'),resume=$('#continue'),download=$('#download-md');
 let projects=[],folders=new Map();
 const colors=new Map();
 function projectColor(path){
  if(!colors.has(path))colors.set(path,colors.size%6);
  return colors.get(path);
 }
 function folder(row){
  const path=projectPath(row),label=folders.get(path)||row.project_label||'Project unavailable';
  const el=node('span',undefined,'chat-folder');
  el.title=path;
  el.innerHTML='<svg viewBox="0 0 24 24" fill="currentColor" aria-hidden="true"><path d="M2 6.5A2.5 2.5 0 0 1 4.5 4H9l2.5 2.5h8A2.5 2.5 0 0 1 22 9v8.5a2.5 2.5 0 0 1-2.5 2.5h-15A2.5 2.5 0 0 1 2 17.5Z"/></svg>';
  el.append(node('span','Project folder ','sr-only'),node('span',label));
  if(path)el.dataset.color=projectColor(path);
  return el;
 }
 function source(row){
  const meta=node('span',undefined,'chat-source');
  meta.append(folder(row),node('span',' · '+appName(row),'chat-app'));
  return meta;
 }
 const filters=()=>Object.fromEntries(['app','project','after','before'].map(k=>[k,$('#'+k).value]));
 const report=text=>{$('#status').textContent=text||'';};
 const abort=()=>{for(const c of controllers)c.abort();controllers=[];clearTimeout(timer);};
 const request=(kind,data)=>{const c=new AbortController();controllers.push(c);return adapter[kind](data,c.signal);};
 function theme(value){shell.dataset.theme=value;try{localStorage.setItem('ftc.theme',value);}catch{}$('#theme').value=value;}
 try{theme(localStorage.getItem('ftc.theme')||'system');}catch{theme('system');}
 $('#theme').onchange=e=>theme(e.target.value);
 function back(focus=false){focus=focus||document.activeElement===input;readRevision++;opened=null;command=null;reader.hidden=true;shell.classList.remove('is-reading');if(home.parentElement!==main)main.prepend(home);if(backButton.parentElement!==$('.reader-header'))$('.reader-header').prepend(backButton);if(focus)input.focus({preventScroll:true});syncNature();}
 function select(index,focus=false){
  if(!rows.length)return;
  active=Math.max(0,Math.min(rows.length-1,index));
  for(const [i,b] of [...results.children].entries()){
   b.setAttribute('aria-current',String(opened?rows[i]===opened:i===active));
   if(focus&&i===active)b.focus({preventScroll:true});
  }
 }
 function render(data,mode,current,rankStage){
  if(current!==revision||rankStage<stage)return;stage=rankStage;rows=data||[];active=rows.length?0:-1;
  const fragment=document.createDocumentFragment(),paths=new Set(rows.map(projectPath));
  if([...paths].some(path=>path&&!folders.has(path)))folders=folderLabels([...projects,...paths]);
  for(const [i,row] of rows.entries()){
   const button=node('button',undefined,'result-row');
   button.type='button';button.setAttribute('role','listitem');button.dataset.chatId=row.display_chat||row.chat||row.id;
   const title=row.title||'Untitled chat',date=row.date_label||row.date||'Date unavailable';
   const meta=source(row);meta.classList.add('result-meta');
   button.setAttribute('aria-label',[title,meta.textContent,date].join(', '));
   button.append(node('span',title,'result-title'),meta,node('time',date,'result-date'));
   if(input.value.trim()){const line=node('span',undefined,'result-excerpt');line.append(excerpt(row.text||row.asked||''));button.append(line);}
   button.onclick=()=>open(i);fragment.append(button);
  }
  results.replaceChildren(fragment);results.hidden=!rows.length;$('#empty').hidden=!!rows.length;
  const count=rows.length+(rows.length===1?' conversation':' conversations');
  const summary=rows.length>1&&!paths.has('')?' in '+paths.size+(paths.size===1?' folder':' folders'):'';
  $('#list-title').textContent=input.value.trim()?count+summary:'Recent chats';
  $('#search-mode').textContent=mode==='embed'||mode==='meaning'?'Search by meaning':'Exact-word search';
  report('');results.setAttribute('aria-busy','false');select(0);syncNature();
  if(!rows.length&&!input.value.trim()){$('#empty h3').textContent='Your next fix starts here.';$('#empty p').textContent=sample?'Try a question about the made-up chats.':'No saved chats found. Open a Claude Code or Codex conversation on this laptop, then come back. Website and app chats cannot be found.';}
  else{$('#empty h3').textContent='No conversations found';$('#empty p').textContent='Try different words or clear the filters.';}
 }
 async function search(){
  const current=++revision;stage=0;abort();back();clear.hidden=!input.value;const query=input.value.trim(),checked=filters();results.setAttribute('aria-busy','true');
  if(!query){try{const x=await request('recent',{filters:checked});render(x.chats,x.mode,current,1);}catch(e){failure(e,current);}return;}
  request('search',{query,filters:checked,by:method.value==='meaning'?'meaning':'words'}).then(x=>render(x.chats,x.mode,current,1)).catch(e=>failure(e,current));
  if(method.value==='auto'&&(state.meaning_available||sample))timer=setTimeout(()=>request('search',{query,filters:checked,by:'meaning'}).then(x=>render(x.chats,x.mode,current,2)).catch(e=>failure(e,current)),280);
 }
 function failure(error,current){if(error.name==='AbortError'||current!==revision)return;results.setAttribute('aria-busy','false');report(error.message||'The server stopped. Run ftc, then reload this page.');}
 method.onchange=search;input.addEventListener('input',search);$('#search').onsubmit=e=>{e.preventDefault();search();};
 clear.onclick=()=>{input.value='';search();input.focus();};
 for(const k of ['app','project','after','before'])$('#'+k).onchange=search;
 $('#reset-filters').onclick=()=>{for(const k of ['app','project','after','before'])$('#'+k).value='';method.value='auto';search();};
 $('#filters-toggle').onclick=()=>{const hidden=!$('#filters').hidden;$('#filters').hidden=hidden;$('#filters-toggle').setAttribute('aria-expanded',String(!hidden));};
 function body(text){
  const fragment=document.createDocumentFragment(),parts=String(text||'').split(/(```[^\n]*\n[\s\S]*?(?:```|$))/g);
  for(const part of parts){if(!part)continue;if(part.startsWith('```')){const first=part.indexOf('\n'),pre=node('pre'),code=node('code',part.slice(first+1).replace(/```$/,''));pre.append(code);fragment.append(pre);}else fragment.append(node('p',part,'message-text'));}
  return fragment;
 }
 function message(row,chat,current,version){
  const section=node('article',undefined,'message'+(row.match?' is-match':''));section.dataset.seq=row.seq;section.classList.add(row.role==='user'?'from-user':'from-assistant');
  const head=node('div',undefined,'message-header'),date=timestamp(row.date);
  head.append(node('h3',speaker(chat,row),'speaker'));
  if(row.match)head.append(node('span','Match','match-label'));
  if(date){
   const time=node('time',date,'message-date');time.dateTime=row.date;head.append(time);
  }
  const content=node('div',undefined,'message-body');content.append(body(row.text));section.append(head,content);
  if(row.more_text){
   const more=node('button','Read the rest of this message','quiet');
   let chunk=row;
   more.onclick=async()=>{
    more.disabled=true;
    try{
     const next=await readChunk(chat,chunk,version);
     if(current!==readRevision)return;
     chunk=next;content.append(body(chunk.text));
     if(!chunk.more_text)more.remove();
    }catch(e){if(current===readRevision)note.textContent=e.message;}
    finally{more.disabled=false;}
   };
   section.append(more);
  }
  return section;
 }
 async function load(chat,current,offset,direction){
  const pane=$('#conversation');
  try{const x=await adapter.conversation({...chat,...(offset===undefined?{}:{offset})});if(current!==readRevision)return;
   const oldHeight=pane.scrollHeight,oldTop=pane.scrollTop,fragment=document.createDocumentFragment();
   for(const row of x.messages||[])fragment.append(message(row,chat,current,x.version));
   if(direction==='before')pane.prepend(fragment);else if(direction==='after')pane.append(fragment);else pane.replaceChildren(fragment);
   pane.querySelectorAll('.page-more').forEach(b=>b.remove());
   const before=direction==='after'?pane.dataset.before:x.before,after=direction==='before'?pane.dataset.after:x.after;
   pane.dataset.before=before??'';pane.dataset.after=after??'';
   for(const [label,next,side] of [['Load earlier messages',before,'before'],['Load later messages',after,'after']])if(next!==null&&next!==undefined&&next!==''){
    const button=node('button',label,'page-more quiet');button.onclick=()=>{button.disabled=true;load(chat,current,next,side);};if(side==='before')pane.prepend(button);else pane.append(button);
   }
   if(direction==='before')pane.scrollTop=oldTop+pane.scrollHeight-oldHeight;
   else if(!direction){const match=pane.querySelector('.is-match');if(match)pane.scrollTop=match.offsetTop-pane.offsetTop-pane.clientHeight/3;}
  }catch(e){if(current===readRevision)report(e.message);}
 }
 async function open(index){
  const row=rows[index];if(!row)return;
  // A delayed ranking response must not swap out the highlighted chat under an open reader.
  abort();revision++;results.setAttribute('aria-busy','false');
  const focused=document.activeElement===input,current=++readRevision;
  opened=row;select(index);command=null;resume.disabled=true;download.disabled=false;
  reader.hidden=false;shell.classList.add('is-reading');filterPanel.hidden=true;
  $('#filters-toggle').setAttribute('aria-expanded','false');header.insertBefore(home,$('#settings-toggle'));toolbar.prepend(backButton);
  if(focused)input.focus({preventScroll:true});syncNature();
  $('#reader-title').textContent=row.title||'Untitled chat';
  $('#reader-title').title=$('#reader-title').textContent;
  $('#reader-meta').replaceChildren(source(row));
  if(rows.length>1)$('#reader-meta').append(node('span','Chat '+(index+1)+' of '+rows.length,'chat-position'));
  if((sample||rows.length===1)&&row.date_label)$('#reader-meta').append(node('span',row.date_label,'chat-position'));
  note.textContent='';
  $('#conversation').replaceChildren(node('p','Loading original messages…','reader-loading'));load(row,current);
  resume.lastChild.textContent=sample?'Copy example command':'Copy resume command';
  if(!sample&&row.resume_available===false){
   note.textContent='Resume unavailable. Download the .md file to use in a new chat.';return;
  }
  try{
   const x=await adapter.resume(row);if(current!==readRevision)return;
   command=x.command;resume.disabled=!command;
   if(!command){note.textContent=x.note||'Resume unavailable. Download the .md file to use in a new chat.';return;}
   if(parentOnly(row))resume.lastChild.textContent='Copy parent command';
   if(!note.textContent)note.textContent=sample?'Example only. This command uses a made-up chat.':
    row.project_exists===false?'Project folder is missing. The command skips the folder change.':
    'Paste in Terminal to resume '+(parentOnly(row)?'the parent chat':'this chat')+' in '+appName(row)+', or attach the .md file to a new chat.';
  }catch(e){if(current===readRevision&&!note.textContent)note.textContent=e.message;}
 }
 function parentOnly(row){
  return row.parent&&row.parent!==(row.display_chat||row.chat)&&command.endsWith(' '+row.parent);
 }
 async function copy(){
  if(!command)return;
  const current=readRevision;
  try{
   await navigator.clipboard.writeText(command);
   if(current!==readRevision)return;
   note.textContent=sample?'Example copied. It refers to a made-up chat.':
    'Copied. Paste in Terminal and press Enter to resume '+(parentOnly(opened)?'the parent chat':'this chat')+' in '+appName(opened)+'.';
  }catch{
   if(current!==readRevision)return;
   note.textContent='Clipboard unavailable. Select and copy the command below.';
   note.append(node('code',command));
  }
 }
 const changed='This chat changed. Search again and reopen it.';
 async function readChunk(chat,chunk,version){
  const offset=nextOffset(chunk);
  const result=await adapter.conversation({...chat,message_seq:chunk.seq,text_offset:offset});
  const next=result.messages[0];
  if((version!==undefined&&result.version!==version)||!next||next.seq!==chunk.seq||next.text_offset!==offset||!next.text)throw Error(changed);
  return next;
 }
 async function saveMarkdown(){
  const chat=opened,current=readRevision;
  if(!chat||download.disabled)return;
  download.disabled=true;note.textContent='Preparing all indexed messages for this chat…';
  try{
   const title=chat.title||'Untitled chat';
   const path=projectPath(chat),label=folders.get(path);
   const project=(label&&label!==path?label:chat.project_label)||'Project unavailable';
   const parts=['# '+mdLabel(title)+'\n\n',appName(chat)+' · '+mdLabel(project)+'\n\n'];
   let offset=0,version;
   do{
    const page=await adapter.conversation({...chat,offset});
    if(current!==readRevision)return;
    if(offset===0)version=page.version;
    if(version!==page.version||!page.messages.length||(page.after!=null&&page.after<=offset))throw Error(changed);
    for(const row of page.messages){
     let chunk=row;
     const text=[chunk.text];
     while(chunk.more_text){
      chunk=await readChunk(chat,chunk,version);
      if(current!==readRevision)return;
      text.push(chunk.text);
     }
     parts.push(mdTurn(chat,row,text.join('')));
    }
    offset=page.after;
   }while(offset!=null);
   const slug=title.toLowerCase().replace(/[^\p{L}\p{N}]+/gu,'-').slice(0,64).replace(/^-|-$/g,'');
   const link=node('a');
   link.download='chat-'+(slug||chat.app)+'.md';
   link.href=URL.createObjectURL(new Blob(parts,{type:'text/markdown;charset=utf-8'}));
   try{root.append(link);link.click();}
   finally{link.remove();setTimeout(()=>URL.revokeObjectURL(link.href),30000);}
   note.textContent='Review the .md file for private details, then attach it or paste its text into a new chat.';
  }catch(e){
   if(current===readRevision)note.textContent='Download failed. '+e.message;
  }finally{if(current===readRevision)download.disabled=false;}
 }
 resume.onclick=copy;download.onclick=saveMarkdown;$('#back').onclick=()=>back(true);
 $('#settings-toggle').onclick=()=>$('#settings').showModal();$('#settings-close').onclick=()=>$('#settings').close();
 async function action(name){try{const x=await adapter.action(name);if(x?.accepted===false)report(x.note||'Another scan is running. Search is available.');}catch(e){report(e.message);}}
 for(const [id,name] of [['enable-model','enable'],['scan-model','scan'],['cancel-model','cancel'],['resume-model','scan'],['remove-model','remove'],['older','older']])$('#'+id).onclick=()=>action(name);
 $('#delete').onclick=async()=>{if(confirm('Delete only the local index? Original chats and the model stay.')){try{await adapter.action('delete');report('Index deleted. Run ftc to start again.');$('#settings').close();}catch(e){report(e.message);}}};
 function status(value){const previous=state,wasReady=state.meaning_available;state=value;
  const scan=value.scan||{},done=scan.pieces_done??value.model_done??0,total=scan.pieces_total??value.model_total??0;progressNature.update(done,total);scanCaption.textContent='SCAN / '+done.toLocaleString()+' PASSAGES SAVED';syncNature();method.querySelector('[value=meaning]').disabled=!value.meaning_available&&!sample;if(method.value==='meaning'&&!value.meaning_available&&!sample)method.value='auto';
  const active=['checking','downloading','scanning','cancelling','removing'].includes(value.model_state);
  const retry=['paused','cancelled','error'].includes(value.model_state);
  $('#enable-model').hidden=!!value.meaning_available||active;$('#enable-model').textContent=value.model_saved?'Search by meaning · start scan':'Search by meaning · download 145 MB';$('#enable-model').onclick=()=>action(value.model_saved?'scan':'enable');
  $('#model-label').textContent=value.model_label||'Optional model. Everything runs on your laptop.';
  $('#model-bar').hidden=!active;if(value.model_total>0){$('#model-bar').max=value.model_total;$('#model-bar').value=value.model_done||0;}else $('#model-bar').removeAttribute('value');
  $('#scan-model').hidden=!value.model_saved||active||retry;$('#cancel-model').hidden=!active;$('#cancel-model').textContent=value.model_state==='downloading'?'Pause download':'Pause scan';$('#resume-model').hidden=active||!retry;$('#resume-model').textContent=value.model_saved?'Resume scan':value.model_state==='error'?'Retry download':'Resume download';$('#resume-model').onclick=()=>action(value.model_saved?'scan':'enable');$('#remove-model').disabled=!value.model_saved||active;
  $('#older').hidden=!!value.older_enabled;$('#older-estimate').textContent=value.older_count?`${value.older_count} older chats${value.older_eta_seconds?' · about '+Math.max(1,Math.ceil(value.older_eta_seconds/60))+' minutes':''}`:'';
  $('#scan-summary').textContent=sample?'Made-up chats · sample search uses our server':active?value.model_label:(!rows.length&&!input.value.trim()&&/^No chats found/.test(value.label||'')?'Your chats stay on this laptop.':value.label)||'Your chats stay on this laptop.';
  if(value.state==='error'||value.model_state==='error')report(value.model_state==='error'?value.model_label:value.label||'Scan stopped. Search saved matches or run ftc again.');
  else if(previous.state==='error'||previous.model_state==='error')report('');
  if(!opened&&!!wasReady!==!!value.meaning_available&&input.value.trim())search();
 }
 function meta(value){
  const select=$('#project'),selected=select.value;
  projects=value.projects||[];
  folders=folderLabels([...projects,...rows.map(projectPath)]);
  select.replaceChildren(new Option('All projects',''));
  for(const path of projects)select.add(new Option(folders.get(path)||path,path));
  select.value=projects.includes(selected)?selected:'';
  if(value.apps){
   for(const option of $('#app').options)option.hidden=!!option.value&&!value.apps.includes(option.value);
   $('#app').closest('label').hidden=value.apps.length<2;
  }
 }
 root.addEventListener('keydown',e=>{
  if($('#settings').open)return;const editing=e.target.matches('input,textarea,select'),selection=getSelection()?.toString()||(editing&&e.target.selectionStart!==e.target.selectionEnd);
  if(e.key==='/'&&!editing){e.preventDefault();input.focus();input.select();}
  else if(e.key==='Escape'){e.preventDefault();if(opened)back(true);else{input.value='';search();input.focus();}}
  else if((e.metaKey||e.ctrlKey)&&e.key.toLowerCase()==='c'&&!selection&&opened){e.preventDefault();copy();}
  else if(['ArrowDown','ArrowUp'].includes(e.key)&&(!editing||e.target===input)&&!e.target.closest('#reader')){e.preventDefault();select(active+(e.key==='ArrowDown'?1:-1),e.target!==input);if(opened)open(active);}
  else if(e.key==='Enter'&&e.target===input&&active>=0){e.preventDefault();open(active);}
 });
 if(sample){$('#settings-toggle').hidden=true;$('#enable-model').hidden=true;$('#scan-summary').textContent='Made-up chats · sample search uses our server';}
 input.focus({preventScroll:true});
 return {search,status,meta,open,back,select,copy,get rows(){return rows;},get opened(){return opened;},get query(){return input.value;},get revision(){return revision;}};
}
