import 'server-only'
import { existsSync, readFileSync } from 'node:fs'
import { resolve } from 'node:path'
import { parseEnv } from 'node:util'

const rootEnv = resolve(process.cwd(), '../../.env')
if (existsSync(rootEnv)) {
  const config = parseEnv(readFileSync(rootEnv, 'utf8'))
  for (const name of ['APP_ENV', 'APP_ORIGIN', 'INTERNAL_API_URL', 'API_SERVICE_TOKEN',
    'COOKIE_SECURE', 'TRUSTED_CLIENT_IP_HEADER', 'ALLOW_DEV_REQUEST_ORIGIN']) {
    if (process.env[name] === undefined && config[name] !== undefined) process.env[name] = config[name]
  }
}

export const SESSION_COOKIE = 'capstone_session'

export async function backend(path: string, options: RequestInit = {}) {
  const url = process.env.INTERNAL_API_URL || 'http://127.0.0.1:8000'
  const headers = new Headers(options.headers)
  const token = process.env.API_SERVICE_TOKEN
  if (token) headers.set('X-Service-Token', token)
  return fetch(url.replace(/\/$/, '') + path, {
    ...options, headers, cache: 'no-store', redirect: 'error',
    signal: options.signal ?? AbortSignal.timeout(40_000),
  })
}
