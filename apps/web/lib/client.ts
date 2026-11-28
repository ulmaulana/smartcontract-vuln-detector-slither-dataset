export class ApiError extends Error {
  constructor(public status: number, public code: string, message: string) { super(message) }
}

export async function request<T>(path: string, init: RequestInit = {}): Promise<T> {
  const headers = new Headers(init.headers)
  if (init.body) headers.set('Content-Type', 'application/json')
  const response = await fetch('/api/' + path, {
    ...init, headers, cache: 'no-store', credentials: 'same-origin',
  })
  if (response.status === 204) return undefined as T
  const data = await response.json()
  if (!response.ok) throw new ApiError(response.status, data.code, data.message || 'Permintaan gagal')
  return data as T
}

export function errorMessage(error: unknown) {
  return error instanceof ApiError ? error.message : 'Koneksi terputus. Coba lagi.'
}

export const labels = [
  'access_control', 'arithmetic', 'other', 'reentrancy', 'unchecked_calls',
  'locked_ether', 'bad_randomness', 'double_spending',
]

export const jobNames: Record<string, string> = {
  queued: 'Dalam antrean', processing: 'Sedang diproses', completed: 'Selesai', failed: 'Gagal',
}

const timestamp = new Intl.DateTimeFormat('id-ID', {
  dateStyle: 'medium', timeStyle: 'short', timeZone: 'Asia/Jakarta',
})
export function formatDate(value: string) { return timestamp.format(new Date(value)) }

export function formatScore(value: number, digits = 3) {
  return value.toLocaleString('id-ID', { minimumFractionDigits: digits, maximumFractionDigits: digits })
}

export function formatPercent(value: number | null | undefined) {
  return value == null ? '-' : value.toLocaleString('id-ID', { style: 'percent', maximumFractionDigits: 1 })
}
