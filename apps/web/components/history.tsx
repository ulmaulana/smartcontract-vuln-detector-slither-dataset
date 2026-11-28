'use client'

import { ArrowLeft, ArrowRight, FilePlus2, Search } from 'lucide-react'
import Link from 'next/link'
import { useEffect, useState, type FormEvent } from 'react'
import { SignInRequired } from '@/components/app-shell'
import { errorMessage, formatDate, jobNames, labels, request } from '@/lib/client'
import type { HistoryResponse } from '@/lib/types'

export function History() {
  return <SignInRequired><HistoryList /></SignInRequired>
}

function HistoryList() {
  const [data, setData] = useState<HistoryResponse | null>(null)
  const [page, setPage] = useState(1)
  const [query, setQuery] = useState('')
  const [failure, setFailure] = useState('')
  const [pending, setPending] = useState(true)
  const [attempt, setAttempt] = useState(0)

  useEffect(() => {
    const controller = new AbortController()
    const params = new URLSearchParams(query)
    params.set('page', String(page))
    request<HistoryResponse>('analyses?' + params, { signal: controller.signal })
      .then((result) => { setData(result); setFailure('') })
      .catch((error) => { if (!controller.signal.aborted) { setFailure(errorMessage(error)); setData(null) } })
      .finally(() => { if (!controller.signal.aborted) setPending(false) })
    return () => controller.abort()
  }, [query, page, attempt])

  function filter(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    const params = new URLSearchParams()
    const fields = new FormData(event.currentTarget)
    fields.forEach((value, key) => { if (value) params.set(key, String(value)) })
    setPending(true)
    setPage(1)
    setQuery(params.toString())
    setAttempt((value) => value + 1)
  }

  return <section className="content-page">
    <header className="page-heading">
      <div><h1>Riwayat analisis</h1><p>Buka kode dan hasil yang tersimpan di akunmu.</p></div>
      <Link className="button primary" href="/analysis"><FilePlus2 size={17} /> Kontrak baru</Link>
    </header>
    <form className="filter-bar" onSubmit={filter}>
      <label>Nama file<input name="q" placeholder="Cari nama kontrak" maxLength={160} /></label>
      <label>Status<select name="status"><option value="">Semua status</option>
        {Object.entries(jobNames).map(([key, text]) => <option key={key} value={key}>{text}</option>)}
      </select></label>
      <label>Kategori terdeteksi<select name="label"><option value="">Semua kategori</option>
        {labels.map((label) => <option key={label}>{label}</option>)}
      </select></label>
      <label>Dari tanggal WIB<input name="date_from" type="date" /></label>
      <label>Sampai tanggal WIB<input name="date_to" type="date" /></label>
      <button className="button"><Search size={16} /> Cari</button>
    </form>
    {failure && <p className="error-message" role="alert">{failure}</p>}
    {pending && <p className="muted" role="status">Memuat riwayat…</p>}
    {!pending && data && (data.items.length === 0 ?
      <div className="result-empty"><h3>{query ? 'Tidak ada hasil yang cocok' : 'Belum ada analisis tersimpan'}</h3></div>
      : <>
        <div className="data-table-wrap">
          <table className="data-table">
            <thead><tr><th>File</th><th>Waktu WIB</th><th>Status deteksi</th><th>Terdeteksi</th></tr></thead>
            <tbody>{data.items.map((item) => <tr key={item.id}>
              <th scope="row"><Link href={'/analysis/' + item.id} className="table-link">{item.filename}</Link></th>
              <td><time dateTime={item.created_at}>{formatDate(item.created_at)}</time></td>
              <td><span className="status-tag">{jobNames[item.classification_status]}</span></td>
              <td className="mono">{item.classification_status === 'completed' ? item.detected_count : '-'}</td>
            </tr>)}</tbody>
          </table>
        </div>
        <div className="pagination">
          <button className="button" aria-label="Halaman sebelumnya" disabled={page <= 1}
            onClick={() => { setPending(true); setPage(page - 1) }}><ArrowLeft size={15} /></button>
          <span>Halaman {page} dari {Math.ceil(data.total / data.limit)} · {data.total} hasil</span>
          <button className="button" aria-label="Halaman selanjutnya" disabled={page * data.limit >= data.total}
            onClick={() => { setPending(true); setPage(page + 1) }}><ArrowRight size={15} /></button>
        </div>
      </>)}
  </section>
}
