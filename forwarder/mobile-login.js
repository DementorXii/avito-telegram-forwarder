const { chromium, devices } = require('playwright-core')
const { spawn } = require('node:child_process')
const { createInterface } = require('node:readline')

async function openMobile(profile, headless = false) {
  return chromium.launchPersistentContext(profile, {
    ...devices['Pixel 5'],
    executablePath: process.env.CHROME || '/usr/bin/chromium',
    headless,
    timeout: 90000,
    locale: 'ru-RU',
    args: ['--window-size=540,960', '--window-position=0,0', '--lang=ru-RU']
  })
}

async function login() {
  let viewer, timer, input, context
  try {
    const done = new Promise(resolve => {
      for (const signal of ['SIGINT','SIGHUP','SIGTERM']) process.once(signal,resolve)
      input = createInterface({input:process.stdin})
      input.once('line',resolve)
      input.once('close',resolve)
      input.once('SIGINT',resolve)
      timer = setTimeout(resolve,600000)
      viewer = spawn('sh',['login.sh'],{stdio:['ignore','inherit','inherit']})
      viewer.once('exit',resolve)
      viewer.once('error',resolve)
    })
    console.log('Открой http://127.0.0.1:16080/vnc.html и войди в Авито вручную.')
    console.log('После входа нажми Enter в терминале. Окно закроется через 10 минут.')
    console.log('Запускаю Chromium. Если появится запрос, проверь окно noVNC.')
    context = await Promise.race([openMobile('/data/profile'), done.then(()=>null)])
    if (!context) return
    const page = context.pages()[0] || await context.newPage()
    console.log('Chromium готов.')
    page.goto('https://www.avito.ru/', {waitUntil:'domcontentloaded',timeout:45000})
      .catch(()=>{ if (!page.isClosed()) console.warn('Проверь загрузку страницы в окне.') })
    await Promise.race([done,new Promise(resolve=>context.once('close',resolve))])
  } finally {
    clearTimeout(timer)
    input?.close()
    viewer?.kill()
    await context?.close()
  }
}
module.exports = { openMobile }
if (require.main === module) {
  login().then(()=>process.exit(0)).catch(e=>{
    console.error('Не удалось завершить мобильный вход',e.name)
    if (/Singleton|profile appears to be in use|profile is in use/i.test(e.message))
      console.error('Chromium сообщает о блокировке профиля.')
    else if (/timeout/i.test(e.message)) console.error('Chromium не ответил за 90 секунд.')
    process.exit(1)
  })
}
