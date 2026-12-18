import {mountWorkspace} from './workspace.js';
let token,stopped=false;
async function api(path,data,signal){
 if(!token){const response=await fetch('/api/session',{cache:'no-store',signal});if(!response.ok)throw Error('The local server stopped. Run ftc, then reload this page.');token=(await response.json()).token;}
 let response;try{response=await fetch(path,data===undefined?{signal,cache:'no-store'}:{method:'POST',headers:{'Content-Type':'application/json','X-FTC-Token':token},body:JSON.stringify(data),signal});}catch(e){if(e.name==='AbortError')throw e;throw Error('The local server stopped. Run ftc, then reload this page.');}
 const value=await response.json();if(!response.ok)throw Error(value.error||'Search could not finish. Try again.');return value;
}
const adapter={search:(data,signal)=>api('/api/search',data,signal),recent:(data,signal)=>api('/api/recent',data,signal),conversation:data=>api('/api/conversation',data),resume:data=>api('/api/resume',data),action:name=>api(({older:'/api/older',delete:'/api/delete'})[name]||'/api/model/'+name,name==='delete'?{confirm:'delete my index'}:{})};
const app=mountWorkspace(document.querySelector('#workspace-root'),adapter);window.ftcApp=app;
let generation,initial=false;
async function poll(){try{
 const status=await api('/api/status');app.status(status);
 if(status.searchable||status.state==='ready'){
  if(!initial||generation!==status.published_vectors){initial=true;generation=status.published_vectors;app.meta(await api('/api/meta'));if(!app.query&&!app.opened)app.search();}
 }
}catch(e){if(!stopped){document.querySelector('#status').textContent=e.message;stopped=true;}}
 if(!stopped)setTimeout(poll,1000);
}
poll();
