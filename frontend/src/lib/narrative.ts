import type { Finding, Hypothesis, MetricObservation, Report, StructuredIncident } from "@/lib/types"

const CAUSE: Record<string, string> = {
  filter_change: "A filter change",
  join_change: "A join change",
  aggregation_change: "An aggregation change",
  transformation_logic: "A logic change",
  duplicate_records: "Duplicate records",
  missing_data: "Missing records",
  schema_change: "A schema or type change",
  pipeline_failure: "A failed or stale run",
  data_quality: "A data quality problem",
}

export type Verdict = {
  conclusion: Report["conclusion"] | null
  root: Hypothesis | null
  incident: StructuredIncident | null
  observation: MetricObservation | null
}

/** One plain sentence for the result. "Caused" is used only when validation confirmed the cause. */
export function plainHeadline({ conclusion, root, incident, observation }: Verdict): string {
  const change = observation?.measured_change_pct ?? incident?.reported_change_pct ?? 0
  const word = change < 0 ? "drop" : change > 0 ? "rise" : "change"
  const metric = (incident?.metric ?? "").replace(/_/g, " ").trim()
  const what = metric ? `the ${word} in ${metric}` : `the ${word}`
  if (!root || !conclusion || conclusion === "inconclusive") return `No confirmed cause for ${what}`
  if (root.category === "business_change") return `${what[0].toUpperCase()}${what.slice(1)} looks genuine, not a pipeline fault`
  const cause = `${CAUSE[root.category] ?? "A fault"}${root.asset_key ? ` in ${root.asset_key}` : ""}`
  if (conclusion !== "confirmed") return `${cause} most likely explains ${what}`
  const f = root.explained_fraction
  return `${cause} caused ${f == null || f >= 0.9 ? "" : f >= 0.5 ? "most of " : "part of "}${what}`
}

/** How far a stop moved from its usual level: "×1,002" for huge jumps, otherwise a signed percentage. */
function shift(ratio: unknown): string | undefined {
  if (typeof ratio !== "number" || !Number.isFinite(ratio)) return undefined
  if (ratio >= 10) return `×${Math.round(ratio).toLocaleString()}`
  const p = (ratio - 1) * 100
  return Math.abs(p) < 0.05 ? "no change" : `${p > 0 ? "+" : "−"}${Math.abs(p).toFixed(1)}%`
}

/** Measured movement per asset, from the propagation analysis. Assets that were not measured are left out. */
export function stopNotes(findings: Finding[]): Record<string, string> {
  const out: Record<string, string> = {}
  for (const f of findings) {
    if (!Array.isArray(f.data?.states)) continue
    for (const s of f.data.states as { asset: string; measure_ratio?: number | null; rows_ratio?: number | null }[]) {
      const n = shift(s.measure_ratio ?? s.rows_ratio)
      if (n) out[s.asset] = n
    }
  }
  return out
}

export function reportNotes(r: Report): Record<string, string> {
  const out: Record<string, string> = {}
  for (const p of r.propagation) {
    const n = shift(p.profile?.measure_ratio ?? p.profile?.rows_ratio)
    if (n) out[p.asset] = n
  }
  return out
}

/** Red marks a fault. A genuine business change or an open question is drawn in amber instead. */
export function lineTone(conclusion: string | null | undefined, root: Hypothesis | null | undefined): "fault" | "open" | "plain" {
  if (!conclusion) return "plain"
  return conclusion === "inconclusive" || !root || root.category === "business_change" ? "open" : "fault"
}
