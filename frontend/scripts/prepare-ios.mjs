import { readFile, writeFile } from 'node:fs/promises'

const appId = process.env.CLEANER_IOS_BUNDLE_ID
const address = process.env.VITE_CLEANER_API_ORIGIN
if (!appId || !/^[a-zA-Z][a-zA-Z0-9-]*(\.[a-zA-Z][a-zA-Z0-9-]*)+$/.test(appId)) {
  throw new Error('Set CLEANER_IOS_BUNDLE_ID to the Apple Bundle ID.')
}
const url = new URL(address ?? '')
if (url.protocol !== 'https:' || url.username || url.password || url.origin !== address) {
  throw new Error('Set VITE_CLEANER_API_ORIGIN to an HTTPS origin without a trailing slash.')
}
const config = new URL('../capacitor.config.json', import.meta.url)
const value = JSON.parse(await readFile(config, 'utf8'))
await writeFile(config, JSON.stringify({ ...value, appId }, null, 2) + '\n')
