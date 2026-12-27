"use client"

import Link from "next/link"
import { Bar, BarChart, ResponsiveContainer, Tooltip, XAxis } from "recharts"
import { ClipboardList, Plus, Workflow } from "lucide-react"
import { Button } from "@/components/ui/button"
import { EmptyState, ErrorState, LoadingBlock, StatusBadge } from "@/components/common"
import { LineMap } from "@/components/line-map"
import { useApi } from "@/lib/use-api"
import { categoryLabel, fmtRelative } from "@/lib/format"
import { lineTone, plainHeadline, reportNotes } from "@/lib/narrative"
import type { InvestigationSummary, Pipeline, Report } from "@/lib/types"

type Overview = {
  totals: { total: number; completed: number; running: number; pending: number; failed: number }
  recent: InvestigationSummary[]
  categories: { category: string; count: number }[]
  conclusions: { conclusion: string; count: number }[]
  activity: { date: string; created: number; completed: number }[]
  pipelines: {
    id: string; name: string; assets: number; edges: number; runs_observed: number; failed_runs: number; dq_tests: number
    dq_failures: number; has_run_metadata: boolean; has_dq_results: boolean; last_investigation: InvestigationSummary | null
  }[]
}

const tooltipStyle = { background: "var(--popover)", border: "1px solid var(--border)", borderRadius: 8, fontSize: 12, color: "var(--popover-foreground)" }

function summarise(d: Overview) {
  const by = (k: string) => d.conclusions.find((c) => c.conclusion === k)?.count ?? 0
  const parts = [[by("confirmed"), "confirmed"], [by("strongly_supported"), "strongly supported"], [by("inconclusive"), "inconclusive"],
    [d.totals.pending, "in progress"], [d.totals.failed, "failed"]].filter(([n]) => n).map(([n, l]) => `${n} ${l}`)
  return `${d.totals.total} investigation${d.totals.total === 1 ? "" : "s"}${parts.length ? `: ${parts.join(", ")}` : ""}.`
}

export default function DashboardPage() {
  const { data, error, loading, reload } = useApi<Overview>("/api/dashboard", { poll: 10000 })
  const latest = data?.recent.find((i) => i.status === "completed")

  return (
    <>
      {error && <ErrorState error={error} onRetry={reload} />}
      {loading && !data && <LoadingBlock rows={4} />}
      {data && (
        <div className="space-y-10">
          {latest ? <Latest inv={latest} summary={summarise(data)} /> : (
            <section className="rounded-lg border bg-card px-5 py-8 md:px-8">
              <h1 className="max-w-[24ch] text-[30px] leading-tight font-semibold text-balance md:text-[36px]">Which number looks wrong?</h1>
              <p className="mt-2 max-w-[65ch] text-base text-muted-foreground">Describe it, and five agents trace it back through the pipeline to where the change starts. The demo pipeline comes with a sample incident you can use.</p>
              <Button asChild size="lg" className="mt-5"><Link href="/investigations/new"><Plus /> New investigation</Link></Button>
              {data.totals.total > 0 && <p className="mt-4 text-sm text-muted-foreground">{summarise(data)}</p>}
            </section>
          )}

          <div className="grid grid-cols-1 gap-x-10 gap-y-10 lg:grid-cols-[minmax(0,1.5fr)_minmax(0,1fr)]">
            <section>
              <Heading title="Recent investigations" href="/history" link="See all" />
              {data.recent.length === 0 ? <EmptyState icon={ClipboardList} title="No investigations yet" description="They are listed here once you start one." /> : (
                <ul className="divide-y rounded-lg border bg-card">
                  {data.recent.map((i) => (
                    <li key={i.id}>
                      <Link href={`/investigations/${i.id}`} className="flex items-center gap-4 px-4 py-3 transition-colors first:rounded-t-lg hover:bg-muted/60 focus-visible:outline-2 focus-visible:-outline-offset-2 focus-visible:outline-ring">
                        <span className="min-w-0 flex-1">
                          <span className="block truncate text-[15px] font-medium">{i.title}</span>
                          <span className="block truncate text-sm text-muted-foreground">{i.root_cause_category && i.status === "completed" ? `${categoryLabel(i.root_cause_category)} · ` : ""}{i.pipeline_name ?? "—"} · {fmtRelative(i.created_at)}</span>
                        </span>
                        <StatusBadge status={i.status === "completed" ? i.conclusion ?? i.status : i.status} />
                      </Link>
                    </li>
                  ))}
                </ul>
              )}
            </section>

            <section>
              <Heading title="Pipelines" href="/pipelines" link="Open explorer" />
              {data.pipelines.length === 0 ? <EmptyState icon={Workflow} title="No pipelines" action={<Button asChild><Link href="/pipelines">Add a pipeline</Link></Button>} /> : (
                <ul className="divide-y rounded-lg border bg-card">
                  {data.pipelines.map((p) => (
                    <li key={p.id}>
                      <Link href={`/pipelines?id=${p.id}`} className="block px-4 py-3 transition-colors hover:bg-muted/60 focus-visible:outline-2 focus-visible:-outline-offset-2 focus-visible:outline-ring">
                        <span className="flex items-baseline justify-between gap-3"><span className="truncate text-[15px] font-medium">{p.name}</span><span className="shrink-0 text-sm text-muted-foreground">{p.assets} assets</span></span>
                        <span className="block text-sm text-muted-foreground">
                          {!p.has_run_metadata ? "No run metadata" : p.failed_runs ? <span className="font-medium text-fault">{p.failed_runs} failed run{p.failed_runs > 1 ? "s" : ""}</span> : `Last ${p.runs_observed} runs OK`}
                          {" · "}
                          {!p.has_dq_results ? "no test results" : p.dq_failures ? <span className="font-medium text-warn">{p.dq_failures} of {p.dq_tests} tests failing</span> : `${p.dq_tests} tests passing`}
                        </span>
                      </Link>
                    </li>
                  ))}
                </ul>
              )}
            </section>
          </div>

          {data.totals.total > 0 && (
            <div className="grid grid-cols-1 gap-x-10 gap-y-8 border-t pt-8 lg:grid-cols-[minmax(0,1.5fr)_minmax(0,1fr)]">
              <section>
                <h2 className="text-lg font-semibold">Investigations per day, last 14 days</h2>
                <div className="mt-3 h-36">
                  <ResponsiveContainer>
                    <BarChart data={data.activity.map((a) => ({ ...a, day: a.date.slice(5) }))} margin={{ left: 0, right: 0, top: 4, bottom: 0 }}>
                      <XAxis dataKey="day" tick={{ fontSize: 12, fill: "var(--muted-foreground)" }} stroke="var(--border)" tickLine={false} />
                      <Tooltip contentStyle={tooltipStyle} cursor={{ fill: "var(--muted)" }} />
                      <Bar dataKey="created" name="Started" fill="var(--chart-1)" isAnimationActive={false} maxBarSize={28} />
                      <Bar dataKey="completed" name="Completed" fill="var(--chart-3)" isAnimationActive={false} maxBarSize={28} />
                    </BarChart>
                  </ResponsiveContainer>
                </div>
                <p className="mt-1 flex gap-4 text-[13px] text-muted-foreground"><span className="flex items-center gap-1.5"><span className="size-2.5 bg-(--chart-1)" /> Started</span><span className="flex items-center gap-1.5"><span className="size-2.5 bg-(--chart-3)" /> Completed</span></p>
              </section>
              <section>
                <h2 className="text-lg font-semibold">Causes so far</h2>
                {data.categories.length === 0 ? <p className="mt-2 text-sm text-muted-foreground">Nothing to show until an investigation completes.</p> : (
                  <dl className="mt-2 text-[15px]">{data.categories.map((c) => <div key={c.category} className="flex justify-between gap-3 py-1"><dt>{categoryLabel(c.category)}</dt><dd className="tabular-nums">{c.count}</dd></div>)}</dl>
                )}
              </section>
            </div>
          )}
        </div>
      )}
    </>
  )
}

function Heading({ title, href, link }: { title: string; href: string; link: string }) {
  return (
    <div className="mb-3 flex items-baseline justify-between gap-3">
      <h2 className="text-lg font-semibold">{title}</h2>
      <Link href={href} className="text-[15px] text-primary underline-offset-4 hover:underline">{link}</Link>
    </div>
  )
}

/** The newest finished investigation, answered in one sentence and drawn on its line. */
function Latest({ inv, summary }: { inv: InvestigationSummary; summary: string }) {
  const { data, error } = useApi<{ report: Report }>(`/api/investigations/${inv.id}/report`)
  const pipeline = useApi<Pipeline>(inv.pipeline_id ? `/api/pipelines/${inv.pipeline_id}` : null)
  const r = data?.report
  return (
    <section className="rounded-lg border bg-card px-4 pt-6 pb-5 md:px-8 md:pt-8">
      <p className="text-[15px] text-muted-foreground">Latest result: {inv.title}, {inv.pipeline_name ?? "no pipeline"}</p>
      <h1 className="mt-1.5 max-w-[30ch] text-[28px] leading-[1.15] font-semibold text-balance break-words md:text-[36px]">
        {r ? plainHeadline({ conclusion: r.conclusion, root: r.root_cause, incident: r.structured_incident, observation: r.metric_observation }) : inv.title}
      </h1>
      <div className="mt-6 min-h-[130px]">
        {r && <LineMap path={r.dependency_path} graph={pipeline.data?.graph ?? { nodes: r.propagation.map((p) => ({ key: p.asset, name: p.name })), edges: [] }}
          rootKey={r.root_cause?.asset_key} tone={lineTone(r.conclusion, r.root_cause)} notes={reportNotes(r)} />}
        {error && <p className="text-sm text-muted-foreground">The report could not be loaded. Open the investigation to see its details.</p>}
      </div>
      <div className="mt-4 flex flex-wrap items-center gap-x-4 gap-y-3">
        <Button asChild><Link href={`/investigations/${inv.id}`}>See the evidence</Link></Button>
        <Button asChild variant="outline"><Link href={`/investigations/${inv.id}/report`}>Read the report</Link></Button>
        <p className="text-sm text-muted-foreground">{summary}</p>
      </div>
    </section>
  )
}
