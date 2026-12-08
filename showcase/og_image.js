// Regenerates showcase/og-image.png, the 1200x630 link-preview image of the homepage header.
// Run after `python showcase/build.py`:  node showcase/og_image.js   (needs Playwright + Chromium)
const path = require('path');
const { chromium } = require('playwright');
(async () => {
  const site = path.join(__dirname, 'site', 'index.html');
  const browser = await chromium.launch();
  const page = await browser.newPage({ viewport: { width: 1200, height: 630 }, deviceScaleFactor: 1 });
  await page.goto('file://' + site);
  await page.evaluate(() => document.fonts.ready);
  await page.screenshot({ path: path.join(__dirname, 'og-image.png') });
  await browser.close();
  console.log('Wrote showcase/og-image.png');
})();
