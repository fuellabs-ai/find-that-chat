// The requested design matrix, using the actual installed app and an actual scan.
const assert=require('assert'),path=require('path');
module.exports=async function design(browser,fixture,watch){
 const shots=process.env.FTC_SCREENSHOT_DIR;
 const capture=async(page,state,size,theme)=>{await page.evaluate(()=>document.fonts.ready);assert(!await page.evaluate(()=>document.documentElement.scrollWidth>innerWidth),state+' overflow');await page.screenshot({path:path.join(shots,`design-${state}-${size}-${theme}.png`)});};
 // Test the actual canvas pixels in both themes: no placeholder rectangles,
 // no text in the small renderer, and no timer/estimate-driven fake progress.
 for(const theme of ['light','dark']){
  const page=await browser.newPage({viewport:{width:1280,height:800},colorScheme:theme,reducedMotion:'reduce'});watch(page);await page.goto(process.env.FTC_EMPTY_URL);
  await page.waitForFunction(()=>document.querySelector('.app-nature')?.dataset.pieces==='72');
  const result=await page.evaluate(async()=>{
   const {nature}=await import('/nature.js'),host=document.createElement('figure');host.style.width='136px';document.querySelector('.workspace').append(host);
   const renderer=nature(host,{scan:true}),canvas=host.querySelector('canvas'),context=canvas.getContext('2d');
   const settle=()=>new Promise(r=>requestAnimationFrame(()=>requestAnimationFrame(r)));
   await settle();const empty=[...context.getImageData(0,0,960,540).data].every(n=>n===0);
   renderer.update(1,8);await settle();const first=+host.dataset.pieces;
   const alpha=context.getImageData(0,0,960,540).data;let transparent=0;for(let i=3;i<alpha.length;i+=4)if(!alpha[i])transparent++;
   renderer.update(1,4);await settle();const same=+host.dataset.pieces;
   renderer.update(2,8);await settle();const next=+host.dataset.pieces;
   const labels=+host.dataset.labels;await new Promise(r=>setTimeout(r,120));const stable=+host.dataset.pieces===next;
   renderer.update(0,8);await settle();const reset=[...context.getImageData(0,0,960,540).data].every(n=>n===0);host.remove();
   return {empty,first,same,next,transparent,labels,stable,reset};
  });
  assert(result.empty&&result.reset);assert(result.first>0&&result.next>result.first);assert.equal(result.same,result.first);assert(result.transparent>960*540*.8);assert.equal(result.labels,0);assert(result.stable);await page.close();
 }
 if(process.env.FTC_SCAN_URL){
  let started=false;
  for(const [width,height] of [[1280,800],[390,844]])for(const theme of ['light','dark']){
   const page=await browser.newPage({viewport:{width,height},colorScheme:theme,reducedMotion:'reduce'});watch(page);await page.goto(process.env.FTC_SCAN_URL);await page.locator('.result-row').first().waitFor();
   if(!started){await page.locator('#settings-toggle').click();await page.locator('#scan-model').click();await page.locator('#settings-close').click();started=true;}
   await page.waitForFunction(()=>Number(document.querySelector('.scan-nature').dataset.pieces)>0&&!document.querySelector('.scan-nature').hidden);
   const progress=await page.evaluate(async()=>{const status=await(await fetch('/api/status')).json();return {shown:Number(document.querySelector('.scan-nature').dataset.done),done:status.scan.pieces_done,state:status.scan.state};});
   assert(progress.shown>0&&progress.shown<=progress.done);assert(['running','starting'].includes(progress.state));assert(await page.locator('#query').isEnabled());
   await capture(page,'scan',width===1280?'1280x800':'390',theme);await page.close();
  }
 }
 for(const [width,height] of [[1280,800],[390,844]])for(const theme of ['light','dark']){
  const size=width===1280?'1280x800':'390';
  const page=await browser.newPage({viewport:{width,height},colorScheme:theme,reducedMotion:'reduce'});watch(page);
  await page.goto(process.env.FTC_EMPTY_URL);await page.waitForFunction(()=>document.querySelector('.app-nature')?.dataset.pieces==='72');
  assert.equal(await page.locator('.app-nature').getAttribute('data-fragment-count'),'72');
  assert(!(await page.locator('#scan-summary').textContent()).includes('No chats found'));assert((await page.locator('#empty').textContent()).includes('No saved chats found'));
  assert(await page.locator('#query').evaluate(n=>n===document.activeElement));await capture(page,'first',size,theme);
  await page.goto(process.env.FTC_APP_URL);await page.locator('.result-row').first().waitFor();
  assert(!await page.locator('#project').isVisible());assert(!await page.locator('#app').isVisible());assert(!await page.locator('#method').isVisible());
  await page.locator('#query').fill('session');await page.locator('.result-excerpt mark').first().waitFor();
  assert(!await page.locator('.nature-art:visible').count());
  await page.locator('#filters-toggle').click();assert(await page.locator('#project').isVisible());assert(await page.locator('#method').isVisible());
  await page.locator('#method').selectOption('words');await page.locator('#filters-toggle').click();await capture(page,'results',size,theme);
  await page.locator('.result-row').filter({hasText:'Sessions ending too soon'}).click();await page.locator('.message-body code').waitFor();
  assert((await page.locator('#list-title').textContent()).includes('in 2 folders'));
  const folders=await page.locator('.result-row .chat-folder span:last-child').allTextContents();
  assert(folders.includes('studio/web-app')&&folders.includes('Projects/web-app'));
  assert.equal(await page.locator('.result-row[aria-current=true] .chat-folder').textContent(),await page.locator('#reader-meta .chat-folder').textContent());
  assert(await page.locator('#reader-meta .chat-position').isVisible());
  assert.equal(await page.locator('.message-date').count(),await page.locator('.message').count());
  assert((await page.locator('.message-date').first().textContent()).includes('14 Dec 2026'));
  assert(await page.locator('.message-header').evaluateAll(heads=>heads.every(h=>h.querySelector('time').getBoundingClientRect().right>=h.getBoundingClientRect().right-1)));
  if(width===1280)assert(await page.locator('.result-row').evaluateAll(rows=>rows.every(row=>row.querySelector('time').getBoundingClientRect().right>row.getBoundingClientRect().right-20)));
  assert(!await page.locator('.nature-art:visible').count());assert(await page.locator('.message.from-user').count());assert(await page.locator('.message.from-assistant').count());
  const backgrounds=await page.evaluate(()=>['.message.from-user','.message.from-assistant'].map(s=>getComputedStyle(document.querySelector(s)).backgroundColor));assert.notEqual(backgrounds[0],backgrounds[1]);assert.equal(backgrounds[1],'rgba(0, 0, 0, 0)');
  const header=await page.locator('.app-header').boundingBox(),field=await page.locator('.query-box').boundingBox();
  assert(field.y>header.y && field.y+field.height<header.y+header.height,'Compact search must fit inside the reader header');
  if(width===1280)assert((await page.locator('#conversation').boundingBox()).height>=height*.6);
  await capture(page,'chat',size,theme);
  await page.locator('#settings-toggle').click();await capture(page,'settings',size,theme);
  await page.keyboard.press('Escape');assert(await page.locator('#reader').isVisible());
  await page.keyboard.press('Escape');assert(await page.locator('.search-home h1').isVisible());await page.close();
  const hero=await browser.newPage({viewport:{width,height},colorScheme:theme,reducedMotion:'reduce'});watch(hero);await hero.goto(fixture.url);await hero.waitForFunction(()=>document.querySelector('#hero-nature')?.dataset.pieces==='72');
  assert(await hero.locator('#install-command').textContent().then(x=>x.includes('@v0.3.0')));assert.equal(await hero.getByRole('link',{name:'Talk to us',exact:true}).getAttribute('href'),'https://x.com/Fuellabsai');
  await capture(hero,'hero',size,theme);await hero.close();
 }
 const sizes=await browser.newPage({viewport:{width:1280,height:900},reducedMotion:'reduce'});watch(sizes);
 await sizes.goto(process.env.FTC_APP_URL);
 await sizes.locator('.result-row').first().waitFor();
 await sizes.locator('#query').fill('session');await sizes.waitForFunction(()=>window.ftcApp.rows.length===3);
 await sizes.locator('.result-row').filter({hasText:'Sessions ending too soon'}).click();
 await sizes.locator('.message-body code').waitFor();
 for(const width of [320,360,375,390,700,701,768,900,1024,1100,1280,1440]){
  await sizes.setViewportSize({width,height:900});
  assert(await sizes.evaluate(()=>document.documentElement.scrollWidth<=innerWidth&&
   [...document.querySelectorAll('.reader-header,.reader-actions,.message-header,#download-md,#continue')].every(el=>el.scrollWidth<=el.clientWidth+1)),
   'Reader content clipped at '+width);
  if(width>700)assert(await sizes.locator('.result-row').evaluateAll(rows=>rows.every(r=>{
   const date=r.querySelector('time').getBoundingClientRect(),source=r.querySelector('.result-meta').getBoundingClientRect();
   return date.left>=source.right&&date.top<source.bottom&&source.top<date.bottom;
  })),'Date should sit to the right of the folder at '+width);
 }
 await sizes.close();
 const tablet=await browser.newPage({viewport:{width:768,height:900},forcedColors:'active'});watch(tablet);
 await tablet.goto(process.env.FTC_APP_URL);await tablet.locator('.result-row').first().waitFor();
 await tablet.locator('#query').focus();
 assert(await tablet.locator('.query-box').evaluate(el=>getComputedStyle(el).outlineStyle!=='none'),'Forced-colour search focus');
 await tablet.locator('#filters-toggle').click();
 assert(await tablet.locator('.filters label:visible').evaluateAll(labels=>labels.length>0&&labels.every(el=>el.scrollWidth<=el.clientWidth+1)),'Tablet filters must fit');
 await tablet.close();
 console.log('PASS Algorithmic Nature: first/results/thread/real scan/hero, 1280x800 and 390, light/dark; highlighted line; hidden filters; real progress; reduced motion; no art in results or reader');
};
