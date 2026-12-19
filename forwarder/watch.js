const {DatabaseSync} = require('node:sqlite')
const {createHash} = require('node:crypto')

// Runs in the page. Only read rendered list entries, never click a conversation.
function snapshot(s) {
  const clean = x => (x || '').trim().replace(/\s+/g, ' ')
  const visible = e => e && e.getClientRects().length && getComputedStyle(e).visibility !== 'hidden'
  const nodes = [...document.querySelectorAll(s.row)].filter(visible)
  const rows = new Map()
  for (const node of nodes) {
    const find = selector => [...node.querySelectorAll(selector)].find(visible)
    const anchor = node.closest('a[href]') || find('a[href*="/messenger"]')
    let link = '', key = ''
    if (anchor) {
      const u = new URL(anchor.getAttribute('href'), 'https://www.avito.ru')
      const match = u.pathname.match(/^\/(?:profile\/)?messenger(?:\/(?:channel|chat|channels))?\/([a-zA-Z0-9_.:-]+)\/?$/)
      const param = ['channelId','chatId','channel','chat'].find(k => u.searchParams.has(k))
      if (u.origin === 'https://www.avito.ru' && !u.username && !u.password) {
        if (match && !['channel','chat','channels','settings'].includes(match[1])) {
          key = match[1]
          link = u.origin + u.pathname
        } else if (param && /^\/(?:profile\/)?messenger\/?$/.test(u.pathname)) {
          key = u.searchParams.get(param)
          link = u.origin + u.pathname + '?' + param + '=' + encodeURIComponent(key)
        }
      }
    }
    key ||= node.dataset.channelId || node.dataset.chatId
    if (!key || !/^[\w.:-]{1,220}$/.test(key) || rows.has(key)) continue
    const preview = find(s.preview)
    const title = find(s.title)
    const time = find(s.time)
    const badge = find(s.unread)
    const parts = node.innerText.split('\n')
      .filter(x => x !== time?.innerText && x !== badge?.innerText && !/^\d{1,2}:\d\d$/.test(x.trim()))
    const text = clean(preview?.innerText || parts.join(' · '))
    if (!text) continue
    rows.set(key, {key, link, title: clean(title?.innerText).slice(0,120),
      text: text.slice(0,700), stamp: time?.getAttribute('datetime') || '',
      count: Number(badge?.innerText) || 0,
      outgoing: !!find(s.outgoing) || node.matches(s.outgoing) || /^(вы|я):/i.test(text)
        || (!preview && parts.some(x=>/^(вы|я):/i.test(x.trim())))})
  }
  return {rows: [...rows.values()], empty: !![...document.querySelectorAll(s.empty)].find(visible)}
}

class Queue {
  constructor(path) {
    this.db = new DatabaseSync(path)
    this.db.exec('PRAGMA journal_mode=WAL; CREATE TABLE IF NOT EXISTS seen(id TEXT PRIMARY KEY, sig TEXT, count INTEGER); CREATE TABLE IF NOT EXISTS jobs(id INTEGER PRIMARY KEY, body TEXT, created INTEGER);')
  }
  push(body) {
    this.db.prepare('INSERT INTO jobs(body,created) VALUES (?,?)').run(body, Date.now())
  }
  scan({rows, empty}) {
    if (!rows.length && !empty) return false
    const db = this.db
    db.exec('BEGIN IMMEDIATE')
    try {
      const get = db.prepare('SELECT sig,count FROM seen WHERE id=?')
      const put = db.prepare('INSERT OR REPLACE INTO seen VALUES (?,?,?)')
      const ready = get.get('#init')
      if (!ready) this.push('Наблюдение запущено. Чатов в первом снимке — ' + rows.length + '. Старые сообщения пропущены.')
      for (const row of rows) {
        const hash = x => createHash('sha256').update(x).digest('hex')
        const id = hash(row.key)
        const sig = hash(JSON.stringify([row.text, row.stamp, row.outgoing]))
        const prev = get.get(id)
        if (ready && !row.outgoing && (!prev || prev.sig !== sig || row.count > prev.count)) {
          this.push([prev ? 'Изменение в чате' : 'Ранее не встречавшийся чат',
            row.title, 'Превью · ' + row.text, row.link || 'https://www.avito.ru/profile/messenger'].filter(Boolean).join('\n'))
        }
        put.run(id,sig,row.count)
      }
      put.run('#init','',0)
      db.exec('COMMIT')
      return true
    } catch (e) {
      db.exec('ROLLBACK')
      throw e
    }
  }
  async deliver(send) {
    this.db.prepare('DELETE FROM jobs WHERE created < ?').run(Date.now()-7*86400000)
    const job = this.db.prepare('SELECT * FROM jobs ORDER BY id LIMIT 1').get()
    if (!job) return false
    await send(job.body)
    this.db.prepare('DELETE FROM jobs WHERE id=?').run(job.id)
    return true
  }
}
module.exports = {snapshot, Queue}
