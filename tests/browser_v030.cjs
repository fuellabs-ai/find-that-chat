const fs=require('fs'),path=require('path'),assert=require('assert');
const {chromium}=require(process.env.FTC_PLAYWRIGHT),{startFixture}=require('./landing.cjs');
const delay=ms=>new Promise(r=>setTimeout(r,ms)),shots=process.env.FTC_SCREENSHOT_DIR;
async function markdown(page){
 const [file]=await Promise.all([page.waitForEvent('download'),page.locator('#download-md').click()]);
 assert(/^chat-[a-z0-9-]+\.md$/.test(file.suggestedFilename()));
 const text=fs.readFileSync(await file.path(),'utf8');
 await file.delete();
 assert(!text.includes(process.env.HOME)&&!text.includes('claude --resume')&&!text.includes('codex resume'));
 return text;
}
const checkOverflow=async(page,label)=>assert(!await page.evaluate(()=>document.documentElement.scrollWidth>innerWidth),label+' horizontal overflow');
(async()=>{
 const browser=await chromium.launch({headless:true,executablePath:process.env.FTC_CHROMIUM}),fixture=await startFixture(),errors=[];
 const watch=page=>{page.on('pageerror',e=>errors.push(e.message));page.on('console',m=>{if(m.type()==='error')errors.push(m.text());});};
 try{
  await require('./design_v030.cjs')(browser,fixture,watch);
  for(const width of [1440,1024])for(const theme of ['light','dark']){
   const context=await browser.newContext({viewport:{width,height:1000},colorScheme:theme,reducedMotion:'reduce',permissions:['clipboard-read','clipboard-write']});
   const page=await context.newPage();watch(page);await page.goto(process.env.FTC_APP_URL);await page.locator('.result-row').first().waitFor();await page.evaluate(()=>document.fonts.ready);
   assert.equal(await page.locator('#query').evaluate(n=>n===document.activeElement),true,'Search not focused on open');
   await checkOverflow(page,'app home '+width+theme);await page.screenshot({path:path.join(shots,`app-home-${width}-${theme}.png`),fullPage:true});
   await page.locator('#query').fill('session');await page.waitForFunction(()=>window.ftcApp.rows.length>1&&document.querySelector('#list-title').textContent!=='Recent chats');
   await page.locator('#query').press('ArrowDown');assert.equal(await page.locator('.result-row').nth(1).getAttribute('aria-current'),'true');
   await page.screenshot({path:path.join(shots,`app-results-typing-${width}-${theme}.png`),fullPage:true});
   await page.locator('#query').fill('604800');await page.waitForFunction(()=>window.ftcApp.rows.length===1);await page.locator('#query').press('Enter');await page.locator('.message-body pre code').waitFor();
   await page.waitForFunction(()=>!document.querySelector('#continue').disabled);await page.locator('#continue').click();await page.waitForFunction(()=>document.querySelector('#copy-note').textContent==='Copied. Paste in Terminal and press Enter to resume this chat in Codex.');
   const command=await page.evaluate(()=>navigator.clipboard.readText());
   assert(command.startsWith('cd -- ')&&command.endsWith(' && codex resume '+await page.evaluate(()=>window.ftcApp.opened.chat)));
   await checkOverflow(page,'reader '+width+theme);await page.screenshot({path:path.join(shots,`app-reading-${width}-${theme}.png`),fullPage:true});
   if(width===1440&&theme==='light'){
    const transcript=await markdown(page);
    assert(transcript.includes('## Codex')&&transcript.includes('## You')&&transcript.includes('604800'));
    assert(!transcript.includes('Invented message'));
    await page.evaluate(()=>{window.copyCalls=[];navigator.clipboard.writeText=async value=>{window.copyCalls.push(value);};const range=document.createRange();range.selectNodeContents(document.querySelector('.message-text'));const selection=getSelection();selection.removeAllRanges();selection.addRange(range);document.querySelector('#conversation').focus();});
    await page.keyboard.press('Meta+C');assert.equal(await page.evaluate(()=>window.copyCalls.length),0,'Selected text copy was hijacked');
    await page.evaluate(()=>getSelection().removeAllRanges());await page.keyboard.press('Meta+C');assert.equal(await page.evaluate(()=>window.copyCalls.length),1);
    await page.keyboard.press('Escape');await page.locator('#reader').waitFor({state:'hidden'});await page.locator('#settings-toggle').click();await page.locator('#theme').selectOption('dark');await page.locator('#settings-close').click();await page.reload();await page.waitForFunction(()=>document.querySelector('.workspace')?.dataset.theme==='dark');
    await page.locator('#settings-toggle').click();await page.locator('#theme').selectOption('system');await page.locator('#settings-close').click();
    await page.locator('#query').fill('injectionneedle');await page.waitForFunction(()=>window.ftcApp.rows.length===1&&window.ftcApp.rows[0].title.startsWith('<img'));await page.locator('.result-row').click();await page.locator('.message-body code').waitFor();
    assert.equal(await page.locator('.message-body img,.message-body script,.result-row img,#reader-title img').count(),0);assert.equal(await page.evaluate(()=>window.pwned),undefined);assert((await page.locator('.message-body code').textContent()).includes('<script>'));assert((await page.locator('#copy-note').textContent()).includes('Project folder is missing'));
    const quoted=await markdown(page);
    assert(quoted.startsWith('# \\<img')&&quoted.includes('\n~~~~~text\n')&&quoted.endsWith('\n~~~~~\n\n'));
    await page.keyboard.press('Escape');await page.locator('#query').fill('paginationneedle');await page.waitForFunction(()=>window.ftcApp.rows.length===1&&window.ftcApp.rows[0].title==='A long original exchange');await page.locator('.result-row').click();await page.locator('.message.is-match').first().waitFor();assert.equal(await page.locator('.message').count(),20);
    assert((await page.locator('#copy-note').textContent()).includes('in Claude Code'));
    const paged=await markdown(page);
    assert.deepEqual([...paged.matchAll(/Invented message (\d+):/g)].map(m=>Number(m[1])),Array.from({length:240},(_,i)=>i));
    assert(paged.includes('studio/web-app')&&paged.includes('## Claude')&&!paged.includes('604800'));
    assert.equal(await page.locator('.message').count(),20);
    await page.getByRole('button',{name:'Load earlier messages',exact:true}).click();await page.waitForFunction(()=>document.querySelectorAll('.message').length===40);await page.getByRole('button',{name:'Load later messages',exact:true}).click();await page.waitForFunction(()=>document.querySelectorAll('.message').length===60);
    // A changed page may never produce a silently truncated or mixed download.
    let unexpected=0;
    const onDownload=()=>unexpected++;
    page.on('download',onDownload);
    await page.route('**/api/conversation',async route=>{
     const response=await route.fetch(),data=await response.json();
     if(route.request().postDataJSON().offset===20)data.version='different-file-revision';
     await route.fulfill({response,json:data});
    });
    await page.locator('#download-md').click();
    await page.waitForFunction(()=>document.querySelector('#copy-note').textContent.includes('This chat changed'));
    assert(await page.locator('#download-md').isEnabled());
    await page.unroute('**/api/conversation');
    await page.keyboard.press('Escape');await page.locator('#query').fill('session');
    await page.waitForFunction(()=>window.ftcApp.rows.length===3);
    await page.locator('.result-row').filter({hasText:'A long original exchange'}).click();
    await page.locator('.message').first().waitFor();
    // Hold the export response while the user switches to another chat.
    let release,started;
    const gate=new Promise(resolve=>release=resolve),pending=new Promise(resolve=>started=resolve);
    await page.route('**/api/conversation',async route=>{
     if(route.request().postDataJSON().offset===0){started();await gate;}
     await route.continue();
    });
    await page.locator('#download-md').click();await pending;
    await page.locator('.result-row').filter({hasText:'Sessions ending too soon'}).click();
    await page.locator('.message-body code').waitFor();
    release();
    await page.waitForFunction(()=>document.querySelector('#copy-note').textContent.includes('in Codex'));
    await delay(150);await page.unroute('**/api/conversation');
    assert.equal(unexpected,0);
    page.off('download',onDownload);
    assert.equal(await page.locator('.result-row[aria-current=true] .result-title').textContent(),'Sessions ending too soon');
    // Export also works on a machine without the matching CLI.
    await page.evaluate(()=>{const app=window.ftcApp;app.opened.resume_available=false;return app.open(app.rows.indexOf(app.opened));});
    assert(await page.locator('#continue').isDisabled());
    assert((await markdown(page)).includes('604800'));
    console.log('PASS no partial downloads after reindex or chat switch, Markdown available without CLI');
    await page.keyboard.press('Escape');await page.locator('#query').fill('longmessageneedle');await page.waitForFunction(()=>window.ftcApp.rows.length===1&&window.ftcApp.rows[0].title==='A long original message');await page.locator('.result-row').click();await page.getByRole('button',{name:'Read the rest of this message'}).waitFor();
    const expected='longmessageneedle 🌲 '+('ordinary visible words about the browser. '.repeat(1800)).trimEnd();
    assert((await markdown(page)).includes(expected),'Markdown lost Unicode or a message chunk');
    for(let i=0;i<3&&await page.getByRole('button',{name:'Read the rest of this message'}).count();i++){await page.getByRole('button',{name:'Read the rest of this message'}).click();await delay(120);}
    assert.equal(await page.locator('.message-body').textContent(),expected,'Long message cut off');
    console.log('PASS resume command, Markdown single-chat isolation, 240 paged turns, literal markup and Unicode across 32k chunks');
    await page.keyboard.press('Escape');await page.locator('#query').fill('');await page.waitForFunction(()=>document.querySelector('#list-title').textContent==='Recent chats');
    await page.evaluate(()=>window.ftcApp.meta({apps:['claude'],projects:[]}));assert(await page.locator('#app').evaluate(n=>n.closest('label').hidden),'One-app filter not tucked away');
    for(const value of [{state:'ready',model_state:'scanning',model_saved:true,model_label:'Meaning scan: 12 chats read; 25 passages embedded.'},{state:'ready',model_state:'error',model_label:'Model download failed. Try the download again.'},{state:'ready',model_state:'saved',model_saved:true,label:'Index storage limit reached. Newest saved chats remain searchable.'}]){
     await page.evaluate(v=>window.ftcApp.status(v),value);assert(await page.locator('#query').isEnabled());assert((await page.locator(value.model_state==='error'?'#status':'#scan-summary').textContent()).includes(value.model_state==='error'?'download failed':value.model_state==='scanning'?'12 chats':'storage limit'));
    }
    console.log('PASS scanning, download failure, storage full, one-app and missing-folder states keep search available');
    await page.route('**/api/status',route=>route.fulfill({contentType:'application/json',body:JSON.stringify({state:'ready',searchable:true,meaning_available:true,model_saved:true,model_state:'ready'})}));
    let requests=0,meaningRequests=0;
    await page.route('**/api/search',async route=>{const data=route.request().postDataJSON();requests++;if(data.by==='meaning')meaningRequests++;await delay(Math.max(25,(31-data.query.length)*12));try{await route.fulfill({contentType:'application/json',body:JSON.stringify({mode:data.by==='meaning'?'embed':'keyword',chats:[{title:data.query,chat:'fake',app:'codex',project_label:'web-app',date:'2026-12-14',asked:data.query,text:data.query}]})});}catch{}});
    await page.evaluate(()=>{window.stale=[];new MutationObserver(()=>{for(const row of document.querySelectorAll('.result-title'))if(row.textContent!==document.querySelector('#query').value)window.stale.push(row.textContent);}).observe(document.querySelector('#results'),{childList:true});window.ftcApp.status({meaning_available:true,model_saved:true,model_state:'ready'});});
    const question='browser session memory leak now'.slice(0,30);assert.equal(question.length,30);await page.locator('#query').pressSequentially(question,{delay:12});await page.waitForFunction(q=>document.querySelector('.result-title')?.textContent===q,question);await delay(700);
    assert.equal(await page.locator('.result-title').textContent(),question);assert.deepEqual(await page.evaluate(()=>window.stale),[]);assert(requests>=30);assert(meaningRequests>0);console.log('PASS 30-character rapid typing; delayed words/meaning responses never stale; paging, injection, copy guard and remembered theme');
    await page.evaluate(()=>{const original=window.fetch;window.fetch=(url,...rest)=>String(url).includes('/api/status')?Promise.reject(new TypeError('Fixture server stopped')):original(url,...rest);});
    await page.waitForFunction(()=>document.querySelector('#status').textContent.includes('local server stopped'));console.log('PASS stopped-server recovery message');
   }
   await context.close();
  }
  for(const [width,height] of [[1280,800],[1440,789]])for(const theme of ['light','dark']){
   const page=await browser.newPage({viewport:{width,height},colorScheme:theme,reducedMotion:'reduce'});watch(page);await page.goto(process.env.FTC_APP_URL);await page.locator('.result-row').first().waitFor();await page.evaluate(()=>document.fonts.ready);
   await page.locator('#query').fill('session');await page.waitForFunction(()=>window.ftcApp.rows.length>1&&document.querySelector('#list-title').textContent!=='Recent chats');
   assert(await page.locator('#clear-query').isVisible());assert.equal(await page.locator('#clear-query svg').evaluate(n=>getComputedStyle(n).color),await page.locator('#clear-query').evaluate(n=>getComputedStyle(n).color));
   if(width===1280)await page.screenshot({path:path.join(shots,`app-results-1280x800-${theme}.png`)});
   await page.locator('#query').fill('604800');await page.waitForFunction(()=>window.ftcApp.rows.length===1);await page.locator('#query').press('Enter');await page.locator('.message-body pre code').waitFor();
   assert(await page.locator('.app-header #query').count(),'Reading search is not in the top bar');assert(!await page.locator('.search-home h1').isVisible());
   const pane=await page.locator('#conversation').boundingBox();assert(pane.height>=height*.6,`Only ${pane.height}/${height}px messages at ${width}`);
   const title=await page.locator('#reader-title').boundingBox(),cont=await page.locator('#continue').boundingBox();assert(Math.abs(title.y-cont.y)<24,'Reader actions do not share a row');
   await checkOverflow(page,`laptop ${width}x${height} ${theme}`);console.log(`PASS ${width}x${height} ${theme}: ${pane.height}px messages (${(pane.height/height*100).toFixed(1)}%)`);
   if(width===1280)await page.screenshot({path:path.join(shots,`app-reading-1280x800-${theme}.png`)});
   await page.keyboard.press('Escape');assert(await page.locator('.search-home h1').isVisible());assert(await page.locator('.app-main #query').count());assert(!await page.locator('#reader').isVisible());
   await page.locator('#clear-query').click();assert.equal(await page.locator('#query').inputValue(),'');assert(!await page.locator('#clear-query').isVisible());assert(await page.locator('#query').evaluate(n=>n===document.activeElement));await page.close();
  }
  const empty=await browser.newPage({viewport:{width:1440,height:1000},reducedMotion:'reduce'});watch(empty);await empty.goto(process.env.FTC_EMPTY_URL);await empty.locator('#empty').waitFor();await empty.screenshot({path:path.join(shots,'app-first-run.png'),fullPage:true});assert((await empty.locator('#empty').textContent()).includes('No saved chats found'));await empty.close();
  for(const width of [1280,390])for(const theme of ['light','dark']){
   const page=await browser.newPage({viewport:{width,height:1000},colorScheme:theme,reducedMotion:'reduce'});watch(page);await page.goto(fixture.url);const frame=page.frames().find(f=>f.url().includes('sample.html'))||await page.waitForEvent('frameattached');
   await page.frameLocator('#product-app').locator('.message-body code').first().waitFor();await page.evaluate(()=>document.fonts.ready);await checkOverflow(page,'web '+width+theme);
   assert(!await page.frameLocator('#product-app').locator('body').evaluate(()=>document.documentElement.scrollWidth>innerWidth),'Sample overflow');
   await page.screenshot({path:path.join(shots,`web-${width}-${theme}.png`),fullPage:true});
   await page.frameLocator('#product-app').locator('#query').fill('database');await page.frameLocator('#product-app').locator('#search').evaluate(n=>n.requestSubmit());
   await page.frameLocator('#product-app').locator('.result-row').first().waitFor();await page.close();
  }
  assert.deepEqual(errors,[]);console.log('PASS app 1440/1024 and product page 1280/390, light/dark; first run; zero console errors and overflow');
 }finally{await browser.close();await new Promise(resolve=>fixture.server.close(resolve));}
})().catch(e=>{console.error(e);process.exitCode=1;});
