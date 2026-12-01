import { createHash } from 'node:crypto'
import { readdir, readFile, writeFile } from 'node:fs/promises'

const dist = new URL('../dist/', import.meta.url)
const assets = (await readdir(new URL('assets/', dist))).map(name => '/assets/' + name).sort()
const files = ['/index.html', '/manifest.webmanifest', '/icons/mel-192.png', '/icons/mel-512.png', '/mel.svg', '/mel.glb', ...assets]
const source = await readFile(new URL('./worker.js', import.meta.url), 'utf8')
const hash = createHash('sha256').update(source)
for (const file of files) hash.update(await readFile(new URL(file.slice(1), dist)))
const version = 'cleaner-shell-' + hash.digest('hex').slice(0, 16)
await writeFile(new URL('sw.js', dist), 'const CACHE = ' + JSON.stringify(version) +
  '\nconst SHELL = ' + JSON.stringify(files) + '\n' + source)

