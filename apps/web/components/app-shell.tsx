'use client'

import { Box, ChevronDown, LogOut, UserRound } from 'lucide-react'
import Link from 'next/link'
import { usePathname, useRouter } from 'next/navigation'
import { createContext, useContext, useEffect, useRef, useState, type ReactNode } from 'react'
import { ApiError, errorMessage, request } from '@/lib/client'
import type { User } from '@/lib/types'

const Session = createContext<{
  user: User | null; loading: boolean; setUser: (user: User | null) => void;
}>({ user: null, loading: true, setUser: () => {} })

export function useSession() { return useContext(Session) }

const nav = [
  { href: '/analysis', label: 'Analisis' },
  { href: '/history', label: 'Riwayat' },
  { href: '/comparison', label: 'Perbandingan' },
  { href: '/evaluation', label: 'Evaluasi' },
]

export function AppShell({ children }: { children: ReactNode }) {
  const pathname = usePathname()
  const router = useRouter()
  const [user, setUser] = useState<User | null>(null)
  const [loading, setLoading] = useState(true)
  const [logoutError, setLogoutError] = useState('')
  const menu = useRef<HTMLDetailsElement>(null)

  useEffect(() => {
    const controller = new AbortController()
    request<User>('auth/me', { signal: controller.signal })
      .then((data) => setUser(data))
      .catch(() => {})
      .finally(() => { if (!controller.signal.aborted) setLoading(false) })
    return () => controller.abort()
  }, [])

  useEffect(() => { if (menu.current) menu.current.open = false }, [pathname])

  async function logout() {
    setLogoutError('')
    try {
      await request('auth/logout', { method: 'POST' })
    } catch (error) {
      if (!(error instanceof ApiError && error.status === 401)) {
        setLogoutError(errorMessage(error))
        return
      }
    }
    setUser(null)
    router.push('/login')
  }

  return <Session.Provider value={{ user, loading, setUser }}>
    <a className="skip-link" href="#main-content">Ke konten</a>
    <header className="topbar">
      <Link className="brand" href="/analysis"><Box size={28} strokeWidth={1.65} /><span>Smart Contract</span></Link>
      <nav className="main-nav" aria-label="Navigasi utama">
        {nav.map((item) => {
          const active = pathname === item.href || pathname.startsWith(item.href + '/')
          return <Link key={item.href} href={item.href} className={active ? 'nav-link active' : 'nav-link'}
            aria-current={active ? 'page' : undefined}>{item.label}</Link>
        })}
      </nav>
      <div className="account-menu">
        {user ? <details ref={menu} onKeyDown={(event) => {
          if (event.key === 'Escape') { event.currentTarget.open = false; event.currentTarget.querySelector('summary')?.focus() }
        }}>
          <summary className="button account-button"><UserRound size={18} /> Akun <ChevronDown size={16} /></summary>
          <div className="account-dropdown">
            <strong>{user.name}</strong><small>{user.email}</small>
            <Link href="/account"><UserRound size={16} /> Profil</Link>
            <button onClick={logout}><LogOut size={16} /> Keluar</button>
            {logoutError && <p className="error-message" role="alert">{logoutError}</p>}
          </div>
        </details> : <Link className="button account-button" href="/login"><UserRound size={18} /> Masuk</Link>}
      </div>
    </header>
    <main id="main-content">{children}</main>
  </Session.Provider>
}

export function SignInRequired({ children }: { children: ReactNode }) {
  const { user, loading } = useSession()
  return user ? children : <section className="empty-page">
    {loading ? <p role="status">Memeriksa sesi…</p> : <>
      <h1>Masuk untuk melanjutkan</h1>
      <p>Analisis, riwayat, dan pengaturan akun tersedia setelah kamu masuk.</p>
      <Link className="button primary" href="/login">Masuk</Link>
    </>}
  </section>
}
