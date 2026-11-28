import type { Metadata } from 'next'
import '@fontsource-variable/geist'
import '@fontsource-variable/geist-mono'
import './globals.css'
import { AppShell } from '@/components/app-shell'

export const metadata: Metadata = {
  title: { default: 'Smart Contract', template: '%s | Smart Contract' },
  description: 'Analisis kerentanan kode Solidity menggunakan TF-IDF dan XGBoost.',
}

export default function RootLayout({ children }: { children: React.ReactNode }) {
  return <html lang="id"><body><AppShell>{children}</AppShell></body></html>
}
