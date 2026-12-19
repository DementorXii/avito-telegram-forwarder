const {chromium} = require('playwright-core')
const {setTimeout: wait} = require('node:timers/promises')
const {snapshot, Queue} = require('./watch')
const s = require('./selectors.json')
const http = require('node:http')

function send(text) {
  return new Promise((resolve,reject)=>{
    const req = http.request({socketPath:'/bridge/telegram.sock',method:'POST',path:'/send',
      signal:AbortSignal.timeout(35000)}, res=>{
      res.resume()
      if (res.statusCode===200) resolve()
      else reject(Object.assign(new Error(),{status:res.statusCode,retry:Number(res.headers['retry-after'])}))
    })
    req.on('error',reject)
    const body = Buffer.from(text)
    req.setHeader('Content-Length',body.length)
    req.end(body)
  })
}

async function deliver(queue) {
  for (;;) {
    try {
      await wait(await queue.deliver(send) ? 1200 : 2000)
    } catch (e) {
      console.error('Доставка отложена',e.status || e.name)
      await wait(Math.max(30,e.retry||0)*1000)
    }
  }
}

async function main() {
  const q = new Queue('/data/events.db')
  const context = await chromium.launchPersistentContext('/data/profile',{
    env:{HOME:process.env.HOME,PATH:process.env.PATH,DISPLAY:process.env.DISPLAY,LANG:'C.UTF-8'},
    executablePath:'/usr/bin/chromium',headless:false,viewport:null,
    args:['--window-size=1360,900','--window-position=0,0','--lang=ru-RU'],
    locale:'ru-RU'
  })
  const page = context.pages()[0] || await context.newPage()
  process.once('SIGTERM', async () => {await context.close(); process.exit(0)})
  context.on('close',()=>process.exit(1))
  page.on('crash',()=>process.exit(1))
  deliver(q)
  const openList = () => page.goto(s.url,{waitUntil:'domcontentloaded',timeout:45000}).catch(()=>{})
  await openList()
  let retryAt = Date.now()+60000
  let last = '', since = Date.now(), warned = false, logged = false
  for (;;) {
    if (page.isClosed()) throw new Error()
    let data
    try {
      const url = new URL(page.url())
      if (url.protocol === 'chrome-error:' && Date.now() >= retryAt) {
        retryAt = Date.now()+120000
        await openList()
      }
      if (url.origin==='https://www.avito.ru' && /^\/(?:profile\/)?messenger\/?$/.test(url.pathname))
        data = await page.evaluate(snapshot,s)
    } catch {}
    const sig = JSON.stringify(data)
    if (data && sig === last && q.scan(data)) {
      since = Date.now()
      if (!logged || warned) {
        console.log('Список распознан, чатов:',data.rows.length)
        if (warned) q.push('Список чатов снова доступен.')
        logged = true
        warned = false
      }
    } else if (!warned && Date.now()-since>90000) {
      console.warn('Нет устойчивого списка чатов')
      if (data) {
        const counts = await page.evaluate(cfg=>Object.fromEntries(
          Object.entries(cfg).filter(([k])=>k!=='url').map(([k,v])=>[k,document.querySelectorAll(v).length])
        ),s).catch(()=>null)
        console.warn('Совпадения CSS', counts, 'распознано',data.rows.length)
      }
      q.push('Наблюдение приостановлено. Проверь вход, страницу списка сообщений и настройки селекторов.')
      warned = true
    }
    last = sig
    await wait(4000)
  }
}
main().catch(e=>{ console.error('Ошибка запуска',e.status || e.name); process.exit(1) })
