// Prepared live-page checks: serve local public assets and a fictional API fixture.
const http = require('http');
const fs = require('fs');
const path = require('path');
const {chromium} = require(process.env.FTC_PLAYWRIGHT);
const site = path.resolve(__dirname, '../../../../site');
const corpus = JSON.parse(fs.readFileSync(path.join(site,'tools/find-that-chat/sample.json')));
const server = http.createServer((req,res) => {
  if (req.url === '/embedtools/api/embed') {
    res.setHeader('Content-Type','application/json');res.end(JSON.stringify({vectors:[corpus.vectors[0]]}));return;
  }
  const route = decodeURIComponent(req.url.split('?')[0]);
  const suffix = route.replace(/^\/embedtools\//,'');
  const target = path.resolve(site,suffix.startsWith('find-that-chat/') ? 'tools/'+suffix : suffix);
  if (!route.startsWith('/embedtools/') || !target.startsWith(site+path.sep) ||
      !(suffix.startsWith('find-that-chat/') || suffix.startsWith('assets/'))) {
    res.writeHead(404);res.end();return;
  }
  try {
    const file=fs.statSync(target).isDirectory() ? path.join(target,'index.html') : target;
    const types={'.html':'text/html','.js':'text/javascript','.css':'text/css','.json':'application/json','.woff2':'font/woff2'};
    res.setHeader('Content-Type',types[path.extname(file)] || 'application/octet-stream');
    res.end(fs.readFileSync(file));
  } catch {res.writeHead(404);res.end();}
});
(async()=>{
  await new Promise(resolve=>server.listen(0,'127.0.0.1',resolve));
  const browser=await chromium.launch({headless:true,executablePath:process.env.FTC_CHROMIUM});
  const failures=[];
  try {
    for (const width of [1280,390]) {
      const page=await browser.newPage({viewport:{width,height:900},reducedMotion:'reduce'});
      page.on('pageerror',e=>failures.push(e.message));
      page.on('console',m=>{if(m.type()==='error')failures.push(m.text());});
      await page.goto(`http://127.0.0.1:${server.address().port}/embedtools/find-that-chat/`);
      await page.waitForFunction(()=>window.sampleDemo?.rows.length);
      await page.locator('.developer-box').evaluate(node=>node.open=true);
      const text=await page.locator('#local').innerText();
      if (!text.includes('The first scan for search by meaning can take an hour or more if you have a lot of chats. Exact-word search works while it runs, and you can stop and continue later.')) throw Error('Missing first-scan wait notice');
      if (text.includes('@v0.1.0') || !text.includes('@v0.2.0') || !text.includes('from find_that_chat import search') || !text.includes('find-that-chat search "session"')) throw Error('Missing release examples');
      if (await page.evaluate(()=>document.documentElement.scrollWidth>innerWidth))throw Error(`Overflow at ${width}`);
      await page.screenshot({path:path.resolve('.validation',`landing-${width}.png`),fullPage:true});
      await page.close();
    }
    if(failures.length)throw Error(failures.join('\n'));
    console.log('PASS prepared landing page 1280/390, examples present, no overflow or console errors; fictional API fixture');
  }finally{await browser.close();await new Promise(resolve=>server.close(resolve));}
})().catch(e=>{console.error(e);server.close();process.exitCode=1;});
