// Dev only: once `next dev` answers, request the main routes one after another so their first
// (slow) compile happens in the background instead of on the first click. Failures are ignored.
const http = require('http')

const PORT = process.env.PORT || 3000
const ROUTES = [
  '/api/mithril/auth/session',
  '/api/mithril/user/preferences',
  '/', '/projects', '/mithril/login', '/mithril', '/mithril/video', '/mithril/new-project',
]

function get(path) {
  return new Promise((resolve) => {
    const req = http.get({ host: 'localhost', port: PORT, path, timeout: 180000 }, (res) => {
      res.resume()
      res.on('end', () => resolve(res.statusCode))
    })
    req.on('error', () => resolve(0))
    req.on('timeout', () => { req.destroy(); resolve(0) })
  })
}

async function waitForServer() {
  // A cold `next dev` can take five minutes to answer the first request.
  for (let i = 0; i < 600; i++) {
    if (await get('/api/mithril/auth/session')) return true
    await new Promise((r) => setTimeout(r, 1000))
  }
  return false
}

;(async () => {
  if (!(await waitForServer())) return
  for (const route of ROUTES) {
    const started = Date.now()
    const status = await get(route)
    console.log(`[warmup] ${route} -> ${status} (${Math.round((Date.now() - started) / 100) / 10}s)`)
  }
})()
