import type { Metadata, Viewport } from 'next'
import { Inter } from 'next/font/google'
import './globals.css'
import { Providers } from './providers'
import { AppShell } from '@/components/layout/AppShell'
import { DemoBanner } from '@/components/layout/DemoBanner'

const inter = Inter({ subsets: ['latin'] })

export const metadata: Metadata = {
  title: 'Investing Companion',
  description: 'Self-hosted investing analysis, watchlists, and alerts',
}

export const viewport: Viewport = {
  colorScheme: 'dark',
}

export default function RootLayout({
  children,
}: {
  children: React.ReactNode
}) {
  return (
    // The app is dark only. The class is part of the server HTML, so it holds
    // before hydration and without JavaScript.
    <html lang="en" className="dark">
      <body className={inter.className}>
        <DemoBanner />
        <Providers>
          <AppShell>
            {children}
          </AppShell>
        </Providers>
      </body>
    </html>
  )
}
