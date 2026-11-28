'use client'

import { ArrowLeft, ArrowRight, FileUp } from 'lucide-react'
import { useEffect, useState, type ChangeEvent, type FormEvent } from 'react'
import { SignInRequired, useSession } from '@/components/app-shell'
import { errorMessage, formatDate, formatPercent, formatScore, request } from '@/lib/client'
import type { ReviewSummary, RunDetail, RunSummary, SystemMetrics } from '@/lib/evaluation-types'

const systems = [
  ['capstone', 'Capstone'],
  ['eh', 'Ethical Hacking'],
] as const

export function Reports({ comparison = false }: { comparison?: boolean }) {
  return <SignInRequired><ReportContent comparison={comparison} /></SignInRequired>
}

function ReportContent({ comparison }: { comparison: boolean }) {
  const { user } = useSession()
  const researcher = user?.role === 'researcher'
  const [runs, setRuns] = useState<RunSummary[]>([])
  const [selection, select] = useState('')
  const [latest, setLatest] = useState<RunDetail | null>(null)
  const [busy, setBusy] = useState(true)
  const [detailBusy, setDetailBusy] = useState(false)
  const [error, setError] = useState('')
  const [runPage, setRunPage] = useState(1)
  const [runTotal, setRunTotal] = useState(0)
  const [samplePage, setSamplePage] = useState(1)
  const [generation, refresh] = useState(0)
  const [importing, setImporting] = useState(false)
  const [importStatus, setImportStatus] = useState('')

  useEffect(() => {
    const controller = new AbortController()
    request<{ items: RunSummary[]; total: number }>('evaluations?page=' + runPage, { signal: controller.signal })
      .then((data) => {
        setRuns(data.items)
        setRunTotal(data.total)
        select((current) => data.items.some((item) => item.id === current) ? current : data.items[0]?.id ?? '')
        setError('')
      })
      .catch((failure) => { if (!controller.signal.aborted) setError(errorMessage(failure)) })
      .finally(() => { if (!controller.signal.aborted) setBusy(false) })
    return () => controller.abort()
  }, [generation, runPage])

  useEffect(() => {
    if (!selection) return
    const controller = new AbortController()
    request<RunDetail>('evaluations/' + selection + '?page=' + samplePage, { signal: controller.signal })
      .then((run) => { setLatest(run); setError('') })
      .catch((failure) => { if (!controller.signal.aborted) setError(errorMessage(failure)) })
      .finally(() => { if (!controller.signal.aborted) setDetailBusy(false) })
    return () => controller.abort()
  }, [selection, samplePage, generation])

  async function importFile(event: ChangeEvent<HTMLInputElement>) {
    const file = event.currentTarget.files?.[0]
    event.currentTarget.value = ''
    if (!file) return
    if (file.size > 20 * 1024 * 1024) { setImportStatus('Paket melebihi 20 MiB. Gunakan CLI untuk impor.'); return }
    setImporting(true)
    setImportStatus('')
    try {
      const result = await request<RunSummary>('evaluations/import', { method: 'POST', body: await file.text() })
      setImportStatus('Laporan tersimpan. Publikasi dapat diatur melalui CLI.')
      select(result.id)
      setSamplePage(1)
      setRunPage(1)
      refresh((value) => value + 1)
    } catch (failure) { setImportStatus(errorMessage(failure)) }
    finally { setImporting(false) }
  }

  const current = latest?.id === selection ? latest : null
  return <section className="content-page">
    <header className="page-heading">
      <div><h1>{comparison ? 'Perbandingan sistem' : 'Evaluasi'}</h1>
        <p>{comparison ? 'Capstone dan Ethical Hacking pada kontrak uji yang sama.' : 'Metrik deteksi, penilaian RAG, dan penerimaan pengguna.'}</p></div>
      {researcher && <label className="button">
        <FileUp size={16} /> {importing ? 'Mengimpor…' : 'Impor laporan'}
        <input type="file" className="sr-only" accept=".json,application/json" onChange={importFile} disabled={importing} />
      </label>}
    </header>
    {importStatus && <p className="muted" role="status">{importStatus}</p>}
    {error && <p className="error-message" role="alert">{error}</p>}
    {busy && <p className="muted" role="status">Memuat laporan…</p>}
    {!busy && !error && runs.length === 0 && <div className="result-empty">
      <h3>Belum ada laporan common test</h3>
      <p>Impor hasil Ethical Hacking asli, common test beranotasi, dan bukti split training serta validation kedua sistem.</p>
    </div>}
    {runs.length > 0 && <>
      <div className="filter-bar">
        <label>Laporan<select value={selection} onChange={(event) => {
          setDetailBusy(true); select(event.target.value); setSamplePage(1)
        }}>
          {runs.map((run) => <option key={run.id} value={run.id}>{run.title} · {formatDate(run.created_at)} WIB</option>)}
        </select></label>
        {runTotal > 30 && <div className="pagination">
          <button className="button" aria-label="Daftar laporan sebelumnya" disabled={runPage <= 1}
            onClick={() => { setBusy(true); setRunPage(runPage - 1); setSamplePage(1) }}><ArrowLeft size={15} /></button>
          <span>{runPage} dari {Math.ceil(runTotal / 30)}</span>
          <button className="button" aria-label="Daftar laporan berikutnya" disabled={runPage * 30 >= runTotal}
            onClick={() => { setBusy(true); setRunPage(runPage + 1); setSamplePage(1) }}><ArrowRight size={15} /></button>
        </div>}
      </div>
      {(!current || detailBusy) && !error ? <p role="status" className="muted">Memuat rincian…</p> :
        current && (comparison ? <ComparisonView run={current} onPage={(page) => {
          setDetailBusy(true); setSamplePage(page)
        }} /> : <MetricsView run={current} />)}
    </>}
    {!comparison && researcher && <Reviews />}
  </section>
}

function ComparisonView({ run, onPage }: { run: RunDetail; onPage: (page: number) => void }) {
  const total = run.audit.included_count + run.audit.excluded_count
  return <>
    <div className="report-grid">{systems.map(([key, title]) => <div className="report-cell" key={key}>
      <h3>{title}</h3><p className="value">{formatPercent(run.metrics[key].coverage)}</p>
      <p className="muted">{run.metrics[key].processed} dari {run.metrics[key].assigned} kontrak berhasil diproses.</p>
    </div>)}</div>
    <section className="report-block">
      <h2>Recall operasional</h2>
      <p className="muted audit-note">Kasus positif yang gagal diproses masuk sebagai temuan yang terlewat.</p>
      <div className="data-table-wrap">
        <table className="data-table"><thead><tr><th>Kategori</th><th>Positif terverifikasi</th><th>Capstone</th><th>Ethical Hacking</th></tr></thead>
          <tbody>{run.mapping.map((row) => <tr key={row.category}>
            <th scope="row" className="mono">{row.category}</th>
            <td>{run.metrics.capstone.categories[row.category].positive}</td>
            <td>{formatPercent(run.metrics.capstone.categories[row.category].operational_recall)}</td>
            <td>{formatPercent(run.metrics.eh.categories[row.category].operational_recall)}</td>
          </tr>)}</tbody>
        </table>
      </div>
    </section>
    <section className="report-block">
      <h2>Audit common test</h2>
      <p>{run.audit.included_count} kontrak digunakan, {run.audit.excluded_count} dikeluarkan setelah audit duplikasi dan overlap split.</p>
      <p className="benchmark-hash mono" title="SHA-256 manifest common test">{run.manifest_sha256}</p>
      <details>
        <summary className="details-toggle">Provenance dan pemetaan label</summary>
        <div className="data-table-wrap"><table className="data-table"><thead><tr><th>Kategori</th><th>Capstone</th><th>EH</th><th>Definisi</th></tr></thead>
          <tbody>{run.mapping.map((row) => <tr key={row.category}><th scope="row">{row.category}</th>
            <td className="mono">{row.capstone_label}</td><td className="mono">{row.eh_label}</td><td>{row.definition}</td></tr>)}</tbody>
        </table></div>
        <p className="audit-note">Anotasi: {run.provenance.annotation}</p>
        {systems.map(([key, title]) => <div key={key} className="audit-note">
          <strong>{title}</strong> · {run.provenance[key].runner_version}
          <p>{run.provenance[key].preprocessing}</p><p className="benchmark-hash mono">{run.provenance[key].artifact_sha256}</p>
        </div>)}
        {run.audit.split_manifests.map((item) => <div className="audit-note" key={item.split}>
          <strong>{item.split}</strong> · {item.records} sidik kode · {item.source_record}
          <p className="benchmark-hash mono">{item.sha256}</p>
        </div>)}
      </details>
    </section>
    <section className="report-block">
      <h2>Hasil per kontrak</h2>
      <div className="data-table-wrap"><table className="data-table">
        <thead><tr><th>ID kontrak</th><th>Label acuan</th><th>Capstone</th><th>Ethical Hacking</th></tr></thead>
        <tbody>{run.samples.map((sample) => <tr key={sample.contract_id}>
          <th scope="row" title={sample.source_sha256} className="mono">{sample.contract_id}</th>
          <td>{sample.exclusion ? <span className="muted">{sample.exclusion === 'split_overlap' ? 'Overlap dengan split' : 'Kontrak duplikat'}</span> :
            Object.entries(sample.annotation).map(([label, truth]) => <div key={label} title={sample.annotation_source}>
              {label}: {truth === 'positive' ? 'positif' : truth === 'negative' ? 'negatif' : 'tidak diketahui'}
            </div>)}</td>
          {systems.map(([system]) => <td key={system}>{sample.exclusion ? '-' : (() => {
            const rows = sample.predictions.filter((item) => item.system === system)
            if (rows[0]?.status === 'failed') return 'Gagal · ' + rows[0].error_code
            return rows.map((item) => <div key={item.label} className="mono">
              {item.label}: {item.predicted ? '+' : '−'}{item.score == null ? '' : ' ' + formatScore(item.score)}
            </div>)
          })()}</td>)}
        </tr>)}</tbody>
      </table></div>
      <div className="pagination">
        <button className="button" aria-label="Sampel sebelumnya" disabled={run.page <= 1} onClick={() => onPage(run.page - 1)}><ArrowLeft size={15} /></button>
        <span>Halaman {run.page} dari {Math.ceil(total / run.limit)}</span>
        <button className="button" aria-label="Sampel berikutnya" disabled={run.page * run.limit >= total} onClick={() => onPage(run.page + 1)}><ArrowRight size={15} /></button>
      </div>
    </section>
  </>
}

function MetricsView({ run }: { run: RunDetail }) {
  return <>{systems.map(([key, title]) => <MetricsTable key={key} metrics={run.metrics[key]} title={title} />)}</>
}

function MetricsTable({ metrics, title }: { metrics: SystemMetrics; title: string }) {
  return <section className="report-block">
    <h2>{title}</h2>
    <p className="muted audit-note">Metrik klasifikasi memakai hasil valid pada kategori dengan acuan positif dan negatif. Cakupan pemrosesan {formatPercent(metrics.coverage)} ({metrics.processed}/{metrics.assigned}).</p>
    <div className="data-table-wrap"><table className="data-table">
      <thead><tr><th>Kategori</th><th>Valid</th><th>Unknown</th><th>Gagal berlabel</th><th>TP / FN / FP / TN</th>
        <th>Accuracy</th><th>Precision</th><th>F1</th><th>Recall operasional</th></tr></thead>
      <tbody>{Object.entries(metrics.categories).map(([label, value]) => <tr key={label}>
        <th scope="row" className="mono">{label}</th>
        <td>{value.valid_labeled}</td><td>{value.unknown}</td><td>{value.failed_labeled}</td>
        <td className="mono">{value.classification ? [value.classification.tp, value.classification.fn, value.classification.fp, value.classification.tn].join(' / ') : '-'}</td>
        <td>{formatPercent(value.classification?.accuracy)}</td><td>{formatPercent(value.classification?.precision)}</td>
        <td>{formatPercent(value.classification?.f1)}</td>
        <td title={value.operational_tp + ' dari ' + value.positive + ' positif'}>{formatPercent(value.operational_recall)}</td>
      </tr>)}</tbody>
    </table></div>
    <p className="audit-note">Micro F1 {formatPercent(metrics.micro?.f1)} pada {metrics.micro?.support ?? 0} hasil berlabel. Macro F1 {formatPercent(metrics.macro.f1?.value)} pada {metrics.macro.f1?.categories ?? 0} kategori.</p>
    {metrics.failures.length > 0 && <details><summary className="details-toggle">{metrics.failures.length} kontrak gagal diproses</summary>
      <ul>{metrics.failures.map((item) => <li key={item.contract_id}>{item.contract_id} · {item.error_code}</li>)}</ul>
    </details>}
  </section>
}

function Reviews() {
  const [review, setReview] = useState<ReviewSummary | null>(null)
  const [version, refresh] = useState(0)
  const [error, setError] = useState('')
  useEffect(() => {
    const controller = new AbortController()
    request<ReviewSummary>('evaluations/reviews', { signal: controller.signal })
      .then((data) => { setReview(data); setError('') })
      .catch((failure) => { if (!controller.signal.aborted) setError(errorMessage(failure)) })
    return () => controller.abort()
  }, [version])
  return <section className="report-block">
    <h2>Penilaian RAG dan UAT</h2>
    {error && <p role="alert" className="error-message">{error}</p>}
    {review && <div className="review-grid">
      <div>
        <h3>RAG</h3>
        <p className="muted">{review.rag.cases} dari target {review.rag.target_cases} kasus. Target rata-rata {formatScore(review.rag.target_per_dimension, 1)} per aspek.</p>
        <div className="audit-note">
          {[
            ['Ketepatan teknis', review.rag.technical], ['Kesesuaian rujukan', review.rag.grounding],
            ['Relevansi mitigasi', review.rag.relevance],
          ].map(([label, score]) => <p key={label}>{label} <strong>{typeof score === 'number' ? formatScore(score, 2) : '-'}</strong></p>)}
        </div>
        <ReviewForm type="rag" onSaved={() => refresh((n) => n + 1)} scenarios={review.scenarios} />
      </div>
      <div>
        <h3>UAT</h3>
        {review.uat.length ? review.uat.map((row) => <p key={row.version} className="audit-note">
          {row.version} · {row.recorded}/{row.expected} penilaian · {row.acceptance == null ? 'Skenario belum lengkap' : formatPercent(row.acceptance) + ' diterima'}
        </p>) : <p className="muted audit-note">Belum ada penilaian pengguna.</p>}
        {review.uat.length > 0 ? <ReviewForm type="uat" onSaved={() => refresh((n) => n + 1)}
          scenarios={review.scenarios} versions={review.uat.map((row) => row.version)} /> :
          <p className="muted">Tetapkan daftar partisipan dan versi melalui CLI sebelum mencatat UAT.</p>}
      </div>
    </div>}
  </section>
}

function ReviewForm({ type, onSaved, scenarios, versions = [] }: {
  type: 'rag' | 'uat'; onSaved: () => void; scenarios: Record<string, string>; versions?: string[];
}) {
  const [feedback, setFeedback] = useState('')
  const [busy, setBusy] = useState(false)
  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    const form = event.currentTarget
    const body = Object.fromEntries(new FormData(form))
    const formatted = type === 'rag' ? {
      ...body, technical: Number(body.technical), grounding: Number(body.grounding), relevance: Number(body.relevance),
    } : { ...body, accepted: body.accepted === 'true' }
    setBusy(true)
    setFeedback('')
    try {
      await request('evaluations/' + type + '-reviews', { method: 'POST', body: JSON.stringify(formatted) })
      setFeedback('Penilaian tersimpan.')
      form.reset()
      onSaved()
    } catch (error) { setFeedback(errorMessage(error)) }
    finally { setBusy(false) }
  }
  return <details>
    <summary className="details-toggle">Catat penilaian {type.toUpperCase()}</summary>
    <form className="form-stack" onSubmit={submit}>
      {type === 'rag' ? <>
        <label>ID revisi penjelasan<input name="explanation_id" required /></label>
        <label>ID kasus<input name="case_id" required maxLength={100} /></label>
        {[['technical', 'Ketepatan teknis'], ['grounding', 'Kesesuaian rujukan'], ['relevance', 'Relevansi mitigasi']].map(([key, name]) => (
          <label key={key}>{name}<select name={key} required defaultValue="">
            <option value="" disabled>Pilih skor</option><option value="0">0 · tidak memenuhi</option>
            <option value="1">1 · sebagian</option><option value="2">2 · memenuhi</option>
          </select></label>
        ))}
      </> : <>
        <label>Kode partisipan<input name="participant" required maxLength={100} /></label>
        <label>Versi aplikasi<select name="version" required>
          {versions.map((value) => <option key={value} value={value}>{value}</option>)}
        </select></label>
        <label>Skenario<select name="scenario" required>
          {Object.entries(scenarios).map(([key, text]) => <option value={key} key={key}>{text}</option>)}
        </select></label>
        <label>Hasil<select name="accepted" required defaultValue="">
          <option disabled value="">Pilih hasil</option><option value="true">Diterima</option><option value="false">Ditolak</option>
        </select></label>
      </>}
      <label>Komentar<textarea name="comment" rows={2} maxLength={5000} /></label>
      <button className="button" disabled={busy}>Simpan penilaian</button>
      {feedback && <p role="status" className="muted">{feedback}</p>}
    </form>
  </details>
}
