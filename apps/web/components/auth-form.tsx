'use client'

import { ArrowRight, KeyRound } from 'lucide-react'
import Link from 'next/link'
import { useRouter } from 'next/navigation'
import { useState, type FormEvent } from 'react'
import { useSession, SignInRequired } from '@/components/app-shell'
import { errorMessage, request } from '@/lib/client'
import type { User } from '@/lib/types'

export function AuthForm({ register = false }: { register?: boolean }) {
  const [error, setError] = useState('')
  const [busy, setBusy] = useState(false)
  const { user, setUser } = useSession()
  const router = useRouter()

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    if (busy) return
    const fields = new FormData(event.currentTarget)
    const email = String(fields.get('email'))
    const password = String(fields.get('password'))
    const remember = fields.get('remember') === 'on'
    setBusy(true)
    setError('')
    try {
      if (register) {
        await request('auth/register', { method: 'POST',
          body: JSON.stringify({ name: fields.get('name'), email, password }) })
      }
      const session = await request<User>('auth/login', { method: 'POST', body: JSON.stringify({ email, password, remember }) })
      setUser(session)
      router.push('/analysis')
    } catch (failure) {
      setError(errorMessage(failure))
    } finally { setBusy(false) }
  }

  if (user) return <section className="empty-page">
    <h1>Kamu sudah masuk</h1><Link href="/analysis" className="button primary">Buka analisis <ArrowRight size={16} /></Link>
  </section>

  return <section className="auth-panel">
    <h1>{register ? 'Daftar akun' : 'Masuk'}</h1>
    <p className="muted">Simpan dan buka kembali hasil analisis kontrak.</p>
    <form onSubmit={submit} className="form-stack">
      {register && <label>Nama<input name="name" autoComplete="name" required maxLength={100} /></label>}
      <label>Email<input type="email" name="email" autoComplete="email" required maxLength={254} /></label>
      <label>Password<input type="password" name="password" required minLength={register ? 12 : 1} maxLength={128}
        autoComplete={register ? 'new-password' : 'current-password'} /></label>
      {register && <small className="muted">Gunakan minimal 12 karakter.</small>}
      <label className="check-row"><input type="checkbox" name="remember" />Ingat saya di perangkat ini</label>
      {error && <p className="error-message" role="alert">{error}</p>}
      <button className="button primary" disabled={busy}>{busy ? 'Memproses…' : register ? 'Daftar' : 'Masuk'} <ArrowRight size={16} /></button>
    </form>
    <p className="auth-switch">{register ? 'Sudah punya akun?' : 'Belum punya akun?'}{' '}
      <Link href={register ? '/login' : '/register'}>{register ? 'Masuk' : 'Daftar'}</Link></p>
  </section>
}

export function AccountPanel() {
  return <SignInRequired><ProfileForms /></SignInRequired>
}

function ProfileForms() {
  const { user, setUser } = useSession()
  const [profileStatus, setProfileStatus] = useState({ text: '', error: false })
  const [passwordStatus, setPasswordStatus] = useState({ text: '', error: false })
  const [profileBusy, setProfileBusy] = useState(false)
  const [passwordBusy, setPasswordBusy] = useState(false)

  async function saveName(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    setProfileBusy(true)
    try {
      const updated = await request<User>('auth/me', {
        method: 'PATCH', body: JSON.stringify({ name: new FormData(event.currentTarget).get('name') }),
      })
      setUser(updated)
      setProfileStatus({ text: 'Nama tersimpan.', error: false })
    } catch (error) { setProfileStatus({ text: errorMessage(error), error: true }) }
    finally { setProfileBusy(false) }
  }

  async function savePassword(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    const form = event.currentTarget
    const values = new FormData(form)
    setPasswordBusy(true)
    try {
      await request('auth/change-password', { method: 'POST',
        body: JSON.stringify({ current_password: values.get('current'), new_password: values.get('next') }) })
      setPasswordStatus({ text: 'Password diperbarui dan sesi lain dicabut.', error: false })
      form.reset()
    } catch (error) { setPasswordStatus({ text: errorMessage(error), error: true }) }
    finally { setPasswordBusy(false) }
  }

  if (!user) return null
  return <div className="content-page narrow">
    <h1>Akun</h1>
    <section className="form-section">
      <h2>Profil</h2>
      <form onSubmit={saveName} className="form-stack">
        <label>Nama<input name="name" defaultValue={user.name} required maxLength={100} /></label>
        <label>Email<input value={user.email} readOnly /></label>
        <button className="button primary" disabled={profileBusy}>Simpan nama</button>
        {profileStatus.text && <p role={profileStatus.error ? 'alert' : 'status'}
          className={profileStatus.error ? 'error-message' : 'success-message'}>{profileStatus.text}</p>}
      </form>
    </section>
    <section className="form-section">
      <h2><KeyRound size={18} /> Ubah password</h2>
      <form onSubmit={savePassword} className="form-stack">
        <label>Password sekarang<input type="password" name="current" autoComplete="current-password" required maxLength={128} /></label>
        <label>Password baru<input type="password" name="next" autoComplete="new-password" required minLength={12} maxLength={128} /></label>
        <button className="button" disabled={passwordBusy}>Ubah password</button>
        {passwordStatus.text && <p role={passwordStatus.error ? 'alert' : 'status'}
          className={passwordStatus.error ? 'error-message' : 'success-message'}>{passwordStatus.text}</p>}
      </form>
    </section>
  </div>
}
