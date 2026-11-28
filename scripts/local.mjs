import { spawn, spawnSync } from 'node:child_process'
import { createHash } from 'node:crypto'
import { copyFileSync, existsSync, readFileSync, writeFileSync } from 'node:fs'
import { connect, createServer } from 'node:net'
import { join } from 'node:path'
import { createInterface } from 'node:readline'
import { setTimeout as delay } from 'node:timers/promises'
import { fileURLToPath } from 'node:url'

const root = fileURLToPath(new URL('../', import.meta.url))
const apiDir = join(root, 'apps', 'api')
const webDir = join(root, 'apps', 'web')
const windows = process.platform === 'win32'
const venvBin = join(root, '.venv', windows ? 'Scripts' : 'bin')
const python = join(venvBin, windows ? 'python.exe' : 'python')
const chroma = join(venvBin, windows ? 'chroma.exe' : 'chroma')
const next = join(webDir, 'node_modules', 'next', 'dist', 'bin', 'next')
const depsStamp = join(root, '.venv', 'capstone-deps.json')
const XGBOOST = 'xgboost==3.0.5'
const TORCH = 'torch==2.8.0'

const active = new Set()
const stop = new AbortController()
let interrupted = false

for (const name of ['SIGINT', 'SIGTERM']) {
  process.once(name, () => {
    interrupted = true
    stop.abort()
  })
}

function launch(name, command, args, { cwd = root, env = process.env, hide } = {}) {
  const stdio = ['inherit', hide ? 'pipe' : 'inherit', 'inherit']
  const child = spawn(command, args, { cwd, env, stdio, windowsHide: true })
  if (hide) createInterface({ input: child.stdout }).on('line', (line) => { if (!hide.test(line)) console.log(line) })
  const done = new Promise((resolve) => {
    child.once('error', (error) => resolve({ error }))
    child.once('exit', (code, signal) => resolve({ code, signal }))
  })
  const task = { name, child, done }
  active.add(task)
  void done.then(() => active.delete(task))
  return task
}

function message(task, result) {
  if (result.error) return task.name + ' gagal dimulai (' + result.error.code + ').'
  return task.name + ' berhenti (kode ' + (result.code ?? result.signal ?? '?') + ').'
}

async function run(command, args, label, options) {
  stop.signal.throwIfAborted()
  const task = launch(label, command, args, options)
  const abort = () => task.child.kill()
  stop.signal.addEventListener('abort', abort, { once: true })
  try {
    const result = await task.done
    stop.signal.throwIfAborted()
    if (result.code !== 0) throw new Error(message(task, result))
  } finally {
    stop.signal.removeEventListener('abort', abort)
  }
}

function service(name, command, args, options) {
  stop.signal.throwIfAborted()
  const task = launch(name, command, args, options)
  void task.done.then((result) => {
    if (!stop.signal.aborted) stop.abort(new Error(message(task, result)))
  })
}

function findPython() {
  const candidates = process.env.CAPSTONE_PYTHON
    ? [[process.env.CAPSTONE_PYTHON]]
    : windows ? [['py', '-3.13'], ['python']] : [['python3.13'], ['python3'], ['python']]
  for (const [command, ...args] of candidates) {
    const result = spawnSync(command, [...args, '--version'], { encoding: 'utf8', timeout: 8000, windowsHide: true })
    if (result.status === 0 && /^Python 3\.13\./m.test(result.stdout + result.stderr)) return [command, ...args]
  }
  throw new Error('Python 3.13 tidak ditemukan. Pasang Python 3.13 atau isi CAPSTONE_PYTHON dengan path executable.')
}

function loopback(name, fallback) {
  let url
  try {
    url = new URL(process.env[name] || fallback)
  } catch {
    throw new Error(name + ' harus berupa URL HTTP lokal.')
  }
  if (url.protocol !== 'http:' || !['localhost', '127.0.0.1'].includes(url.hostname)
      || !url.port || url.pathname !== '/' || url.username || url.password || url.search || url.hash) {
    throw new Error(name + ' harus berupa URL HTTP localhost dengan port eksplisit, misalnya ' + fallback)
  }
  return url
}

async function assertFree(port, label) {
  // Pemeriksaan bind saja tidak cukup di Windows: server lain yang bind 0.0.0.0 tidak menghalangi bind 127.0.0.1.
  const listening = await new Promise((resolve) => {
    const socket = connect({ host: '127.0.0.1', port: Number(port) })
    socket.setTimeout(1000)
    socket.once('connect', () => { socket.destroy(); resolve(true) })
    socket.once('timeout', () => { socket.destroy(); resolve(false) })
    socket.once('error', () => resolve(false))
  })
  const hint = 'Port ' + port + ' untuk ' + label + ' sedang dipakai proses lain. '
    + 'Hentikan pnpm dev yang masih berjalan di terminal lain (Ctrl+C), lalu coba lagi.'
  if (listening) throw new Error(hint)
  await new Promise((resolve, reject) => {
    const socket = createServer()
    socket.once('error', () => reject(new Error(hint)))
    socket.listen({ host: '127.0.0.1', port: Number(port), exclusive: true }, () => socket.close(resolve))
  })
}

async function ready(label, url, headers) {
  const until = Date.now() + 90000
  while (Date.now() < until) {
    stop.signal.throwIfAborted()
    const signal = AbortSignal.any([stop.signal, AbortSignal.timeout(10000)])
    try {
      const response = await fetch(url, { headers, signal, redirect: 'error' })
      await response.body?.cancel()
      if (response.ok) return
    } catch {
      stop.signal.throwIfAborted()
    }
    await delay(350, undefined, { signal: stop.signal })
  }
  throw new Error(label + ' belum siap setelah 90 detik. Periksa pesan proses di terminal ini.')
}

function webEnvironment() {
  const env = { ...process.env, NEXT_TELEMETRY_DISABLED: '1' }
  delete env.DEEPSEEK_API_KEY
  delete env.POSTGRES_PASSWORD
  delete env.DATABASE_URL
  return env
}

function digest(...parts) {
  const hash = createHash('sha256')
  for (const part of parts) hash.update(part)
  return hash.digest('hex')
}

// Pasang dependensi Python hanya bila venv belum ada atau berkas requirements berubah.
async function ensureBackend(withRag) {
  if (!existsSync(python)) {
    const [command, ...args] = findPython()
    await run(command, [...args, '-m', 'venv', join(root, '.venv')], 'Pembuatan virtual environment')
  }
  let stamp = {}
  try { stamp = JSON.parse(readFileSync(depsStamp, 'utf8')) } catch { /* belum pernah dipasang lewat launcher */ }
  const pip = [python, ['-m', 'pip', 'install', '--disable-pip-version-check', '-q']]
  const base = digest(readFileSync(join(apiDir, 'requirements.in')), XGBOOST)
  if (stamp.base !== base) {
    console.log('Memasang dependensi backend…')
    await run(pip[0], [...pip[1], '-r', join(apiDir, 'requirements.in')], 'Instalasi backend')
    await run(pip[0], [...pip[1], '--no-deps', XGBOOST], 'Instalasi XGBoost')
    stamp.base = base
    writeFileSync(depsStamp, JSON.stringify(stamp))
  }
  const rag = digest(readFileSync(join(apiDir, 'requirements-rag.in')), TORCH)
  if (withRag && stamp.rag !== rag) {
    console.log('Memasang dependensi penjelasan (RAG)…')
    const cpuIndex = process.platform === 'darwin' ? [] : ['--index-url', 'https://download.pytorch.org/whl/cpu']
    await run(pip[0], [...pip[1], ...cpuIndex, TORCH], 'Instalasi PyTorch CPU')
    await run(pip[0], [...pip[1], '-r', join(apiDir, 'requirements-rag.in')], 'Instalasi RAG')
    stamp.rag = rag
    writeFileSync(depsStamp, JSON.stringify(stamp))
  }
}

async function dev(withRag) {
  const app = loopback('APP_ORIGIN', 'http://localhost:3000')
  const api = loopback('INTERNAL_API_URL', 'http://127.0.0.1:8000')
  process.env.APP_ORIGIN = app.origin
  process.env.INTERNAL_API_URL = 'http://127.0.0.1:' + api.port
  if (app.port === api.port) throw new Error('Port web dan API harus berbeda.')

  const chromaHost = (process.env.CHROMA_HOST || '127.0.0.1').trim()
  const localChroma = ['127.0.0.1', 'localhost'].includes(chromaHost)
  const chromaPort = process.env.CHROMA_PORT || '8001'
  if (withRag) {
    if (!/^\d+$/.test(chromaPort) || Number(chromaPort) < 1 || Number(chromaPort) > 65535) {
      throw new Error('CHROMA_PORT harus berupa nomor port dari 1 sampai 65535.')
    }
    if (localChroma && ['true', '1'].includes((process.env.CHROMA_SSL || '').toLowerCase())) {
      throw new Error('Gunakan CHROMA_SSL=false untuk ChromaDB lokal yang dijalankan aplikasi.')
    }
    if (localChroma && [Number(api.port), Number(app.port)].includes(Number(chromaPort))) {
      throw new Error('Port ChromaDB harus berbeda dari port web dan API.')
    }
  }
  await assertFree(app.port, 'web')
  await assertFree(api.port, 'API')
  if (withRag && localChroma) await assertFree(chromaPort, 'ChromaDB')

  if (!existsSync(next)) {
    const pnpm = process.env.npm_execpath
    if (!pnpm) throw new Error('Dependensi web belum terpasang. Jalankan pnpm install, lalu pnpm dev.')
    console.log('Memasang dependensi web…')
    await run(process.execPath, [pnpm, 'install', '--frozen-lockfile'], 'Instalasi web')
  }
  await ensureBackend(withRag)

  console.log('Menyiapkan schema PostgreSQL…')
  await run(python, ['-m', 'alembic', 'upgrade', 'head'], 'Migrasi PostgreSQL', { cwd: apiDir })
  if (withRag && localChroma) {
    process.env.CHROMA_HOST = '127.0.0.1'
    service('ChromaDB', chroma, ['run', '--host', '127.0.0.1', '--port', chromaPort, '--path', join(root, 'data', 'chroma')], {
      env: { ...webEnvironment(), ANONYMIZED_TELEMETRY: 'false' },
    })
    await ready('ChromaDB', 'http://127.0.0.1:' + chromaPort + '/api/v2/heartbeat')
  }
  service('FastAPI', python, ['-u', '-m', 'uvicorn', 'capstone_api.main:app', '--host', '127.0.0.1', '--port', api.port, '--no-access-log'], { cwd: apiDir })
  service('Worker', python, ['-u', '-m', 'capstone_api.worker'], {
    cwd: apiDir,
    env: { ...process.env, HF_HOME: process.env.HF_HOME || join(root, 'data', 'huggingface'), ANONYMIZED_TELEMETRY: 'false' },
  })
  const headers = process.env.API_SERVICE_TOKEN ? { 'X-Service-Token': process.env.API_SERVICE_TOKEN } : undefined
  await ready('API dan worker', process.env.INTERNAL_API_URL + '/health/ready', headers)
  // Next.js mencetak alamat bind 127.0.0.1; sembunyikan agar hanya APP_ORIGIN yang terlihat.
  service('Next.js', process.execPath, [next, 'dev', '--hostname', '127.0.0.1', '--port', app.port], {
    cwd: webDir, env: webEnvironment(), hide: /^\s*-\s*(Local|Network):/,
  })
  await ready('Next.js', app.origin + '/analysis')
  console.log('\nAplikasi siap. Buka ' + app.origin + ' — tekan Ctrl+C untuk berhenti.\n')
  await new Promise((resolve) => {
    if (stop.signal.aborted) resolve()
    else stop.signal.addEventListener('abort', resolve, { once: true })
  })
  stop.signal.throwIfAborted()
}

try {
  const envFile = join(root, '.env')
  if (!existsSync(envFile)) copyFileSync(join(root, '.env.example'), envFile)
  process.loadEnvFile(envFile)
  const withRag = Boolean(process.env.DEEPSEEK_API_KEY?.trim())
  if (process.argv[2] === 'dev') await dev(withRag)
  else throw new Error('Jalankan pnpm dev.')
} catch (error) {
  if (!interrupted) {
    console.error('\n' + (stop.signal.reason?.message ?? error.message))
    process.exitCode = 1
  }
} finally {
  stop.abort()
  await Promise.all([...active].map(async ({ child, done }) => {
    child.kill()
    const timer = setTimeout(() => child.kill('SIGKILL'), 4000)
    timer.unref()
    try { await done }
    finally { clearTimeout(timer) }
  }))
}
