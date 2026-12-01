import assert from 'node:assert/strict'
import { readFileSync } from 'node:fs'
import test from 'node:test'
import vm from 'node:vm'

const worker = readFileSync(new URL('../frontend/scripts/worker.js', import.meta.url), 'utf8')

function loadWorker({ clients = {}, cache = {}, fetch = () => {} } = {}) {
  const handlers = new Map()
  const shown = []
  vm.runInNewContext(worker, {
    CACHE: 'cleaner-shell-test',
    SHELL: ['/index.html', '/assets/app.js'],
    URL, fetch,
    caches: { open: async () => cache },
    self: {
      addEventListener: (event, handler) => handlers.set(event, handler),
      location: { origin: 'https://cleaner.example' },
      clients,
      registration: { showNotification: async (title, options) => shown.push({ title, options }) },
    },
  })
  function dispatch(type, event) {
    let result
    handlers.get(type)({ ...event, waitUntil: promise => { result = promise },
      respondWith: promise => { result = promise } })
    return result
  }
  return { dispatch, shown }
}

test('offline navigation serves the app shell while API requests bypass service worker', async () => {
  const { dispatch } = loadWorker({
    cache: { match: async url => url },
    fetch: async () => { throw new Error('offline') },
  })
  assert.equal(await dispatch('fetch', { request: {
    method: 'GET', url: 'https://cleaner.example/settings', mode: 'navigate',
  } }), '/index.html')
  assert.equal(dispatch('fetch', { request: { method: 'GET', url: 'https://cleaner.example/api/v1/me' } }), undefined)
})

test('push renders a notification and its click navigates an existing window to Today', async () => {
  const actions = []
  const { dispatch, shown } = loadWorker({
    clients: {
      matchAll: async () => [{
        url: 'https://cleaner.example/settings',
        navigate: async url => {
          actions.push(url)
          return { focus: async () => actions.push('focus') }
        },
      }],
    },
  })
  await dispatch('push', { data: { json: () => ({ title: 'Мел', body: 'Тест', tag: 'test' }) } })
  assert.equal(shown[0].title, 'Мел')
  assert.equal(shown[0].options.data.url, '/today')
  await dispatch('notificationclick', { notification: { close: () => actions.push('close') } })
  assert.deepEqual(actions, ['close', 'https://cleaner.example/today', 'focus'])
})

