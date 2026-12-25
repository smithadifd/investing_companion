import type { Metadata, Viewport } from 'next'
import { Inter, JetBrains_Mono } from 'next/font/google'
import './globals.css'
import { Providers } from './providers'
import { AppShell } from '@/components/layout/AppShell'
import { DemoBanner } from '@/components/layout/DemoBanner'

const inter = Inter({ subsets: ['latin'] })

// Ticker symbols only, through the Tailwind class `font-symbol`.
const symbolFont = JetBrains_Mono({
  subsets: ['latin'],
  weight: '500',
  preload: false,
  variable: '--font-symbol',
})

export const metadata: Metadata = {
  title: 'Investing Companion',
  description: 'Self-hosted investing analysis, watchlists, and alerts',
}

export const viewport: Viewport = {
  colorScheme: 'dark',
  themeColor: '#0a0a0a',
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
      <body className={`${inter.className} ${symbolFont.variable} bg-base text-primary`}>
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
