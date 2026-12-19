const { chromium } = require('playwright-core')
const { openMobile } = require('./mobile-login')
const assert = require('node:assert/strict')
const path = require('node:path')
const fs = require('node:fs')
const profile = fs.mkdtempSync(path.join(require('node:os').tmpdir(),'mobile-login-'))
const url = 'https://login.example.test/'

async function check() {
  let ctx = await openMobile(profile,true)
  try {
    await ctx.route('**/*',route=>route.fulfill({contentType:'text/html',
      body:'<meta name="viewport" content="width=device-width"><button onclick="localStorage.demo=1">Login</button>'}))
    const page = ctx.pages()[0]
    await page.goto(url)
    assert.equal(await page.evaluate(()=>innerWidth),393)
    assert(await page.evaluate(()=>navigator.maxTouchPoints>0))
    await page.tap('button')
    await ctx.close()
    ctx = await chromium.launchPersistentContext(profile,{headless:true,executablePath:process.env.CHROME})
    await ctx.route('**/*',route=>route.fulfill({contentType:'text/html',body:'desktop'}))
    const desktop = ctx.pages()[0]
    await desktop.goto(url)
    assert.equal(await desktop.evaluate(()=>localStorage.demo),'1')
    assert(await desktop.evaluate(()=>innerWidth>393))
    console.log('OK: touch, mobile viewport, persistent data, desktop restore')
  } finally { await ctx.close() }
}
check().catch(e=>{console.error(e);process.exitCode=1})
