// Optional visual acceptance harness. Uses an existing Playwright installation.
const { chromium } = require(process.env.FTC_PLAYWRIGHT);
(async () => {
  const browser = await chromium.launch({headless:true, executablePath:process.env.FTC_CHROMIUM});
  const issues = [];
  try {
    for (const width of [1280, 390]) {
      const page = await browser.newPage({viewport:{width,height:900}});
      page.on('pageerror', e => issues.push(e.message));
      page.on('console', m => { if (m.type() === 'error') issues.push(m.text()); });
      await page.goto(process.env.FTC_BROWSER_URL);
      await page.locator('#query').waitFor({state:'visible'});
      await page.waitForFunction(() => !document.querySelector('#query').disabled);
      await page.locator('#query').fill(process.env.FTC_BROWSER_QUERY || 'browser');
      await page.locator('#search').evaluate(form => form.requestSubmit());
      await page.waitForFunction(() => !document.querySelector('#results').hidden);
      if (await page.evaluate(() => document.documentElement.scrollWidth > innerWidth))
        throw Error(`Horizontal overflow at ${width}`);
      await page.screenshot({path:process.env.FTC_SCREENSHOT_DIR+`/web-${process.env.FTC_BROWSER_MODE}-${width}.png`,fullPage:true});
      if (process.env.FTC_BROWSER_MODE === 'meaning') {
        await page.goto(process.env.FTC_BROWSER_URL+'/test');
        await page.waitForLoadState('networkidle');
        if (await page.evaluate(() => document.documentElement.scrollWidth > innerWidth))
          throw Error(`Test page horizontal overflow at ${width}`);
      }
      await page.close();
    }
    if (issues.length) throw Error(issues.join('\n'));
    console.log('PASS browser 1280/390: results visible, no overflow, no console errors');
  } finally { await browser.close(); }
})().catch(e => { console.error(e); process.exitCode=1; });
