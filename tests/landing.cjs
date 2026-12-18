// Local public-site fixture; never contacts the production embedding API.
const http=require('http'),fs=require('fs'),path=require('path');
const bundled=path.resolve(__dirname,'../website');
const product=fs.existsSync(bundled)?bundled:path.resolve(__dirname,'../../../../site/tools/find-that-chat');
const corpus=JSON.parse(fs.readFileSync(path.join(product,'sample.json')));
async function startFixture(){
 const server=http.createServer((req,res)=>{
  if(req.url==='/embedtools/api/embed'){res.setHeader('Content-Type','application/json');res.end(JSON.stringify({vectors:[corpus.vectors[0]]}));return;}
  const route=decodeURIComponent(req.url.split('?')[0]),suffix=route.replace(/^\/embedtools\//,''),target=path.resolve(product,suffix.startsWith('find-that-chat/')?suffix.slice('find-that-chat/'.length):suffix);
  if(!route.startsWith('/embedtools/')||!(target===product||target.startsWith(product+path.sep))||!(suffix.startsWith('find-that-chat/')||suffix.startsWith('assets/'))){res.writeHead(404);res.end();return;}
  try{const file=fs.statSync(target).isDirectory()?path.join(target,'index.html'):target;res.setHeader('Content-Type',({'.html':'text/html','.js':'text/javascript','.css':'text/css','.json':'application/json','.woff2':'font/woff2'})[path.extname(file)]||'application/octet-stream');res.end(fs.readFileSync(file));}catch{res.writeHead(404);res.end();}
 });await new Promise(resolve=>server.listen(0,'127.0.0.1',resolve));return {server,url:`http://127.0.0.1:${server.address().port}/embedtools/find-that-chat/`};
}
module.exports={startFixture};
if(require.main===module)(async()=>{
 const {chromium}=require(process.env.FTC_PLAYWRIGHT),fixture=await startFixture(),browser=await chromium.launch({headless:true,executablePath:process.env.FTC_CHROMIUM}),errors=[];
 try{
  for(const name of ['workspace.js','workspace.css'])if(!fs.readFileSync(path.join(product,name)).equals(fs.readFileSync(path.resolve(__dirname,'../find_that_chat',name))))throw Error('Shared app asset drift: '+name);
  for(const width of [1280,390]){
   const page=await browser.newPage({viewport:{width,height:900},reducedMotion:'reduce'});page.on('pageerror',e=>errors.push(e.message));page.on('console',m=>{if(m.type()==='error')errors.push(m.text());});await page.goto(fixture.url);
   await page.frameLocator('#product-app').locator('.result-row').first().waitFor();
   const text=await page.locator('body').innerText();
   for(const value of ['@v0.3.0','uv tool install','ftc download-model --yes --scan','sample search uses our server','The first meaning scan can take an hour or more'])if(!text.includes(value))throw Error('Missing product copy: '+value);
   if(await page.locator('main > section').count()!==2)throw Error('Product page should have setup and sample sections only');
   if(await page.locator('.product-details,.steps,.examples,.privacy,.who,.limits,.technical').count())throw Error('Removed product sections returned');
   const disclosure=page.locator('#technical-details');
   if(await disclosure.getAttribute('open')!==null)throw Error('Technical details should start collapsed');
   await disclosure.locator('summary').click();
   if(!await disclosure.locator('dd').first().isVisible())throw Error('Technical details did not open');
   if(!(await disclosure.textContent()).includes('500 MB'))throw Error('Storage limit missing');
   await disclosure.locator('summary').press('Enter');
   if(await disclosure.getAttribute('open')!==null)throw Error('Technical details did not close with keyboard');
   if(await page.evaluate(()=>document.documentElement.scrollWidth>innerWidth))throw Error('Overflow at '+width);await page.close();
  }
  const delayed=await browser.newPage();
  await delayed.route('**/embedtools/api/embed',async route=>{await new Promise(resolve=>setTimeout(resolve,1100));try{await route.fulfill({contentType:'application/json',body:JSON.stringify({vectors:[corpus.vectors[0]]})});}catch{}});
  await delayed.goto(fixture.url);
  let sample=delayed.frames().find(f=>f.url().includes('sample.html'));
  if(!sample){await delayed.frameLocator('#product-app').locator('#query').waitFor();sample=delayed.frames().find(f=>f.url().includes('sample.html'));}
  await sample.locator('#query').waitFor();await delayed.waitForTimeout(800);
  if(await sample.evaluate(()=>!!window.sampleDemo.opened))throw Error('Sample opened before meaning response');
  await sample.waitForFunction(()=>!!window.sampleDemo.opened&&document.querySelector('#search-mode').textContent==='Search by meaning');
  await delayed.reload();await delayed.frameLocator('#product-app').locator('#query').fill('database');
  await delayed.waitForTimeout(1700);sample=delayed.frames().find(f=>f.url().includes('sample.html'));
  if(await sample.evaluate(()=>!!window.sampleDemo.opened||window.sampleDemo.query!=='database'))throw Error('Sample replaced user input or auto-opened after typing');
  await delayed.close();
  if(errors.length)throw Error(errors.join('\n'));console.log('PASS prepared landing page 1280/390; exact shared app assets; delayed meaning and user input; no overflow or console errors.');
 }finally{await browser.close();await new Promise(resolve=>fixture.server.close(resolve));}
})().catch(e=>{console.error(e);process.exitCode=1;});
