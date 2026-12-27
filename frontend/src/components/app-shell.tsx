"use client"

import Link from "next/link"
import { usePathname, useRouter } from "next/navigation"
import { useTheme } from "next-themes"
import { useState } from "react"
import { BarChart3, LogOut, Menu, Monitor, Moon, Plus, Settings, Sun } from "lucide-react"
import { Button } from "@/components/ui/button"
import { Sheet, SheetContent, SheetTitle, SheetTrigger } from "@/components/ui/sheet"
import {
  DropdownMenu, DropdownMenuContent, DropdownMenuItem, DropdownMenuLabel, DropdownMenuSeparator, DropdownMenuTrigger,
} from "@/components/ui/dropdown-menu"
import { Avatar, AvatarFallback } from "@/components/ui/avatar"
import { useAuth } from "@/lib/auth"
import { cn } from "@/lib/utils"

const NAV = [
  { href: "/dashboard", label: "Overview" },
  { href: "/history", label: "Investigations" },
  { href: "/pipelines", label: "Pipelines" },
  { href: "/evidence", label: "Evidence" },
  { href: "/evaluation", label: "Evaluation" },
]

function isActive(href: string, path: string) {
  return href === "/history" ? path === href || path.startsWith("/investigations/") : path.startsWith(href)
}

/** Two stops on a line, the second one marked: the product's mark. */
export function Logo({ className }: { className?: string }) {
  return (
    <svg viewBox="0 0 34 16" className={cn("h-4 w-[34px]", className)} aria-hidden="true">
      <path d="M6 8H27" stroke="currentColor" strokeWidth="4" strokeLinecap="round" />
      <circle cx="6" cy="8" r="4" fill="var(--bar)" stroke="currentColor" strokeWidth="2.5" />
      <circle cx="26" cy="8" r="6.5" fill="#f2705f" />
    </svg>
  )
}

export function Brand({ href = "/dashboard" }: { href?: string }) {
  return (
    <Link href={href} className="flex items-center gap-2.5 rounded-sm text-[17px] font-semibold focus-visible:outline-2 focus-visible:outline-offset-4 focus-visible:outline-current">
      <Logo /> PipelineRCA
    </Link>
  )
}

export function ThemeToggle({ className }: { className?: string }) {
  const { theme, setTheme } = useTheme()
  return (
    <DropdownMenu>
      <DropdownMenuTrigger asChild>
        <Button variant="ghost" size="icon" aria-label="Change theme" className={className}>
          <Sun className="dark:hidden" />
          <Moon className="hidden dark:block" />
        </Button>
      </DropdownMenuTrigger>
      <DropdownMenuContent align="end">
        {[["light", Sun, "Light"], ["dark", Moon, "Dark"], ["system", Monitor, "System"]].map(([v, Icon, l]) => {
          const I = Icon as typeof Sun
          return (
            <DropdownMenuItem key={v as string} onClick={() => setTheme(v as string)} className={theme === v ? "font-medium" : ""}>
              <I /> {l as string}
            </DropdownMenuItem>
          )
        })}
      </DropdownMenuContent>
    </DropdownMenu>
  )
}

const ON_BAR = "text-bar-foreground hover:bg-white/10 hover:text-bar-foreground aria-expanded:bg-white/10 aria-expanded:text-bar-foreground dark:hover:bg-white/10"

export function AppShell({ children }: { children: React.ReactNode }) {
  const { user, logout } = useAuth()
  const router = useRouter()
  const path = usePathname()
  const [open, setOpen] = useState(false)
  const initials = (user?.full_name || "?").split(" ").map((p) => p[0]).slice(0, 2).join("").toUpperCase()

  const doLogout = async () => {
    await logout()
    router.push("/login")
  }

  return (
    <div className="flex min-h-dvh flex-col">
      <a href="#main" className="sr-only z-50 rounded-md bg-card px-3 py-2 focus:not-sr-only focus:absolute focus:top-2 focus:left-2">Skip to content</a>
      <header className="sticky top-0 z-30 bg-bar text-bar-foreground print:hidden">
        <div className="mx-auto flex h-14 max-w-[1500px] items-center gap-2 px-4 md:px-6">
          <Sheet open={open} onOpenChange={setOpen}>
            <SheetTrigger asChild>
              <Button variant="ghost" size="icon" className={cn("-ml-2 lg:hidden", ON_BAR)} aria-label="Open navigation"><Menu /></Button>
            </SheetTrigger>
            <SheetContent side="left" className="w-72 p-5">
              <SheetTitle>Menu</SheetTitle>
              <nav className="mt-2 flex flex-col" aria-label="Main">
                {[...NAV, { href: "/settings", label: "Settings" }].map(({ href, label }) => (
                  <Link key={href} href={href} onClick={() => setOpen(false)} aria-current={isActive(href, path) ? "page" : undefined}
                    className={cn("rounded-md px-3 py-2.5 text-base hover:bg-muted", isActive(href, path) && "bg-accent font-semibold")}>{label}</Link>
                ))}
              </nav>
            </SheetContent>
          </Sheet>
          <Brand />
          <nav className="ml-6 hidden h-full items-stretch gap-1 lg:flex" aria-label="Main">
            {NAV.map(({ href, label }) => (
              <Link key={href} href={href} aria-current={isActive(href, path) ? "page" : undefined}
                className={cn("flex items-center border-b-[3px] border-transparent px-3 pt-[3px] text-[15px] text-bar-foreground/80 transition-colors hover:text-bar-foreground focus-visible:outline-2 focus-visible:-outline-offset-4 focus-visible:outline-current",
                  isActive(href, path) && "border-[#f2705f] font-medium text-bar-foreground")}>{label}</Link>
            ))}
          </nav>
          <div className="flex-1" />
          <Button asChild className="bg-bar-foreground text-[#0b3b36] hover:bg-white">
            <Link href="/investigations/new" aria-label="New investigation"><Plus /> <span className="hidden sm:inline">New investigation</span></Link>
          </Button>
          <ThemeToggle className={ON_BAR} />
          <DropdownMenu>
            <DropdownMenuTrigger asChild>
              <Button variant="ghost" size="icon" aria-label="Account menu" className={cn("rounded-full", ON_BAR)}>
                <Avatar className="size-7"><AvatarFallback className="bg-bar-foreground/15 text-xs text-bar-foreground">{initials}</AvatarFallback></Avatar>
              </Button>
            </DropdownMenuTrigger>
            <DropdownMenuContent align="end" className="w-56">
              <DropdownMenuLabel>
                <div className="truncate">{user?.full_name}</div>
                <div className="truncate text-xs font-normal text-muted-foreground">{user?.email}</div>
              </DropdownMenuLabel>
              <DropdownMenuSeparator />
              <DropdownMenuItem onClick={() => router.push("/settings")}><Settings /> Profile & settings</DropdownMenuItem>
              <DropdownMenuItem onClick={() => router.push("/evaluation")}><BarChart3 /> Evaluation</DropdownMenuItem>
              <DropdownMenuSeparator />
              <DropdownMenuItem onClick={doLogout}><LogOut /> Log out</DropdownMenuItem>
            </DropdownMenuContent>
          </DropdownMenu>
        </div>
      </header>
      <main id="main" className="mx-auto w-full max-w-[1500px] flex-1 px-4 py-6 md:px-6 md:py-8 print:max-w-none print:p-0">{children}</main>
      <footer className="mx-auto w-full max-w-[1500px] px-4 pb-6 text-[13px] text-muted-foreground md:px-6 print:hidden">Read-only diagnostics: PipelineRCA never changes your pipelines or data.</footer>
    </div>
  )
}
