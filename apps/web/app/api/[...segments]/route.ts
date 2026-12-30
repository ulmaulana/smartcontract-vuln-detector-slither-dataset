import { isIP } from 'node:net'
import { NextResponse, type NextRequest } from 'next/server'
import { backend, SESSION_COOKIE } from '@/lib/server'

export const runtime = 'nodejs'
export const dynamic = 'force-dynamic'

const id = '[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}'
const routes = [
  ['POST', /^auth\/(?:register|login|logout|change-password)$/],
  ['GET', /^auth\/me$/],
  ['PATCH', /^auth\/me$/],
  ['GET', /^models\/current$/],
  ['GET', new RegExp('^analyses(?:/' + id + ')?$')],
  ['POST', new RegExp('^analyses(?:/' + id + '/(?:rerun|explanations(?:/retry)?))?$')],
  ['GET', new RegExp('^evaluations(?:/' + id + '|/reviews)?$')],
  ['POST', /^evaluations\/(?:import|rag-reviews|uat-reviews)$/],
] as const

const loopbackHosts = ['localhost', '127.0.0.1', '[::1]']

type Context = { params: Promise<{ segments: string[] }> }
const noCache = { 'Cache-Control': 'no-store' }

function failure(status: number, code: string, message: string) {
  return NextResponse.json({ code, message }, { status, headers: noCache })
}

async function boundedBody(request: NextRequest, limit: number) {
  const reader = request.body?.getReader()
  if (!reader) return undefined
  let size = 0
  const chunks: Uint8Array[] = []
  try {
    while (true) {
      const { value, done } = await reader.read()
      if (done) break
      size += value.byteLength
      if (size > limit) {
        await reader.cancel()
        return null
      }
      chunks.push(value)
    }
  } finally {
    reader.releaseLock()
  }
  const body = new Uint8Array(size)
  let offset = 0
  for (const chunk of chunks) {
    body.set(chunk, offset)
    offset += chunk.byteLength
  }
  return body
}

async function proxy(request: NextRequest, context: Context) {
  const parts = (await context.params).segments
  const path = parts.join('/')
  const method = request.method
  if (!parts.every((part) => /^[a-z0-9-]+$/.test(part)) ||
      !routes.some(([verb, expr]) => method === verb && expr.test(path))) {
    return failure(404, 'route_not_found', 'Endpoint tidak ditemukan')
  }
  const mutation = method !== 'GET'
  const appOrigin = process.env.APP_ORIGIN || 'http://localhost:3000'
  const secure = process.env.COOKIE_SECURE !== 'false' && appOrigin.startsWith('https:')
  const configured = new URL(appOrigin)
  const trustedOrigins = new Set([configured.origin])
  if (process.env.APP_ENV !== 'production') {
    // localhost, 127.0.0.1, dan [::1] adalah mesin yang sama; Next.js mencetak 127.0.0.1 sebagai alamat lokal.
    if (loopbackHosts.includes(configured.hostname)) {
      const port = configured.port ? ':' + configured.port : ''
      for (const host of loopbackHosts) trustedOrigins.add(configured.protocol + '//' + host + port)
    }
    if (process.env.ALLOW_DEV_REQUEST_ORIGIN === 'true') trustedOrigins.add(request.nextUrl.origin)
  }
  if (mutation && !trustedOrigins.has(request.headers.get('origin') || '')) {
    return failure(403, 'invalid_origin', 'Asal permintaan tidak sesuai')
  }
  const headers = new Headers()
  const session = request.cookies.get(SESSION_COOKIE)?.value
  if (session) headers.set('Authorization', 'Bearer ' + session)
  const ipHeader = process.env.TRUSTED_CLIENT_IP_HEADER
  if (!ipHeader && process.env.APP_ENV === 'production') {
    // Tanpa alamat pengunjung, batas percobaan login per alamat tidak bisa diterapkan.
    console.error('TRUSTED_CLIENT_IP_HEADER wajib diisi pada production (Netlify: x-nf-client-connection-ip)')
    return failure(503, 'service_misconfigured', 'Layanan belum dikonfigurasi dengan lengkap')
  }
  const address = ipHeader ? request.headers.get(ipHeader)?.split(',')[0]?.trim() : undefined
  if (address && isIP(address)) headers.set('X-Client-IP', address)
  const key = request.headers.get('idempotency-key')
  if (key) headers.set('Idempotency-Key', key)
  const contentType = request.headers.get('content-type') || ''
  let body: Uint8Array<ArrayBuffer> | undefined
  if (mutation && request.body) {
    const maxBytes = path === 'evaluations/import' ? 20 * 1024 * 1024 :
      path === 'analyses' ? 7 * 1024 * 1024 : 16 * 1024
    if (Number(request.headers.get('content-length') || 0) > maxBytes) {
      return failure(413, 'body_too_large', 'Ukuran permintaan melebihi batas')
    }
    try {
      const buffered = await boundedBody(request, maxBytes)
      if (buffered === null) return failure(413, 'body_too_large', 'Ukuran permintaan melebihi batas')
      if (buffered?.byteLength) {
        if (!/^application\/json(?:;|$)/i.test(contentType)) {
          return failure(415, 'invalid_content_type', 'Permintaan harus berformat JSON')
        }
        body = buffered
        headers.set('Content-Type', 'application/json')
      }
    } catch {
      return failure(400, 'invalid_request_body', 'Permintaan tidak bisa dibaca')
    }
  }

  try {
    const response = await backend('/v1/' + path + request.nextUrl.search, { method, body, headers })
    const content = response.status === 204 ? null : await response.json()
    const cookie = { httpOnly: true, secure, sameSite: 'lax', path: '/' } as const
    if (path === 'auth/login' && response.ok) {
      const result = NextResponse.json(content.user, { headers: noCache })
      // Tanpa "Ingat saya", cookie tidak diberi Expires sehingga hilang saat browser ditutup.
      result.cookies.set(SESSION_COOKIE, content.token,
        content.remember ? { ...cookie, expires: new Date(content.expires_at) } : cookie)
      return result
    }
    const outgoing = new Headers(noCache)
    const retryAfter = response.headers.get('retry-after')
    if (retryAfter) outgoing.set('Retry-After', retryAfter)
    const result = response.status === 204
      ? new NextResponse(null, { status: 204, headers: outgoing })
      : NextResponse.json(content, { status: response.status, headers: outgoing })
    if (path === 'auth/logout' && (response.ok || response.status === 401)) {
      result.cookies.set(SESSION_COOKIE, '', { ...cookie, expires: new Date(0) })
    }
    const renewed = path === 'auth/me' && method === 'GET' && response.ok
      ? Date.parse(response.headers.get('x-session-expires') || '') : NaN
    if (session && Number.isFinite(renewed)) {
      result.cookies.set(SESSION_COOKIE, session, { ...cookie, expires: new Date(renewed) })
    }
    return result
  } catch {
    return failure(503, 'api_unavailable', 'Layanan analisis belum bisa dihubungi')
  }
}

export const GET = proxy
export const POST = proxy
export const PATCH = proxy
