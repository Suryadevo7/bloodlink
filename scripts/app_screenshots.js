// Screenshots of the Flutter web build against a dev API (dev tool).
// Usage: node scripts/app_screenshots.js [webUrl]
const { chromium } = require('playwright');
const URL = process.argv[2] || 'http://localhost:8090';
const OUT = 'docs/screenshots/app';
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));

async function open(browser, ctxOpts) {
  const ctx = await browser.newContext(ctxOpts);
  const page = await ctx.newPage();
  await page.goto(URL);
  await page.waitForSelector('flt-semantics-placeholder', { state: 'attached', timeout: 60000 });
  await page.evaluate(() => document.querySelector('flt-semantics-placeholder').click());
  await page.getByRole('button').first().waitFor({ timeout: 30000 });
  return page;
}

async function login(page, phone, shot) {
  // Flutter reads real key events, so click the field and type rather than fill()
  await page.getByRole('textbox', { name: 'Mobile number' }).click();
  await page.keyboard.type(phone, { delay: 30 });
  await page.getByRole('button', { name: 'Send code' }).click();
  const hint = page.getByText(/your code is \d{6}/);
  await hint.waitFor();
  const code = (await hint.textContent()).match(/\d{6}/)[0];
  await page.getByRole('textbox', { name: '6-digit code' }).click();
  await page.keyboard.type(code, { delay: 30 });
  if (shot) await page.screenshot({ path: `${OUT}/${shot}` });
  await page.getByRole('button', { name: 'Verify and continue' }).click();
  await sleep(2500);
}

(async () => {
  const browser = await chromium.launch();

  // donor on a phone
  // phone-sized viewport (Pixel 7 dimensions); Flutter lays out by width
  const d = await open(browser, { viewport: { width: 412, height: 915 }, deviceScaleFactor: 2 });
  await login(d, '9876543210', '01_login.png');
  await d.screenshot({ path: `${OUT}/02_donor_status.png` });
  await d.getByRole('tab', { name: /Requests/ }).click();
  await sleep(2000);
  await d.screenshot({ path: `${OUT}/03_donor_request.png` });
  await d.getByRole('button', { name: 'I can donate' }).click();
  await sleep(2000);
  await d.screenshot({ path: `${OUT}/04_donor_accepted.png` });

  // staff on a tablet
  const s = await open(browser, { viewport: { width: 1280, height: 800 }, deviceScaleFactor: 2 });
  await login(s, '9111111111');
  await s.screenshot({ path: `${OUT}/05_staff_stock.png` });
  await s.getByRole('tab', { name: /Requests/ }).click();
  await sleep(2000);
  await s.getByText(/units · critical/).click();
  await sleep(2000);
  await s.screenshot({ path: `${OUT}/06_staff_request_detail.png` });
  await s.getByRole('button', { name: 'Back' }).click();
  await sleep(1000);
  await s.getByRole('tab', { name: /City/ }).click();
  await sleep(2500);
  await s.screenshot({ path: `${OUT}/07_staff_city.png` });
  await browser.close();
  console.log('saved app screenshots to', OUT);
})();
