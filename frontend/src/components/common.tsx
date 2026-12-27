"use client"

import { AlertTriangle, CheckCircle2, CircleDashed, Loader2, MinusCircle, XCircle } from "lucide-react"
import { Badge } from "@/components/ui/badge"
import { Alert, AlertDescription, AlertTitle } from "@/components/ui/alert"
import { Button } from "@/components/ui/button"
import { Skeleton } from "@/components/ui/skeleton"
import { cn } from "@/lib/utils"
import { CONCLUSION_LABELS } from "@/lib/format"
import type { ApiError } from "@/lib/api"

const STATUS_STYLE: Record<string, string> = {
  completed: "bg-emerald-600/10 text-emerald-800 dark:text-emerald-300",
  supported: "bg-emerald-600/10 text-emerald-800 dark:text-emerald-300",
  confirmed: "bg-emerald-600/10 text-emerald-800 dark:text-emerald-300",
  accepted: "bg-emerald-600/10 text-emerald-800 dark:text-emerald-300",
  running: "bg-primary/10 text-primary",
  pending: "bg-muted text-muted-foreground",
  strongly_supported: "bg-primary/10 text-primary",
  unresolved: "bg-amber-500/15 text-warn",
  inconclusive: "bg-amber-500/15 text-warn",
  failed: "bg-fault/10 text-fault",
  rejected: "bg-muted text-muted-foreground",
  skipped: "bg-muted text-muted-foreground",
}

export function StatusBadge({ status, className }: { status?: string | null; className?: string }) {
  if (!status) return <span className="text-muted-foreground">—</span>
  const text = CONCLUSION_LABELS[status] ?? status.replace(/_/g, " ")
  const label = text[0].toUpperCase() + text.slice(1)
  return (
    <Badge variant="outline" className={cn("border-transparent", STATUS_STYLE[status] ?? "", className)}>
      {status === "running" && <Loader2 className="animate-spin" />}
      {label}
    </Badge>
  )
}

export function StatusIcon({ status, className }: { status: string; className?: string }) {
  const c = cn("size-4 shrink-0", className)
  if (status === "completed") return <CheckCircle2 className={cn(c, "text-emerald-600 dark:text-emerald-400")} aria-label="completed" />
  if (status === "running") return <Loader2 className={cn(c, "animate-spin text-primary")} aria-label="running" />
  if (status === "failed") return <XCircle className={cn(c, "text-fault")} aria-label="failed" />
  if (status === "skipped") return <MinusCircle className={cn(c, "text-muted-foreground")} aria-label="skipped" />
  return <CircleDashed className={cn(c, "text-muted-foreground")} aria-label="pending" />
}

export function PageHeader({ title, description, actions }: { title: string; description?: React.ReactNode; actions?: React.ReactNode }) {
  return (
    <div className="mb-6 flex flex-col gap-3 sm:flex-row sm:items-start sm:justify-between">
      <div className="min-w-0">
        <h1 className="text-2xl font-semibold text-balance">{title}</h1>
        {description && <div className="mt-1 max-w-[95ch] text-[15px] text-muted-foreground">{description}</div>}
      </div>
      {actions && <div className="flex shrink-0 flex-wrap items-center gap-2">{actions}</div>}
    </div>
  )
}

export function ErrorState({ error, onRetry }: { error: ApiError | Error; onRetry?: () => void }) {
  return (
    <Alert variant="destructive">
      <AlertTriangle />
      <AlertTitle>Something went wrong</AlertTitle>
      <AlertDescription>
        <p className="whitespace-pre-line">{"full" in error ? (error as ApiError).full : error.message}</p>
        {onRetry && (
          <Button size="sm" variant="outline" className="mt-2" onClick={onRetry}>
            Try again
          </Button>
        )}
      </AlertDescription>
    </Alert>
  )
}

export function EmptyState({ icon: Icon, title, description, action }: {
  icon: React.ComponentType<{ className?: string }>; title: string; description?: string; action?: React.ReactNode
}) {
  return (
    <div className="flex flex-col items-center justify-center rounded-lg border border-dashed px-6 py-12 text-center">
      <Icon className="mb-3 size-8 text-muted-foreground" />
      <p className="font-medium">{title}</p>
      {description && <p className="mt-1 max-w-md text-sm text-muted-foreground">{description}</p>}
      {action && <div className="mt-4">{action}</div>}
    </div>
  )
}

export function LoadingBlock({ rows = 3 }: { rows?: number }) {
  return (
    <div className="space-y-3" aria-busy="true" aria-label="Loading">
      {Array.from({ length: rows }).map((_, i) => (
        <Skeleton key={i} className="h-16 w-full" />
      ))}
    </div>
  )
}

export function KeyValue({ label, children, className }: { label: string; children: React.ReactNode; className?: string }) {
  return (
    <div className={cn("min-w-0", className)}>
      <dt className="text-[13px] text-muted-foreground">{label}</dt>
      <dd className="mt-0.5 truncate text-sm">{children}</dd>
    </div>
  )
}

/** Code on a dark surface in both themes. Unified diffs get added and removed lines coloured. */
export function Code({ children, className }: { children: React.ReactNode; className?: string }) {
  const isDiff = typeof children === "string" && /^(@@|diff --git|--- )/m.test(children)
  return (
    <pre className={cn("code-block max-h-96", className)}>
      {isDiff ? (children as string).split("\n").map((l, i) => (
        <span key={i} className={cn("block min-h-[1lh]", /^\+(?!\+\+)/.test(l) ? "text-[#9adba8]" : /^-(?!--)/.test(l) ? "text-[#f5998d]" : /^(@@|diff|index|---|\+\+\+)/.test(l) && "text-[#a8a39b]")}>{l}</span>
      )) : children}
    </pre>
  )
}

export function ScoreBar({ value, className }: { value: number | null | undefined; className?: string }) {
  if (value === null || value === undefined) return <span className="text-xs text-muted-foreground">not measured</span>
  const v = Math.max(0, Math.min(1, value))
  return (
    <div className={cn("flex items-center gap-2", className)}>
      <div className="h-1.5 w-24 overflow-hidden rounded-full bg-muted" role="meter" aria-valuenow={Math.round(value * 100)} aria-valuemin={0} aria-valuemax={100}>
        <div className="h-full rounded-full bg-primary" style={{ width: `${v * 100}%` }} />
      </div>
      <span className="text-xs tabular-nums text-muted-foreground">{Math.round(value * 100)}%</span>
    </div>
  )
}
