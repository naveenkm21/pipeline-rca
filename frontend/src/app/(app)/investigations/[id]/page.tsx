"use client"

import Link from "next/link"
import { useParams, useRouter } from "next/navigation"
import { useEffect, useMemo, useRef, useState } from "react"
import { ClipboardList, Database, FileText, Loader2, RotateCcw, Trash2, X } from "lucide-react"
import { toast } from "sonner"
import { Button } from "@/components/ui/button"
import { Badge } from "@/components/ui/badge"
import { Tabs, TabsContent, TabsList, TabsTrigger } from "@/components/ui/tabs"
import { Alert, AlertDescription, AlertTitle } from "@/components/ui/alert"
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/components/ui/select"
import { Code, EmptyState, ErrorState, KeyValue, LoadingBlock, ScoreBar, StatusBadge } from "@/components/common"
import { AgentPanel, EvidenceItem, FindingList, HypothesisCard, MetricChart, QueryCard } from "@/components/investigation"
import { LineMap } from "@/components/line-map"
import { GraphLegend, PipelineGraph } from "@/components/pipeline-graph"
import { ConfirmButton } from "@/components/confirm"
import { api, ApiError, streamEvents } from "@/lib/api"
import { useApi } from "@/lib/use-api"
import { fmtDate, fmtRelative, MODE_LABELS, pctPoints, parseTs } from "@/lib/format"
import { lineTone, plainHeadline, stopNotes } from "@/lib/narrative"
import { cn } from "@/lib/utils"
import type { InvestigationDetail, InvestigationSummary, Pipeline, Report } from "@/lib/types"

export default function WorkspacePage() {
  const { id } = useParams<{ id: string }>()
  const router = useRouter()
  const { data: inv, error, loading, reload } = useApi<InvestigationDetail>(`/api/investigations/${id}`)
  const active = inv?.status === "pending" || inv?.status === "running"
  const pipeline = useApi<Pipeline>(inv?.pipeline_id ? `/api/pipelines/${inv.pipeline_id}` : null)
  const report = useApi<{ report: Report }>(inv?.has_report ? `/api/investigations/${id}/report` : null)
  const all = useApi<InvestigationSummary[]>("/api/investigations")
  const [stop, setStop] = useState<string | null>(null)
  const [live, setLive] = useState<"sse" | "poll" | "off">("off")
  const reloadRef = useRef(reload)
  reloadRef.current = reload

  // Live progress: SSE snapshots trigger a refresh of the detail; fall back to polling if the stream drops.
  useEffect(() => {
    if (!active) return
    let pollId: ReturnType<typeof setInterval> | undefined
    let throttle: ReturnType<typeof setTimeout> | undefined
    setLive("sse")
    const stop = streamEvents(`/api/investigations/${id}/stream`, (ev) => {
      if (ev === "snapshot" || ev === "done") {
        clearTimeout(throttle)
        throttle = setTimeout(() => reloadRef.current(), 150)
      }
    }, () => {
      reloadRef.current()
      setLive("poll")
      pollId = setInterval(() => reloadRef.current(), 2000)
    })
    return () => {
      stop()
      clearInterval(pollId)
      clearTimeout(throttle)
      setLive("off")
    }
  }, [active, id])

  const rep = report.data?.report
  const hypotheses = rep?.hypotheses?.length ? rep.hypotheses : inv?.hypotheses ?? []
  const rootKey = rep?.root_cause?.asset_key ?? null
  const done = inv?.agents.filter((a) => a.status === "completed" || a.status === "skipped").length ?? 0
  const obs = inv?.structured_incident?.observation ?? null

  const timeline = useMemo(() => (inv?.agents ?? [])
    .flatMap((a) => a.progress_log.map((l) => ({ ...l, agent: a.label })))
    .sort((a, b) => a.t.localeCompare(b.t)), [inv])

  const [findingFilter, setFindingFilter] = useState("all")
  const findingTypes = useMemo(() => Array.from(new Set(inv?.findings.map((f) => f.finding_type) ?? [])).sort(), [inv])
  const findings = (inv?.findings ?? []).filter((f) => findingFilter === "all" || f.finding_type === findingFilter)

  async function rerun() {
    try {
      await api(`/api/investigations/${id}/rerun`, { method: "POST" })
      toast.success("Investigation restarted")
      report.setData(null)
      reload()
    } catch (e) {
      toast.error(e instanceof ApiError ? e.full : String(e))
    }
  }
  async function remove() {
    try {
      await api(`/api/investigations/${id}`, { method: "DELETE" })
      toast.success("Investigation deleted")
      router.push("/history")
    } catch (e) {
      toast.error(e instanceof ApiError ? e.full : String(e))
      throw e
    }
  }

  if (error) return <ErrorState error={error} onRetry={reload} />
  if (loading || !inv) return <LoadingBlock rows={5} />

  const root = rep?.root_cause ?? null
  const tone = lineTone(rep?.conclusion, root)
  const notes = stopNotes(inv.findings)
  const running = inv.agents.find((a) => a.status === "running")
  const ruledOut = hypotheses.filter((h) => h.status === "rejected")
  const open = hypotheses.filter((h) => h.status !== "rejected" && h.key !== root?.key)
  const commit = root?.supporting.find((e) => e.kind === "git_commit" && e.finding_id)
  const change = commit && inv.findings.find((f) => f.source?.finding_id === commit.finding_id)
  const diff = typeof change?.data?.diff === "string" ? change.data.diff : null
  const stopFindings = stop ? inv.findings.filter((f) => f.asset_key === stop) : []
  const headline = rep ? plainHeadline({ conclusion: rep.conclusion, root, incident: inv.structured_incident, observation: obs }) : null

  return (
    <>
      <div className="mb-6 flex flex-col gap-4 lg:flex-row lg:items-start lg:justify-between">
        <div className="min-w-0">
          <p className="flex flex-wrap items-center gap-x-2 gap-y-1 text-[15px] text-muted-foreground">
            {headline && <span className="text-foreground">{inv.title}</span>}
            <span>{[inv.pipeline_name ?? "—", MODE_LABELS[inv.mode] ?? inv.mode, fmtDate(inv.created_at)].join(" · ")}</span>
            {live === "sse" && <Badge variant="outline"><span className="size-1.5 rounded-full bg-primary motion-safe:animate-pulse" /> live</Badge>}
            {live === "poll" && active && <Badge variant="outline">polling</Badge>}
          </p>
          <h1 className="mt-1 max-w-[34ch] text-[28px] leading-[1.15] font-semibold text-balance break-words md:text-[34px]">{headline ?? inv.title}</h1>
          {rep ? (
            <p className="mt-3 flex max-w-[100ch] flex-wrap items-baseline gap-x-2 text-[15px] text-muted-foreground"><StatusBadge status={rep.conclusion} /> <span className="min-w-0 flex-1 basis-72">{rep.uncertainty}</span></p>
          ) : (
            <p className="mt-2 text-[15px] text-muted-foreground">{active ? running ? `${running.label} is working. ${done} of ${inv.agents.length} agents finished.` : "Waiting to start." : <StatusBadge status={inv.status} />}</p>
          )}
        </div>
        <div className="flex shrink-0 flex-wrap gap-2">
          {inv.has_report && <Button asChild><Link href={`/investigations/${id}/report`}><FileText /> Read report</Link></Button>}
          <Button variant="outline" onClick={rerun} disabled={active}><RotateCcw /> Re-run</Button>
          <ConfirmButton title="Delete this investigation?" onConfirm={remove}
            description="Its agent outputs, findings, hypotheses, query log, report and any files attached to it will be removed. This cannot be undone."
            trigger={<Button variant="outline" size="icon" disabled={active} aria-label="Delete investigation"><Trash2 /></Button>} />
        </div>
      </div>

      {inv.status === "failed" && (
        <Alert variant="destructive" className="mb-6"><AlertTitle>The investigation failed</AlertTitle><AlertDescription>{inv.error}</AlertDescription></Alert>
      )}

      {inv.dependency_path.length > 0 && (
        <section aria-label="Pipeline line" className="mb-6 rounded-lg border bg-card px-3 pt-5 pb-3 md:px-5">
          <LineMap path={inv.dependency_path} graph={pipeline.data?.graph} rootKey={rootKey} tone={tone} notes={notes} selected={stop} onSelect={setStop} />
          <p className="mt-2 text-[13px] text-muted-foreground">
            Data flows {inv.dependency_path.length > 1 ? "from the source to the dashboard" : "through one asset"}. Pick a stop to see its evidence.
            {Object.keys(notes).length > 0 && ` Figures compare ${obs?.date ?? "the incident day"} with the usual level.`}
          </p>
        </section>
      )}

      <div className="grid grid-cols-1 items-start gap-6 lg:grid-cols-[minmax(0,1fr)_320px] xl:grid-cols-[232px_minmax(0,1fr)_340px]">
        <nav aria-label="Your investigations" className="sticky top-20 hidden max-h-[calc(100dvh-6rem)] overflow-y-auto xl:block">
          <h2 className="mb-2 px-2 text-[15px] font-semibold">Investigations</h2>
          <ul className="space-y-0.5">
            {(all.data ?? []).map((i) => (
              <li key={i.id}>
                <Link href={`/investigations/${i.id}`} aria-current={i.id === id ? "page" : undefined}
                  className={cn("block rounded-md px-2 py-2 text-sm leading-snug transition-colors hover:bg-muted", i.id === id && "bg-accent font-medium")}>
                  {i.title}
                  <span className="block text-[13px] font-normal text-muted-foreground">{fmtRelative(i.created_at)}</span>
                </Link>
              </li>
            ))}
          </ul>
        </nav>

        <Tabs key={active ? "live" : "done"} defaultValue={active || inv.status === "failed" ? "run" : "cause"} className="min-w-0">
          <div className="overflow-x-auto overflow-y-hidden border-b">
            <TabsList variant="line" className="h-10! gap-3">
              <TabsTrigger value="cause">Cause</TabsTrigger>
              <TabsTrigger value="hypotheses">Hypotheses ({hypotheses.length})</TabsTrigger>
              <TabsTrigger value="evidence">Findings ({inv.findings.length})</TabsTrigger>
              <TabsTrigger value="queries">Queries ({inv.queries.length})</TabsTrigger>
              <TabsTrigger value="graph">Full map</TabsTrigger>
              <TabsTrigger value="run">How it ran</TabsTrigger>
            </TabsList>
          </div>

          <TabsContent value="cause" className="mt-5 space-y-8 text-[15px]">
            {root && (
              <section>
                <h2 className="text-lg font-semibold">What we found</h2>
                <p className="mt-1 font-mono text-[13px] break-words">{root.title}</p>
                {root.validation?.summary && <p className="mt-2 max-w-[75ch] first-letter:uppercase">{root.validation.summary}</p>}
                <div className="mt-3 flex items-center gap-3 text-sm text-muted-foreground">Share of the change explained <ScoreBar value={root.explained_fraction} /></div>
                {change && diff && (
                  <>
                    <h3 className="mt-6 font-semibold">{rep?.conclusion === "confirmed" ? "The change that caused it" : "The suspected change"}</h3>
                    <p className="mb-2 text-sm text-muted-foreground">{[change.data.message, change.source.author, change.source.date && fmtDate(change.source.date)].filter(Boolean).join(" · ")}</p>
                    <Code>{diff}</Code>
                  </>
                )}
              </section>
            )}
            {rep && !root && (
              <section>
                <h2 className="text-lg font-semibold">What we found</h2>
                <p className="mt-1 max-w-[75ch]">{rep.headline}. The root cause could not be conclusively identified from the available evidence.</p>
              </section>
            )}
            {obs && (
              <section>
                <h2 className="text-lg font-semibold">The metric</h2>
                <p className="mt-1 mb-3">Measured in the warehouse: <span className="font-semibold tabular-nums">{pctPoints(obs.measured_change_pct)}</span> on {obs.date} against {obs.baseline.replace(/_/g, " ")}
                  <span className="text-muted-foreground"> ({obs.status.replace(/_/g, " ")})</span></p>
                {obs.series?.length > 0 && <MetricChart obs={obs} tone={tone} />}
              </section>
            )}
            <section>
              <h2 className="text-lg font-semibold">What was reported</h2>
              <p className="mt-1 max-w-[75ch] whitespace-pre-line">{inv.incident.description}</p>
              {inv.uploads.length > 0 && (
                <div className="mt-3 flex flex-wrap gap-1.5">{inv.uploads.map((u) => <Badge key={u.id} variant="secondary" className="font-mono">{u.filename} · {u.doc_type}</Badge>)}</div>
              )}
              {inv.structured_incident ? (
                <>
                  <dl className="mt-4 grid grid-cols-2 gap-4 border-t pt-4 sm:grid-cols-3">
                    <KeyValue label="Metric">{inv.structured_incident.metric ?? "—"}</KeyValue>
                    <KeyValue label="Measured from" className="[&_dd]:whitespace-normal [&_dd]:break-words">{inv.structured_incident.metric_asset ? `${inv.structured_incident.metric_asset}.${inv.structured_incident.metric_column}` : "—"}</KeyValue>
                    <KeyValue label="Symptom">{inv.structured_incident.symptom.replace(/_/g, " ")}</KeyValue>
                    <KeyValue label="Reported change">{pctPoints(inv.structured_incident.reported_change_pct)}</KeyValue>
                    <KeyValue label="Period">{inv.structured_incident.period_start ?? "—"} to {inv.structured_incident.period_end ?? "—"}</KeyValue>
                    <KeyValue label="Baseline">{inv.structured_incident.baseline?.replace(/_/g, " ") ?? "—"}</KeyValue>
                  </dl>
                  {inv.structured_incident.missing_information.length > 0 && <p className="mt-3 text-sm text-warn">Missing information: {inv.structured_incident.missing_information.join("; ")}</p>}
                </>
              ) : active && <p className="mt-3 flex items-center gap-2 text-sm text-muted-foreground"><Loader2 className="size-4 animate-spin" /> Reading the incident…</p>}
            </section>
          </TabsContent>

          <TabsContent value="hypotheses" className="mt-5 space-y-3">
            {hypotheses.length === 0 ? (
              <EmptyState icon={ClipboardList} title={active ? "Hypotheses are generated by agent 4" : "No hypotheses"}
                description={active ? "They appear here once Hypothesis Testing has run." : "No candidate cause had any supporting evidence."} />
            ) : hypotheses.map((h, i) => (
              <HypothesisCard key={h.key ?? h.id ?? i} h={h} defaultOpen={i === 0}
                queries={h.key ? inv.queries.filter((q) => q.hypothesis_key === h.key) : []} />
            ))}
          </TabsContent>

          <TabsContent value="evidence" className="mt-5 space-y-3">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <p className="text-sm text-muted-foreground">Every finding records its source so it can be traced.</p>
              <Select value={findingFilter} onValueChange={setFindingFilter}>
                <SelectTrigger className="w-48" aria-label="Filter findings by type"><SelectValue /></SelectTrigger>
                <SelectContent>
                  <SelectItem value="all">All types</SelectItem>
                  {findingTypes.map((t) => <SelectItem key={t} value={t}>{t.replace(/_/g, " ")}</SelectItem>)}
                </SelectContent>
              </Select>
            </div>
            <FindingList findings={findings} />
          </TabsContent>

          <TabsContent value="queries" className="mt-5 space-y-3">
            {inv.queries.length === 0 ? (
              <EmptyState icon={Database} title="No diagnostic queries" description="Queries appear here as agents run them. Each one is validated as a read-only SELECT before execution." />
            ) : inv.queries.map((q) => <QueryCard key={q.id} q={q} compact />)}
          </TabsContent>

          <TabsContent value="graph" className="mt-5 space-y-3">
            {pipeline.error && <ErrorState error={pipeline.error} onRetry={pipeline.reload} />}
            {pipeline.data?.graph ? (
              <>
                <PipelineGraph graph={pipeline.data.graph} highlightPath={inv.dependency_path} rootKey={rootKey} height={520} />
                <GraphLegend showPath />
              </>
            ) : !pipeline.error && <LoadingBlock rows={2} />}
          </TabsContent>

          <TabsContent value="run" className="mt-5 space-y-8">
            <section>
              <h2 className="mb-3 text-lg font-semibold">Agents <span className="font-normal text-muted-foreground">{done} of {inv.agents.length} finished</span></h2>
              <AgentPanel agents={inv.agents} />
            </section>
            {inv.stats && Object.keys(inv.stats).length > 0 && (
              <section>
                <h2 className="mb-3 text-lg font-semibold">Run statistics</h2>
                <dl className="grid grid-cols-2 gap-4 sm:grid-cols-3">
                  <KeyValue label="Assets examined">{inv.stats.assets_examined ?? "—"}</KeyValue>
                  <KeyValue label="Queries run">{inv.stats.queries_executed ?? "—"}</KeyValue>
                  <KeyValue label="Queries rejected">{inv.stats.queries_rejected ?? "—"}</KeyValue>
                  <KeyValue label="Chunks retrieved">{inv.stats.retrieved_chunks ?? "—"}</KeyValue>
                  <KeyValue label="Embeddings">{inv.stats.embedder ?? "—"}</KeyValue>
                  <KeyValue label="LLM">{inv.stats.llm ?? "none"}{inv.stats.llm_calls ? ` (${inv.stats.llm_calls} calls)` : ""}</KeyValue>
                </dl>
              </section>
            )}
            <section>
              <h2 className="mb-3 text-lg font-semibold">Timeline</h2>
              {timeline.length === 0 ? <p className="text-sm text-muted-foreground">No events yet.</p> : (
                <ol className="space-y-2">
                  {timeline.map((t, i) => (
                    <li key={i} className="grid gap-x-4 text-sm sm:grid-cols-[88px_170px_minmax(0,1fr)]">
                      <span className="text-muted-foreground tabular-nums">{parseTs(t.t).toLocaleTimeString()}</span>
                      <span className="text-muted-foreground">{t.agent}</span>
                      <span className={cn("break-words", t.type === "error" && "text-fault")}>{t.message}</span>
                    </li>
                  ))}
                </ol>
              )}
            </section>
          </TabsContent>
        </Tabs>

        <aside aria-label="Evidence" className="rounded-lg border bg-card p-4 lg:sticky lg:top-20 lg:max-h-[calc(100dvh-6rem)] lg:overflow-y-auto">
          {stop ? (
            <>
              <div className="mb-3 flex items-start justify-between gap-2">
                <h2 className="min-w-0 font-semibold">Evidence at this stop <span className="block font-mono text-[13px] font-normal break-all text-muted-foreground">{stop}</span></h2>
                <Button variant="ghost" size="icon-sm" onClick={() => setStop(null)} aria-label="Show evidence for the whole result"><X /></Button>
              </div>
              {stopFindings.length ? <FindingList findings={stopFindings} /> : <p className="text-sm text-muted-foreground">Nothing was recorded for this asset.</p>}
            </>
          ) : !rep && inv.has_report && !report.error ? (
            <LoadingBlock rows={3} />
          ) : !rep ? (
            <p className="text-sm text-muted-foreground">{active ? "Evidence for and against the cause appears here when the agents finish." : report.error ? "The report could not be loaded. The findings are still listed on the Findings tab." : "This run produced no report, so there is no evidence to weigh."}</p>
          ) : (
            <div className="space-y-6">
              {root && (
                <>
                  <section>
                    <h2 className="mb-2.5 font-semibold">Why we think so</h2>
                    <ul className="space-y-3">{root.supporting.map((e, i) => <EvidenceItem key={i} e={e} />)}</ul>
                  </section>
                  <section>
                    <h2 className="mb-2.5 font-semibold">Evidence against</h2>
                    {root.contradicting.length ? <ul className="space-y-3">{root.contradicting.map((e, i) => <EvidenceItem key={i} e={e} negative />)}</ul> : <p className="text-sm text-muted-foreground">None found.</p>}
                  </section>
                </>
              )}
              {open.length > 0 && (
                <section>
                  <h2 className="mb-2 font-semibold">Still possible</h2>
                  <ul className="space-y-2 text-sm">{open.map((h, i) => <li key={h.key ?? i} className="flex items-start justify-between gap-2"><span className="min-w-0 break-words">{h.title}</span><StatusBadge status={h.status} /></li>)}</ul>
                </section>
              )}
              {ruledOut.length > 0 && (
                <section>
                  <h2 className="mb-2 font-semibold">Ruled out</h2>
                  <ul className="space-y-2 text-sm text-muted-foreground">{ruledOut.map((h, i) => <li key={h.key ?? i} className="break-words">{h.title}</li>)}</ul>
                </section>
              )}
            </div>
          )}
        </aside>
      </div>
    </>
  )
}
