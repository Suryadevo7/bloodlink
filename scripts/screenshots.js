// Capture dashboard screenshots (dev tool). Usage: node scripts/screenshots.js [url]
const { chromium } = require('playwright');
const URL = process.argv[2] || 'http://localhost:8501';
const OUT = 'docs/screenshots';
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));

(async () => {
  const browser = await chromium.launch();
  const page = await browser.newPage({ viewport: { width: 1440, height: 1000 }, deviceScaleFactor: 2 });
  await page.goto(URL);
  await page.waitForSelector('text=72-hour blood shortage outlook', { timeout: 60000 });
  await sleep(6000);
  await page.screenshot({ path: `${OUT}/dashboard_map.png` });
  const table = page.getByText('Risk by bank and blood group');
  await table.scrollIntoViewIfNeeded();
  await sleep(2000);
  await page.screenshot({ path: `${OUT}/dashboard_risk_table.png` });
  await page.getByRole('tab', { name: 'Donor shortlist' }).click();
  await sleep(5000);
  await page.screenshot({ path: `${OUT}/dashboard_donors.png` });
  await page.getByRole('tab', { name: 'Model metrics & monitoring' }).click();
  await sleep(5000);
  await page.screenshot({ path: `${OUT}/dashboard_metrics.png`, fullPage: true });
  await browser.close();
  console.log('saved screenshots to', OUT);
})();
