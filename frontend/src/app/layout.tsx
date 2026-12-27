import type { Metadata } from "next"
import { Barlow, IBM_Plex_Mono } from "next/font/google"
import "./globals.css"
import { Providers } from "@/components/providers"

const sans = Barlow({ variable: "--font-barlow", subsets: ["latin"], weight: ["400", "500", "600"] })
const mono = IBM_Plex_Mono({ variable: "--font-plex-mono", subsets: ["latin"], weight: ["400", "500"] })

export const metadata: Metadata = {
  title: { default: "PipelineRCA", template: "%s · PipelineRCA" },
  description: "Dependency-aware multi-agent root cause analysis for data engineering pipelines.",
}

export default function RootLayout({ children }: Readonly<{ children: React.ReactNode }>) {
  return (
    <html lang="en" suppressHydrationWarning className={`${sans.variable} ${mono.variable}`}>
      <body className="font-sans antialiased">
        <Providers>{children}</Providers>
      </body>
    </html>
  )
}
