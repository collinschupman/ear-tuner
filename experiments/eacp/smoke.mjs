import { execFile } from 'node:child_process'
import { promisify } from 'node:util'
import { preview } from 'vite'

const settings = {
  enabled: false,
  separate_channels: false,
  left_mode: 2,
  left_level: 1,
  right_mode: 2,
  right_level: 1,
}

let requested = false
const ui = await preview({
  configFile: false,
  build: { outDir: 'dist-web' },
  preview: { host: '127.0.0.1', port: 5173, strictPort: true },
  plugins: [
    {
      name: 'offline-settings',
      configurePreviewServer(server) {
        server.middlewares.use('/api/ear-tuner', (request, response) => {
          if (request.method !== 'GET') {
            response.writeHead(405).end()
            return
          }
          requested = true
          response.setHeader('Content-Type', 'application/json')
          response.end(JSON.stringify(settings))
        })
      },
    },
  ],
})
try {
  const { stdout } = await promisify(execFile)(
    process.argv[2] ?? './tmp/gui/desktop',
    ['--smoke'],
    { timeout: 15000 },
  )
  if (!requested || !stdout.includes('Ear Tuner controls rendered')) {
    throw new Error('The native window did not load the settings and controls')
  }
  console.log(stdout.trim())
} finally {
  await ui.close()
}
