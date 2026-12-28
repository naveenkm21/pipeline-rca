"use client"

import { useEffect, useMemo, useState } from "react"
import { Bar, BarChart, CartesianGrid, Legend, ResponsiveContainer, Tooltip, XAxis, YAxis } from "recharts"
import { FlaskConical, Info, Loader2, Play, Trash2 } from "lucide-react"
import { toast } from "sonner"
import { Button } from "@/components/ui/button"
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card"
import { Badge } from "@/components/ui/badge"
import { Input } from "@/components/ui/input"
import { Label } from "@/components/ui/label"
import { Checkbox } from "@/components/ui/checkbox"
import { Switch } from "@/components/ui/switch"
import { Progress } from "@/components/ui/progress"
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/components/ui/select"
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui/table"
import { Alert, AlertDescription } from "@/components/ui/alert"
import { EmptyState, ErrorState, LoadingBlock, PageHeader, StatusBadge } from "@/components/common"
import { ConfirmButton } from "@/components/confirm"
import { api, ApiError } from "@/lib/api"
import { useApi } from "@/lib/use-api"
import { categoryLabel, fmtDate, num, pct } from "@/lib/format"

type Options = {
  modes: { id: string; label: string; needs_llm: boolean }[]
  llm: { enabled: boolean; provider: string; configured_model: string | null; models: string[] }
  scenarios: { id: string; title: string; fault_type: string; suite: string }[]
}
type ModeSummary = {
  label: string; mode?: string; model?: string | null; invalid_answers?: number; n_scenarios: number; n_fault: number; n_control: number; localization_accuracy: number | null
  fault_localization_accuracy: number | null; asset_accuracy: number | null; top3_asset_accuracy: number | null
  control_correct_rate: number | null; path_precision: number | null; path_recall: number | null; evidence_precision: number | null
  evidence_recall: number | null; false_diagnosis_rate: number | null; mean_assets_investigated: number | null
  mean_diagnostic_steps: number | null; mean_latency_ms: number | null; median_latency_ms: number | null; errors: number
}
type Experiment = {
  id: string; name: string; modes: string[]; scenario_ids: string[]; status: string; error: string | null; created_at: string
  completed_at: string | null; environment: Record<string, any> // eslint-disable-line @typescript-eslint/no-explicit-any
  summary: { overall: Record<string, ModeSummary>; by_suite: Record<string, Record<string, ModeSummary>> } | null
  runs?: { mode: string; model?: string | null; scenario_id: string; fault_type: string; expected_asset: string | null; predicted_asset: string | null
    predicted_category: string | null; conclusion: string | null; metrics: Record<string, any>; latency_ms: number; error: string | null }[] // eslint-disable-line @typescript-eslint/no-explicit-any
}

const METRICS: { key: keyof ModeSummary; label: string; help: string; kind: "pct" | "num" }[] = [
  { key: "localization_accuracy", label: "Localisation accuracy", help: "correct (asset and category; controls: no fault claimed) / all scenarios", kind: "pct" },
  { key: "fault_localization_accuracy", label: "Fault scenarios", help: "correct / fault scenarios", kind: "pct" },
  { key: "control_correct_rate", label: "Controls correct", help: "no technical fault claimed / control scenarios", kind: "pct" },
  { key: "top3_asset_accuracy", label: "Top-3 asset", help: "true root asset among the top-3 hypotheses / fault scenarios", kind: "pct" },
  { key: "path_recall", label: "Path recall", help: "|predicted path ∩ true propagation path| / |true path|, mean over fault scenarios", kind: "pct" },
  { key: "evidence_precision", label: "Evidence precision", help: "relevant cited items / cited items, mean over scenarios that cited evidence", kind: "pct" },
  { key: "evidence_recall", label: "Evidence recall", help: "relevant cited items / relevant items, mean", kind: "pct" },
  { key: "false_diagnosis_rate", label: "False diagnosis", help: "confident (confirmed / strongly supported) but wrong / all scenarios", kind: "pct" },
  { key: "mean_diagnostic_steps", label: "Steps", help: "mean number of diagnostic steps (queries, retrievals, analyses)", kind: "num" },
  { key: "mean_latency_ms", label: "Latency (ms)", help: "mean wall-clock time per scenario on this machine", kind: "num" },
]

/** Method name, with the model when the method used one. */
const nameOf = (s: ModeSummary) => (s.model ? `${s.label} · ${s.model}` : s.label)

const tooltipStyle = { background: "var(--popover)", border: "1px solid var(--border)", borderRadius: 8, fontSize: 12, color: "var(--popover-foreground)" }

export default function EvaluationPage() {
  const opts = useApi<Options>("/api/evaluation/options")
  const list = useApi<Experiment[]>("/api/evaluation/experiments")
  const [sel, setSel] = useState<string | null>(null)
  useEffect(() => {
    if (!sel && list.data?.length) setSel(list.data[0].id)
  }, [list.data, sel])
  const running = list.data?.some((e) => e.status === "pending" || e.status === "running")
  const exp = useApi<Experiment>(sel ? `/api/evaluation/experiments/${sel}` : null, { poll: running ? 2000 : undefined })
  useEffect(() => {
    if (exp.data && list.data) {
      const old = list.data.find((e) => e.id === exp.data!.id)
      if (old && old.status !== exp.data.status) list.reload()
    }
  }, [exp.data, list])

  async function remove(id: string) {
    try {
      await api(`/api/evaluation/experiments/${id}`, { method: "DELETE" })
      toast.success("Experiment deleted")
      if (sel === id) setSel(null)
      list.reload()
    } catch (e) {
      toast.error(e instanceof ApiError ? e.full : String(e))
      throw e
    }
  }

  return (
    <>
      <PageHeader title="Evaluation" description="Run the framework, baselines and ablations on the synthetic benchmark with known ground truth. Only measured results are shown." />
      <Alert className="mb-6">
        <Info />
        <AlertDescription>
          The benchmark is synthetic and was designed by the same team that built the system, so results are in-distribution and do not show performance on real pipelines.
          Suite A has one fault per scenario; Suite B adds a concurrent, harmless code change to test whether the methods can tell the two apart. See docs/EVALUATION.md.
        </AlertDescription>
      </Alert>
      <div className="grid gap-6 xl:grid-cols-[360px_minmax(0,1fr)]">
        <div className="space-y-6">
          {opts.error ? <ErrorState error={opts.error} /> : opts.data ? <NewExperiment options={opts.data} disabled={!!running} onCreated={(id) => { setSel(id); list.reload() }} /> : <LoadingBlock rows={3} />}
          <Card>
            <CardHeader><CardTitle className="text-lg">Experiments</CardTitle></CardHeader>
            <CardContent>
              {list.error && <ErrorState error={list.error} onRetry={list.reload} />}
              {list.data?.length === 0 && <p className="text-sm text-muted-foreground">No experiments yet.</p>}
              <ul className="space-y-1">
                {list.data?.map((e) => (
                  <li key={e.id} className={`flex items-center gap-2 rounded-md px-2 py-1.5 ${sel === e.id ? "bg-muted" : "hover:bg-muted/50"}`}>
                    <button className="min-w-0 flex-1 text-left" onClick={() => setSel(e.id)}>
                      <div className="truncate text-sm font-medium">{e.name}</div>
                      <div className="text-xs text-muted-foreground">{e.modes.length} methods × {e.scenario_ids.length} scenarios{e.environment?.llm_models?.length > 1 && ` × ${e.environment.llm_models.length} models`} · {fmtDate(e.created_at)}</div>
                    </button>
                    <StatusBadge status={e.status} />
                    <ConfirmButton title={`Delete “${e.name}”?`} description="Its runs and summary will be removed. This cannot be undone." onConfirm={() => remove(e.id)}
                      trigger={<Button variant="ghost" size="icon" className="size-7" disabled={e.status === "pending" || e.status === "running"} aria-label={`Delete ${e.name}`}><Trash2 /></Button>} />
                  </li>
                ))}
              </ul>
            </CardContent>
          </Card>
        </div>
        <div className="min-w-0">
          {!sel ? <EmptyState icon={FlaskConical} title="No experiment selected" description="Configure and run an experiment on the left." />
            : exp.error ? <ErrorState error={exp.error} onRetry={exp.reload} />
            : !exp.data ? <LoadingBlock rows={4} /> : <Results exp={exp.data} />}
        </div>
      </div>
    </>
  )
}

function NewExperiment({ options, disabled, onCreated }: { options: Options; disabled: boolean; onCreated: (id: string) => void }) {
  const [name, setName] = useState(`Experiment ${new Date().toLocaleDateString()}`)
  const [modes, setModes] = useState<string[]>(options.modes.filter((m) => !m.needs_llm).map((m) => m.id))
  const [suite, setSuite] = useState("A")
  const [llm, setLlm] = useState(false)
  const [models, setModels] = useState<string[]>(options.llm.configured_model ? [options.llm.configured_model] : [])
  const [extra, setExtra] = useState("")
  const [busy, setBusy] = useState(false)
  const offered = [...new Set([...options.llm.models, ...models])].sort()
  const chosen = llm ? modes : modes.filter((m) => !options.modes.find((o) => o.id === m)?.needs_llm)
  // The graph-only method never calls a model, so it runs once however many models are compared.
  const batches = chosen.reduce((n, m) => n + (llm && m !== "graph_only" ? models.length : 1), 0)
  function toggleLlm(on: boolean) {
    setLlm(on)
    // Comparing models is the reason to turn this on, so start with the methods where the model decides.
    if (on) setModes(["full", ...options.modes.filter((m) => m.needs_llm).map((m) => m.id)])
    else setModes(options.modes.filter((m) => !m.needs_llm).map((m) => m.id))
  }
  function addModel() {
    const m = extra.trim()
    if (m && !models.includes(m)) setModels((s) => [...s, m])
    setExtra("")
  }
  const scenarios = suite === "all" ? options.scenarios : options.scenarios.filter((s) => s.suite === suite)
  async function run() {
    setBusy(true)
    try {
      const e = await api<Experiment>("/api/evaluation/experiments", { body: { name, modes: chosen, scenario_ids: scenarios.map((s) => s.id), use_llm: llm, llm_models: llm ? models : [] } })
      toast.success("Experiment started")
      onCreated(e.id)
    } catch (e) {
      toast.error(e instanceof ApiError ? e.full : String(e))
    } finally {
      setBusy(false)
    }
  }
  return (
    <Card>
      <CardHeader>
        <CardTitle className="text-lg">New experiment</CardTitle>
        <CardDescription>{batches * scenarios.length} runs. The first run builds the scenario data, which takes a few seconds per scenario.</CardDescription>
      </CardHeader>
      <CardContent className="space-y-4">
        <div className="space-y-1.5"><Label htmlFor="ename">Name</Label><Input id="ename" value={name} onChange={(e) => setName(e.target.value)} maxLength={120} /></div>
        <div className="space-y-1.5">
          <Label htmlFor="suite">Scenarios</Label>
          <Select value={suite} onValueChange={setSuite}>
            <SelectTrigger id="suite" className="w-full"><SelectValue /></SelectTrigger>
            <SelectContent>
              <SelectItem value="A">Suite A: single fault ({options.scenarios.filter((s) => s.suite === "A").length})</SelectItem>
              <SelectItem value="B">Suite B: fault + concurrent change ({options.scenarios.filter((s) => s.suite === "B").length})</SelectItem>
              <SelectItem value="all">Both suites ({options.scenarios.length})</SelectItem>
            </SelectContent>
          </Select>
        </div>
        <label className="flex items-center justify-between gap-2 text-sm">
          <span>Use AI models<span className="block text-xs text-muted-foreground">{options.llm.enabled ? "Off: rule-based agents only." : "No model is set up. Choose one in Settings."}</span></span>
          <Switch checked={llm} onCheckedChange={toggleLlm} disabled={!options.llm.enabled} />
        </label>
        {llm && (
          <fieldset className="space-y-2">
            <legend className="mb-1 text-sm font-medium">Models to compare</legend>
            {offered.map((m) => (
              <label key={m} className="flex items-center gap-2 text-sm">
                <Checkbox checked={models.includes(m)} onCheckedChange={(c) => setModels((s) => c ? [...s, m] : s.filter((x) => x !== m))} />
                <span className="min-w-0 truncate font-mono text-xs">{m}</span>
              </label>
            ))}
            {options.llm.provider === "ollama" ? (
              <p className="text-xs text-muted-foreground">{options.llm.models.length ? "Installed on your Ollama server. To add one, run “ollama pull <model>” and reload this page." : "Ollama could not be reached. Start it and reload this page."}</p>
            ) : (
              <div className="flex gap-2">
                <Input value={extra} onChange={(e) => setExtra(e.target.value)} onKeyDown={(e) => { if (e.key === "Enter") { e.preventDefault(); addModel() } }} placeholder="Model name" aria-label="Add a model by name" maxLength={120} />
                <Button type="button" variant="outline" onClick={addModel} disabled={!extra.trim()}>Add</Button>
              </div>
            )}
          </fieldset>
        )}
        <fieldset className="space-y-2">
          <legend className="mb-1 text-sm font-medium">Methods</legend>
          {options.modes.filter((m) => llm || !m.needs_llm).map((m) => (
            <label key={m.id} className="flex items-center gap-2 text-sm">
              <Checkbox checked={modes.includes(m.id)} onCheckedChange={(c) => setModes((s) => c ? [...s, m.id] : s.filter((x) => x !== m.id))} />
              {m.label}
            </label>
          ))}
        </fieldset>
        <Button className="w-full" onClick={run} disabled={busy || disabled || !chosen.length || (llm && !models.length) || name.trim().length < 2}>
          {busy ? <Loader2 className="animate-spin" /> : <Play />} {disabled ? "An experiment is running" : "Run experiment"}
        </Button>
      </CardContent>
    </Card>
  )
}

function fmt(v: number | null | undefined, kind: "pct" | "num") {
  return kind === "pct" ? pct(v, 1) : num(v, 0)
}

function Results({ exp: raw }: { exp: Experiment }) {
  // While an experiment runs the stored summary is empty ({}); treat it as absent.
  const exp = { ...raw, summary: raw.summary?.overall ? { overall: raw.summary.overall, by_suite: raw.summary.by_suite ?? {} } : null }
  const [scope, setScope] = useState("overall")
  const summary = exp.summary ? (scope === "overall" ? exp.summary.overall : exp.summary.by_suite[scope] ?? {}) : null
  const chart = useMemo(() => summary ? Object.values(summary).map((s) => ({
    mode: nameOf(s), accuracy: (s.localization_accuracy ?? 0) * 100, false: (s.false_diagnosis_rate ?? 0) * 100,
  })) : [], [exp.summary, scope]) // eslint-disable-line react-hooks/exhaustive-deps
  const prog = exp.environment?.progress as { done: number; total: number } | undefined
  const runs = (exp.runs ?? []).filter((r) => scope === "overall" || r.metrics?.suite === scope)

  return (
    <div className="space-y-6">
      <Card>
        <CardHeader>
          <CardTitle className="flex flex-wrap items-center gap-2 text-base">{exp.name} <StatusBadge status={exp.status} /></CardTitle>
          <CardDescription>
            Embeddings: {exp.environment?.embedder ?? "—"} · LLM: {exp.environment?.llm ?? (exp.environment?.use_llm ? "configured" : "none")} · Python {exp.environment?.python ?? "—"} · {exp.environment?.platform ?? ""}
          </CardDescription>
        </CardHeader>
        <CardContent>
          {(exp.status === "running" || exp.status === "pending") && (
            <div className="space-y-1">
              <Progress value={prog ? (prog.done / Math.max(1, prog.total)) * 100 : 0} aria-label="Experiment progress" />
              <p className="text-xs text-muted-foreground">{prog ? `${prog.done} of ${prog.total} runs` : "Starting…"}</p>
            </div>
          )}
          {exp.status === "failed" && <Alert variant="destructive"><AlertDescription>{exp.error}</AlertDescription></Alert>}
          {exp.summary && (
            <Select value={scope} onValueChange={setScope}>
              <SelectTrigger className="w-56" aria-label="Scope"><SelectValue /></SelectTrigger>
              <SelectContent>
                <SelectItem value="overall">All scenarios</SelectItem>
                {Object.keys(exp.summary.by_suite).map((s) => <SelectItem key={s} value={s}>Suite {s}</SelectItem>)}
              </SelectContent>
            </Select>
          )}
        </CardContent>
      </Card>

      {summary && Object.keys(summary).length > 0 && (
        <>
          <Card>
            <CardHeader>
              <CardTitle className="text-lg">Localisation accuracy and false diagnoses</CardTitle>
              <CardDescription>Percent of scenarios. n = {Object.values(summary)[0].n_scenarios} scenarios per method.</CardDescription>
            </CardHeader>
            <CardContent>
              <div style={{ height: 70 + chart.length * 46 }}>
                <ResponsiveContainer>
                  <BarChart data={chart} layout="vertical" margin={{ left: 8, right: 16 }}>
                    <CartesianGrid horizontal={false} strokeDasharray="3 3" className="stroke-border" />
                    <XAxis type="number" domain={[0, 100]} tick={{ fontSize: 11 }} unit="%" stroke="var(--muted-foreground)" />
                    <YAxis type="category" dataKey="mode" width={190} tick={{ fontSize: 11 }} interval={0} stroke="var(--muted-foreground)" />
                    <Tooltip contentStyle={tooltipStyle} cursor={{ fill: "var(--muted)" }} formatter={(v) => `${Number(v).toFixed(1)}%`} />
                    <Legend verticalAlign="top" wrapperStyle={{ fontSize: 12 }} />
                    <Bar dataKey="accuracy" name="Localisation accuracy" fill="var(--chart-1)" radius={[0, 3, 3, 0]} />
                    <Bar dataKey="false" name="False diagnosis rate" fill="var(--chart-5)" radius={[0, 3, 3, 0]} />
                  </BarChart>
                </ResponsiveContainer>
              </div>
            </CardContent>
          </Card>
          <Card>
            <CardHeader><CardTitle className="text-lg">All metrics</CardTitle><CardDescription>Hover a column header for its exact definition and denominator. “—” means the metric does not apply (for example, no control scenarios).</CardDescription></CardHeader>
            <CardContent className="overflow-x-auto">
              <Table>
                <TableHeader>
                  <TableRow>
                    <TableHead>Method</TableHead><TableHead className="text-right">n (fault/control)</TableHead>
                    {METRICS.map((m) => <TableHead key={m.key} className="text-right" title={m.help}>{m.label}</TableHead>)}
                  </TableRow>
                </TableHeader>
                <TableBody>
                  {Object.entries(summary).map(([mode, s]) => (
                    <TableRow key={mode}>
                      <TableCell className="font-medium whitespace-nowrap">{s.label}{s.model && <span className="block font-mono text-xs font-normal text-muted-foreground">{s.model}</span>}{!!s.invalid_answers && <Badge variant="outline" className="mt-1 mr-1" title="The model's reply was not usable JSON or named something that does not exist. Counted as wrong.">{s.invalid_answers} unusable</Badge>}{s.errors > 0 && <Badge variant="destructive" className="ml-2">{s.errors} errors</Badge>}</TableCell>
                      <TableCell className="text-right tabular-nums">{s.n_scenarios} ({s.n_fault}/{s.n_control})</TableCell>
                      {METRICS.map((m) => <TableCell key={m.key} className="text-right tabular-nums">{fmt(s[m.key] as number | null, m.kind)}</TableCell>)}
                    </TableRow>
                  ))}
                </TableBody>
              </Table>
            </CardContent>
          </Card>
        </>
      )}

      {runs.length > 0 && (
        <Card>
          <CardHeader><CardTitle className="text-lg">Individual runs ({runs.length})</CardTitle></CardHeader>
          <CardContent className="max-h-[480px] overflow-auto">
            <Table>
              <TableHeader>
                <TableRow><TableHead>Scenario</TableHead><TableHead>Method</TableHead><TableHead>Expected</TableHead><TableHead>Predicted</TableHead><TableHead>Conclusion</TableHead><TableHead>Correct</TableHead><TableHead className="text-right">ms</TableHead></TableRow>
              </TableHeader>
              <TableBody>
                {runs.map((r, i) => (
                  <TableRow key={i} title={r.metrics?.detail?.answer}>
                    <TableCell className="font-mono text-xs">{r.scenario_id}</TableCell>
                    <TableCell className="text-xs">{r.mode.replace(/_/g, " ")}{r.model && <span className="block font-mono text-muted-foreground">{r.model}</span>}</TableCell>
                    <TableCell className="text-xs">{r.expected_asset ? <><span className="font-mono">{r.expected_asset}</span><br /><span className="text-muted-foreground">{categoryLabel(r.fault_type)}</span></> : "no fault (control)"}</TableCell>
                    <TableCell className="text-xs">{r.error ? <span className="text-fault">{r.error}</span> : r.predicted_asset ? <><span className="font-mono">{r.predicted_asset}</span><br /><span className="text-muted-foreground">{categoryLabel(r.predicted_category)}</span></> : "no fault claimed"}</TableCell>
                    <TableCell><StatusBadge status={r.conclusion} /></TableCell>
                    <TableCell>{r.error ? "—" : r.metrics?.correct ? <Badge variant="outline" className="text-emerald-700 dark:text-emerald-400">yes</Badge> : <Badge variant="outline" className="text-fault">no</Badge>}</TableCell>
                    <TableCell className="text-right text-xs tabular-nums">{Math.round(r.latency_ms)}</TableCell>
                  </TableRow>
                ))}
              </TableBody>
            </Table>
          </CardContent>
        </Card>
      )}
    </div>
  )
}
