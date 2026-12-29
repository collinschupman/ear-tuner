import react from '@vitejs/plugin-react'
import { readFile, writeFile } from 'node:fs/promises'
import { createRequire } from 'node:module'
import { dirname, join } from 'node:path'
import { fileURLToPath } from 'node:url'
import { build } from 'vite'

const [input, output] = process.argv.slice(2)
if (!input || !output?.endsWith('.html')) {
  throw new Error(
    'Usage: node scripts/build_listening_lab.mjs stimuli.json study.html',
  )
}
const bank = JSON.parse(await readFile(input, 'utf8'))
if (
  bank.version !== 1 ||
  bank.check.length !== 2 ||
  bank.words.length !== 9 ||
  bank.steps.length !== 9 ||
  bank.pairs.length !== 4
) {
  throw new Error('Expected a complete listening_lab.py stimulus bank')
}
const root = fileURLToPath(new URL('../', import.meta.url))
const result = await build({
  root,
  configFile: false,
  publicDir: false,
  plugins: [react()],
  define: { 'process.env.NODE_ENV': JSON.stringify('production') },
  build: {
    write: false,
    target: 'es2020',
    lib: {
      entry: join(root, 'src/frontend/listening-lab/main.tsx'),
      formats: ['iife'],
      name: 'EarTunerLab',
    },
  },
})
const files = [result].flat().flatMap((bundle) => bundle.output)
const js = files.find((f) => f.type === 'chunk')
const css = files.find((f) => f.type === 'asset' && f.fileName.endsWith('.css'))
if (
  files.length !== 2 ||
  !js ||
  !css ||
  js.imports.length ||
  js.dynamicImports.length
) {
  throw new Error(
    'The study must have a single standalone script and stylesheet',
  )
}

const require = createRequire(import.meta.url)
const fromReactDOM = createRequire(require.resolve('react-dom'))
const licenses = await Promise.all(
  ['react', 'react-dom', 'scheduler'].map((name) =>
    readFile(
      join(dirname(fromReactDOM.resolve(`${name}/package.json`)), 'LICENSE'),
      'utf8',
    ),
  ),
)
const notices = [
  await readFile(join(root, 'LICENSE'), 'utf8'),
  'React, React DOM and Scheduler',
  ...new Set(licenses),
]
const html = `<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<meta http-equiv="Content-Security-Policy" content="default-src 'none'; script-src 'unsafe-inline'; style-src 'unsafe-inline'; media-src data:">
<title>Ear Tuner | Listening lab</title>
<style>${css.source}</style>
</head>
<body>
<div id="lab"><noscript>Enable JavaScript to start the offline listening lab.</noscript></div>
<script>const listeningBank=${JSON.stringify(bank).replaceAll('<', '\\u003c')};</script>
<script>${js.code.replaceAll('</script', '<\\/script')}</script>
<!-- ${notices.join('\n\n')} -->
</body>
</html>`
await writeFile(output, html)
console.log(
  `Wrote ${output} (${(Buffer.byteLength(html) / 1048576).toFixed(1)} MiB)`,
)
