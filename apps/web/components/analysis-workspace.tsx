'use client'

import {
  ArrowUpRight, ChevronDown, ChevronRight, Circle, CircleCheck, ClipboardPaste, CodeXml, FileCode2,
  FilePlus2, LoaderCircle, Play, RotateCw, Sparkles, Upload,
} from 'lucide-react'
import Link from 'next/link'
import { useRouter } from 'next/navigation'
import { useEffect, useRef, useState, type ChangeEvent, type FormEvent } from 'react'
import dynamic from 'next/dynamic'
import { useSession } from '@/components/app-shell'
import { ApiError, errorMessage, formatDate, formatScore, request } from '@/lib/client'
import type { Analysis, Citation, Explanation, Prediction, Summary } from '@/lib/types'

const Editor = dynamic(() => import('./solidity-editor').then((module) => module.SolidityEditor), {
  ssr: false, loading: () => <div className="editor-loading" role="status">Memuat editor…</div>,
})

const example = [
  'pragma solidity ^0.8.20;', '', 'contract Vault {', '    address public owner;',
  '    mapping(address => uint256) private balances;', '',
  '    constructor() {', '        owner = msg.sender;', '    }', '',
  '    function balanceOf(address account) external view returns (uint256) {',
  '        return balances[account];', '    }', '', '}', '',
].join('\n')
const CLASSIFICATION_BUSY = new Set(['queued', 'processing'])
const RAG_BUSY = new Set(['pending', 'processing'])
const RAG_STATUS: Record<string, string> = {
  not_configured: 'Penjelasan tersedia setelah kunci DeepSeek dikonfigurasi.',
  insufficient_context: 'Basis pengetahuan belum memiliki referensi yang cukup untuk temuan ini.',
  failed: 'Penjelasan gagal diproses. Hasil deteksi sudah tersimpan.',
  not_applicable: 'Tidak ada kategori yang melewati ambang deteksi.',
}
// Steps mirror the stages the worker records while it runs RAG (see capstone_api/rag.py).
const RAG_STEPS = [
  { label: 'Masuk antrean', hint: 'Menunggu worker mengambil permintaan.' },
  { label: 'Menyiapkan basis pengetahuan', hint: 'Memuat model embedding dan indeks referensi. Lebih lama pada permintaan pertama.' },
  { label: 'Mencari referensi yang relevan', hint: 'Mencocokkan kategori dan konteks kode dengan dokumentasi keamanan Solidity.' },
  { label: 'DeepSeek menyusun penjelasan dan mitigasi', hint: 'Cuplikan kode, skor, dan referensi diproses oleh model bahasa.' },
  { label: 'Memvalidasi rujukan', hint: 'Memastikan setiap rujukan berasal dari referensi yang ditemukan.' },
]
const STAGE_STEP: Record<string, number> = {
  queued: 0, starting: 1, preparing: 1, retrieving: 2, generating: 3, generating_retry: 3, validating: 4,
}

export function AnalysisWorkspace({ analysisId }: { analysisId?: string }) {
  const router = useRouter()
  const { user, loading } = useSession()
  const [analysis, setAnalysis] = useState<Analysis | null>(null)
  const [loadError, setLoadError] = useState('')
  const [actionError, setActionError] = useState('')
  const [loadVersion, refresh] = useState(0)
  const [source, setSource] = useState(analysisId ? '' : example)
  const [filename, setFilename] = useState('Vault.sol')
  const [sample, setSample] = useState(!analysisId)
  const [method, setMethod] = useState<'upload' | 'paste'>('paste')
  const [ragEnabled, setRagEnabled] = useState(false)
  const [maxSize, setMaxSize] = useState(1024 * 1024)
  const [selected, setSelected] = useState('')
  const [busy, setBusy] = useState(false)
  const [retryBusy, setRetryBusy] = useState(false)
  const [revision, setRevision] = useState<number | null>(null)
  const [showNegatives, setShowNegatives] = useState(true)
  const [paste, setPaste] = useState(false)
  const input = useRef<HTMLInputElement>(null)
  const pasteDialog = useRef<HTMLDialogElement>(null)
  const submitKey = useRef<{ body: string; token: string } | null>(null)

  useEffect(() => {
    if (analysisId) return
    const controller = new AbortController()
    request<{ max_source_bytes: number; rag_enabled: boolean }>('models/current', { signal: controller.signal })
      .then((model) => {
        setMaxSize(model.max_source_bytes)
        setRagEnabled(model.rag_enabled)
      }).catch(() => {})
    return () => controller.abort()
  }, [analysisId])

  useEffect(() => {
    if (!analysisId || !user) return
    const controller = new AbortController()
    let timer: ReturnType<typeof setTimeout> | undefined
    async function poll() {
      try {
        const data = await request<Analysis>('analyses/' + analysisId, { signal: controller.signal })
        if (controller.signal.aborted) return
        setAnalysis(data)
        setLoadError('')
        if (CLASSIFICATION_BUSY.has(data.classification_status) || RAG_BUSY.has(data.rag_status)) {
          timer = setTimeout(poll, 1200)
        }
      } catch (error) {
        if (controller.signal.aborted) return
        if (error instanceof ApiError && error.status === 401) setLoadError('Sesi berakhir. Masuk kembali untuk membuka hasil.')
        else setLoadError(errorMessage(error))
        if (!(error instanceof ApiError) || error.status === 503) timer = setTimeout(poll, 4500)
      }
    }
    void poll()
    return () => { controller.abort(); clearTimeout(timer) }
  }, [analysisId, user, loadVersion])

  useEffect(() => {
    const dialog = pasteDialog.current
    if (paste && !dialog?.open) dialog?.showModal()
    if (!paste && dialog?.open) dialog.close()
  }, [paste])

  function validate(text: string, name: string) {
    if (!name.trim().toLowerCase().endsWith('.sol')) return 'Gunakan nama file berekstensi .sol.'
    if (!text.trim()) return 'Kode Solidity masih kosong.'
    if (/[\u0000-\u0008\u000b\u000c\u000e-\u001f]/.test(text)) return 'File harus berisi teks UTF-8.'
    if (new TextEncoder().encode(text).byteLength > maxSize) return 'Ukuran kode melebihi batas ' + maxSize.toLocaleString('id-ID') + ' byte.'
    return ''
  }

  async function uploadFile(event: ChangeEvent<HTMLInputElement>) {
    const file = event.target.files?.[0]
    event.target.value = ''
    if (!file) return
    try {
      if (file.size > maxSize) throw new Error('Ukuran file melebihi batas ' + maxSize.toLocaleString('id-ID') + ' byte.')
      let text: string
      try { text = new TextDecoder('utf-8', { fatal: true, ignoreBOM: true }).decode(await file.arrayBuffer()) }
      catch { throw new Error('File harus berisi teks UTF-8.') }
      const invalid = validate(text, file.name)
      if (invalid) throw new Error(invalid)
      setFilename(file.name)
      setSource(text)
      setMethod('upload')
      setSample(false)
      setActionError('')
    } catch (error) { setActionError(error instanceof Error ? error.message : 'File tidak bisa dibaca.') }
  }

  function pasteCode(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    const form = new FormData(event.currentTarget)
    const name = String(form.get('filename')).trim()
    const text = String(form.get('source'))
    const invalid = validate(text, name)
    if (invalid) { setActionError(invalid); return }
    setFilename(name)
    setSource(text)
    setMethod('paste')
    setSample(false)
    setActionError('')
    setPaste(false)
  }

  async function submit() {
    if (busy) return
    if (!user) { router.push('/login'); return }
    setActionError('')
    if (!analysisId) {
      const invalid = validate(source, filename)
      if (invalid) { setActionError(invalid); return }
    }
    const body = analysisId ? '' : JSON.stringify({ filename, source_code: source, input_method: method })
    if (!submitKey.current || submitKey.current.body !== body) {
      submitKey.current = { body, token: crypto.randomUUID() }
    }
    setBusy(true)
    try {
      const result = await request<Summary>(analysisId ? 'analyses/' + analysisId + '/rerun' : 'analyses', {
        method: 'POST', body: body || undefined, headers: { 'Idempotency-Key': submitKey.current.token },
      })
      router.push('/analysis/' + result.id)
    } catch (error) {
      setActionError(errorMessage(error))
      setBusy(false)
    }
  }

  async function requestRag() {
    setRetryBusy(true)
    setActionError('')
    try {
      const result = await request<Summary>('analyses/' + analysisId + '/explanations', { method: 'POST' })
      setAnalysis((current) => current ? { ...current, rag_status: result.rag_status } : current)
      setRevision(null)
      refresh((value) => value + 1)
    } catch (error) { setActionError(errorMessage(error)) }
    finally { setRetryBusy(false) }
  }

  const saved = Boolean(analysisId)
  const predictions = analysis?.predictions ?? []
  const detected = predictions.filter((prediction) => prediction.detected)
  const undetected = predictions.filter((prediction) => !prediction.detected)
  const chosen = predictions.find((prediction) => prediction.label === selected) ?? detected[0]
  const selectedRevision = analysis?.explanations.find((entry) => entry.revision === revision)
    ?? analysis?.explanations[0]
  const waiting = Boolean(analysis && CLASSIFICATION_BUSY.has(analysis.classification_status))

  return <div className="analysis-page">
    <div className="filebar">
      <div className="file-identity">
        <FileCode2 size={28} strokeWidth={1.55} />
        <h1>{saved ? analysis?.filename ?? 'Analisis kontrak' : filename}</h1>
        {sample && <span className="neutral-tag">Kode contoh</span>}
      </div>
      <div className="file-actions">
        {saved && <Link href="/analysis" className="button quiet"><FilePlus2 size={17} /> Kontrak baru</Link>}
        <button type="button" className="button primary run-button"
          onClick={submit} disabled={busy || waiting || loading || (saved && (!user || !analysis))}>
          {busy || waiting ? <LoaderCircle size={18} className="spinner" /> : <Play size={17} />}
          {busy ? 'Mengirim…' : waiting ? 'Menganalisis…' : saved ? 'Analisis ulang' : 'Analisis kontrak'}
        </button>
      </div>
    </div>
    {actionError && !paste && <p className="inline-alert error-message" role="alert">{actionError}</p>}
    <div className="workspace">
      <section className="source-pane" aria-label="Kode sumber">
        <div className="source-toolbar">
          <div className="source-tab">Sumber</div>
          {!saved && <div className="source-actions">
            <input ref={input} type="file" accept=".sol" onChange={uploadFile} hidden />
            <button className="text-button" title="Unggah file Solidity" onClick={() => input.current?.click()}><Upload size={16} /> <span>Unggah file</span></button>
            <button className="text-button" title="Tempel kode Solidity" onClick={() => { setActionError(''); setPaste(true) }}><ClipboardPaste size={16} /> <span>Tempel kode</span></button>
          </div>}
          {analysis && <span className="source-caption">Solidity</span>}
        </div>
        {saved && !analysis ? <div className="editor-loading">
          {loading || (user && !loadError) ? 'Memuat kode sumber…' : 'Kode sumber tersedia pada hasil analisis.'}
        </div> : <Editor value={saved ? analysis?.source_code ?? '' : source}
          onChange={(text) => { setSample(false); setSource(text) }} readOnly={saved} />}
      </section>
      <section className="result-pane" aria-label="Hasil analisis">
        <div className="results-block">
          <h2>Hasil deteksi</h2>
          {!saved && <div className="result-empty">
            <CodeXml size={25} strokeWidth={1.5} />
            <h3>Siap memeriksa kode</h3>
            <p>Jalankan analisis untuk melihat skor dan ambang delapan kategori kerentanan.</p>
            {ragEnabled && <p>Cuplikan kode dikirim ke DeepSeek saat mitigasi dibuat.</p>}
            {!user && !loading && <Link href="/login">Masuk untuk menganalisis <ArrowUpRight size={14} /></Link>}
          </div>}
          {saved && !user && !loading && <div className="result-empty">
            <h3>Masuk untuk membuka hasil</h3><Link href="/login">Masuk <ArrowUpRight size={14} /></Link>
          </div>}
          {loadError && <p className="error-message" role="alert">{loadError}</p>}
          {saved && user && !analysis && !loadError && <div className="result-empty" role="status">
            <LoaderCircle size={20} className="spinner" /> Memuat analisis…
          </div>}
          {waiting && <div className="result-empty" role="status">
            <LoaderCircle size={22} className="spinner" />
            <h3>{analysis?.classification_status === 'queued' ? 'Dalam antrean' : 'Model sedang memeriksa kontrak'}</h3>
            <p>Kamu bisa membuka hasil dari Riwayat setelah proses selesai.</p>
          </div>}
          {analysis?.classification_status === 'failed' && <div className="result-empty" role="alert">
            <h3>Analisis gagal</h3><p>Jalankan analisis ulang untuk mencoba kembali.</p>
          </div>}
          {predictions.length > 0 && <>
            {detected.length ? <>
              <PredictionTable items={detected} selected={chosen?.label} onSelect={setSelected} />
              {analysis?.rag_status === 'not_requested' && <p className="rag-hint">
                <Sparkles size={15} /> Penjelasan dan mitigasi bisa dibuat untuk kategori terdeteksi di panel bawah.
              </p>}
            </> : <div className="quiet-strip">Tidak ada kategori yang melewati ambang.</div>}
            {undetected.length > 0 && <div className="negative-group">
              <button className="negative-toggle" onClick={() => setShowNegatives(!showNegatives)}
                aria-expanded={showNegatives} aria-controls="undetected-table">
                {showNegatives ? <ChevronDown size={16} /> : <ChevronRight size={16} />}
                {undetected.length} tidak terdeteksi
              </button>
              {showNegatives && <div id="undetected-table"><PredictionTable items={undetected}
                selected={chosen?.label} onSelect={setSelected} minor /></div>}
            </div>}
            <div className="result-meta">
              <span title={'SHA-256 model: ' + analysis?.model_sha256}>TF-IDF + XGBoost</span>
              {analysis && <time dateTime={analysis.created_at}>{formatDate(analysis.created_at)} WIB</time>}
            </div>
          </>}
        </div>
        {chosen && analysis && <FindingDetails prediction={chosen} explanation={selectedRevision}
          analysis={analysis} onRequest={requestRag} requestBusy={retryBusy} selected={revision} onRevision={setRevision} />}
      </section>
    </div>
    {!saved && <dialog ref={pasteDialog} onClose={() => setPaste(false)} className="paste-dialog">
      <h2>Tempel kode Solidity</h2>
      <form className="form-stack" onSubmit={pasteCode}>
        <label>Nama file<input name="filename" defaultValue={filename} maxLength={160} required /></label>
        <label>Kode sumber<textarea name="source" className="mono" rows={12} placeholder="pragma solidity …" required /></label>
        {actionError && <p className="error-message" role="alert">{actionError}</p>}
        <div className="dialog-actions">
          <button type="button" className="button" onClick={() => { setActionError(''); setPaste(false) }}>Batal</button>
          <button className="button primary">Gunakan kode</button>
        </div>
      </form>
    </dialog>}
  </div>
}

function PredictionTable({ items, minor, selected, onSelect }: {
  items: Prediction[]; minor?: boolean; selected?: string; onSelect: (label: string) => void;
}) {
  return <div className={minor ? 'prediction-frame minor' : 'prediction-frame'}>
    <table className="prediction-table">
      <caption className="sr-only">{minor ? 'Kategori yang tidak terdeteksi' : 'Kategori terdeteksi'}</caption>
      <colgroup><col className="col-tag" /><col className="col-score" /><col className="col-threshold" /><col className="col-status" /></colgroup>
      <thead className={minor ? 'sr-only' : undefined}><tr>
        <th scope="col">Tag kerentanan</th><th scope="col">Skor prediksi</th>
        <th scope="col">Ambang</th><th scope="col">Status</th>
      </tr></thead>
      <tbody>{items.map((item) => <tr key={item.label} className={selected === item.label ? 'selected' : ''}
        onClick={() => onSelect(item.label)}>
        <th scope="row"><button className="label-choice" aria-pressed={selected === item.label}
          onClick={(event) => { event.stopPropagation(); onSelect(item.label) }}>{item.label}</button></th>
        <td className="mono" title={String(item.score)}>{formatScore(item.score)}</td>
        <td className="mono" title={String(item.threshold)}>{formatScore(item.threshold)}</td>
        <td><span className={item.detected ? 'status-tag hit' : 'status-tag'}>{item.detected ? 'Terdeteksi' : 'Tidak terdeteksi'}</span></td>
      </tr>)}</tbody>
    </table>
  </div>
}

function Citations({ citations, ids }: { citations: Citation[]; ids: string[] }) {
  const sources = citations.filter((citation) => ids.includes(citation.chunk_id))
  return <span className="citation-list">{sources.map((citation) => (
    <a key={citation.chunk_id} href={citation.url} title={citation.excerpt}
      target="_blank" rel="noopener noreferrer">{citation.title} <ArrowUpRight size={14} /></a>
  ))}</span>
}

function useNow(active: boolean) {
  const [current, setCurrent] = useState(() => Date.now())
  useEffect(() => {
    if (!active) return
    const timer = setInterval(() => setCurrent(Date.now()), 1000)
    return () => clearInterval(timer)
  }, [active])
  return current
}

function formatElapsed(since: string | null | undefined, current: number) {
  if (!since) return ''
  const seconds = Math.max(0, Math.floor((current - Date.parse(since)) / 1000))
  return Math.floor(seconds / 60) + ':' + String(seconds % 60).padStart(2, '0')
}

function RagProgress({ explanation }: { explanation?: Explanation }) {
  const current = useNow(true)
  const stage = explanation?.stage ?? 'queued'
  const step = STAGE_STEP[stage] ?? 0
  const retrying = stage === 'generating_retry'
  return <div className="rag-progress" role="status" aria-live="polite">
    <div className="rag-progress-head">
      <span>Membuat penjelasan dan mitigasi</span>
      <span className="mono">{formatElapsed(explanation?.created_at, current)}</span>
    </div>
    <div className="rag-bar" aria-hidden="true">
      <span style={{ width: ((step + 0.5) / RAG_STEPS.length) * 100 + '%' }} />
    </div>
    <ol className="rag-steps">{RAG_STEPS.map((item, index) => {
      const state = index < step ? 'done' : index === step ? 'active' : 'todo'
      return <li key={item.label} className={state} aria-current={state === 'active' ? 'step' : undefined}>
        {state === 'done' ? <CircleCheck size={17} /> : state === 'active'
          ? <LoaderCircle size={17} className="spinner" /> : <Circle size={17} />}
        <div>
          <span className="rag-step-label">{item.label}
            {state === 'active' && <span className="mono rag-step-time">{formatElapsed(explanation?.stage_at, current)}</span>}
          </span>
          {state === 'active' && <span className="rag-step-hint">
            {retrying ? 'Layanan DeepSeek sedang sibuk. Mencoba lagi secara otomatis…' : item.hint}
          </span>}
        </div>
      </li>
    })}</ol>
    <p className="rag-step-hint">Hasil deteksi sudah tersimpan. Kamu boleh meninggalkan halaman ini dan membukanya lagi dari Riwayat.</p>
  </div>
}

function FindingDetails({ prediction, analysis, explanation, selected, onRevision, onRequest, requestBusy }: {
  prediction: Prediction; analysis: Analysis; explanation?: Explanation; selected: number | null;
  onRevision: (revision: number | null) => void; onRequest: () => void; requestBusy: boolean;
}) {
  const { user } = useSession()
  const finding = explanation?.items.find((item) => item.label === prediction.label)
  const citations = explanation?.citations.filter((item) => item.label === prediction.label) ?? []
  const status = selected != null ? explanation?.status : analysis.rag_status
  const canRetry = ['failed', 'insufficient_context', 'not_configured'].includes(analysis.rag_status)
  const latestBusy = selected == null && RAG_BUSY.has(analysis.rag_status)
  return <div className="finding-block">
    <h2>{prediction.label}</h2>
    <dl className="finding-scores">
      <div><dt>Skor prediksi</dt><dd className="mono">{formatScore(prediction.score)}</dd></div>
      <div><dt>Ambang</dt><dd className="mono">{formatScore(prediction.threshold)}</dd></div>
    </dl>
    {prediction.detected ? <>
      <div className="finding-heading">
        <h3>Penjelasan dan mitigasi</h3>
        {analysis.explanations.length > 1 && <label className="revision-select">Revisi
          <select value={selected ?? ''} onChange={(event) => onRevision(event.target.value ? Number(event.target.value) : null)}>
            <option value="">Terbaru</option>
            {analysis.explanations.map((item) => <option key={item.id} value={item.revision}>{item.revision}</option>)}
          </select>
        </label>}
      </div>
      {finding && status === 'completed' && explanation ? <>
        <p className="finding-text">{finding.explanation}</p>
        <Citations citations={citations} ids={finding.citation_ids} />
        <ol className="mitigations">{finding.mitigations.map((item, index) => <li key={index}>
          {item.text}<Citations citations={citations} ids={item.citation_ids} />
        </li>)}</ol>
        <div className="rag-meta">{explanation.provenance.response_model ?? explanation.provenance.requested_model}
          {' · '}Revisi {explanation.revision}
          {explanation.provenance.source_truncated ? ' · Menggunakan cuplikan kode' : ''}</div>
        {user?.role === 'researcher' && <details>
          <summary className="details-toggle">ID revisi untuk penilaian</summary>
          <p className="benchmark-hash mono">{explanation.id}</p>
        </details>}
      </> : latestBusy ? <RagProgress explanation={analysis.explanations[0]} />
        : status === 'not_requested' ? <div className="rag-cta">
          <Sparkles size={22} strokeWidth={1.6} />
          <div>
            <p className="rag-cta-title">Penjelasan dan mitigasi belum dibuat</p>
            <p className="rag-step-hint">Dapatkan penjelasan temuan ini beserta langkah mitigasi yang dirujuk dari dokumentasi
              keamanan Solidity. Cuplikan kode, skor, dan referensi akan dikirim ke DeepSeek.</p>
            <button className="button primary" onClick={onRequest} disabled={requestBusy}>
              {requestBusy ? <LoaderCircle size={16} className="spinner" /> : <Sparkles size={16} />}
              {requestBusy ? 'Mengirim permintaan…' : 'Buat penjelasan & mitigasi'}
            </button>
          </div>
        </div>
        : <p className="muted" role="status">{RAG_STATUS[status ?? ''] ?? 'Penjelasan belum tersedia.'}</p>}
      {canRetry && selected == null && <button className="button" onClick={onRequest} disabled={requestBusy}>
        <RotateCw size={15} className={requestBusy ? 'spinner' : ''} /> Coba lagi
      </button>}
    </> : <p className="muted">Skor kategori ini berada di bawah ambang deteksi.</p>}
  </div>
}
