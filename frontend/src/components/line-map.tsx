"use client"

import { useEffect, useMemo, useRef, useState } from "react"
import { cn } from "@/lib/utils"

export type MapGraph = { nodes: { key: string; name: string }[]; edges: { source: string; target: string }[] }

const MAIN_Y = 92
const ROW = 60
const MIN_COL = 124
const STEP = 62

type Side = { key: string; col: number; row: number }

/** Upstream assets that are not on the path, placed one column before whatever they feed. */
function sideStops(path: string[], edges: MapGraph["edges"]): Side[] {
  const placed = new Map<string, Side>()
  const taken = new Set<string>()
  const colOf = (k: string) => (path.includes(k) ? path.indexOf(k) : placed.get(k)?.col)
  let frontier = [...path].reverse()
  while (frontier.length) {
    const next: string[] = []
    for (const child of frontier) {
      const col = Math.max(0, (colOf(child) ?? 1) - 1)
      for (const e of edges) {
        if (e.target !== child || path.includes(e.source) || placed.has(e.source)) continue
        let row = placed.get(child)?.row ?? 1
        while (taken.has(`${col}:${row}`)) row++
        taken.add(`${col}:${row}`)
        placed.set(e.source, { key: e.source, col, row })
        next.push(e.source)
      }
    }
    frontier = next
  }
  return [...placed.values()]
}

/** The investigated path drawn as a transit line. Everything the fault reaches is drawn in the fault colour. */
export function LineMap({ path, graph, rootKey, tone = "plain", notes = {}, selected, onSelect, className }: {
  path: string[]
  graph?: MapGraph | null
  rootKey?: string | null
  tone?: "fault" | "open" | "plain"
  notes?: Record<string, string>
  selected?: string | null
  onSelect?: (key: string | null) => void
  className?: string
}) {
  const box = useRef<HTMLDivElement>(null)
  const [w, setW] = useState(0)
  useEffect(() => {
    const el = box.current
    if (!el) return
    const ro = new ResizeObserver(() => setW(el.clientWidth))
    ro.observe(el)
    return () => ro.disconnect()
  }, [])

  const edges = useMemo(() => {
    const own = path.slice(1).map((k, i) => ({ source: path[i], target: k }))
    const extra = (graph?.edges ?? []).filter((e) => !own.some((o) => o.source === e.source && o.target === e.target))
    return { own, all: [...own, ...extra] }
  }, [path, graph])
  const sides = useMemo(() => sideStops(path, edges.all), [path, edges])
  const names = useMemo(() => new Map((graph?.nodes ?? []).map((n) => [n.key, n.name])), [graph])
  const affected = useMemo(() => {
    const hit = new Set<string>()
    if (tone === "open") return new Set(path)
    if (tone === "plain" || !rootKey) return hit
    const stack = [rootKey]
    while (stack.length) {
      const k = stack.pop()!
      if (hit.has(k)) continue
      hit.add(k)
      for (const e of edges.all) if (e.source === k) stack.push(e.target)
    }
    return hit
  }, [tone, rootKey, path, edges])

  if (!path.length) return null
  const hot = tone === "open" ? "var(--chart-4)" : "var(--fault)"
  const vertical = w > 0 && w / path.length < MIN_COL
  const col = w / path.length
  const x = (i: number) => (i + 0.5) * col
  const rows = sides.length ? Math.max(...sides.map((s) => s.row)) : 0
  const height = vertical ? path.length * STEP : MAIN_Y + 20 + rows * ROW + (rows ? 8 : 0)
  const at = (k: string) => {
    const i = path.indexOf(k)
    if (i >= 0) return vertical ? { x: 14, y: i * STEP + 16 } : { x: x(i), y: MAIN_Y }
    const s = sides.find((n) => n.key === k)
    return s && !vertical ? { x: x(s.col), y: MAIN_Y + s.row * ROW } : null
  }
  const shown = new Set([...path, ...sides.map((s) => s.key)])
  const lines = edges.all
    .filter((e) => shown.has(e.source) && shown.has(e.target))
    .filter((e) => edges.own.includes(e) || !(path.includes(e.source) && path.includes(e.target)))
    .map((e) => ({ ...e, main: edges.own.includes(e), hot: affected.has(e.source) && affected.has(e.target) }))
    .sort((a, b) => Number(a.main) - Number(b.main))

  function stop(k: string, main: boolean) {
    const isRoot = tone === "fault" && k === rootKey
    const isHot = affected.has(k)
    const p = at(k)
    if (!p) return null
    const note = [isRoot ? "starts here" : "", notes[k] ?? ""].filter(Boolean).join(", ")
    const label = (
      <>
        <span className={cn("line-clamp-2 text-[13px] leading-tight text-balance", main ? "font-semibold" : "text-muted-foreground", isRoot && "text-fault")}>{names.get(k) ?? k}</span>
        {main && names.has(k) && <span className="block max-w-full truncate font-mono text-[11px] text-muted-foreground">{k}</span>}
        {main && note && <span className={cn("block text-[13px] leading-tight tabular-nums", isHot && tone === "fault" ? "text-fault" : "text-muted-foreground")}>{note}</span>}
      </>
    )
    const cls = cn("absolute flex flex-col rounded-md px-1.5",
      vertical ? "items-start justify-center pl-9 text-left" : main ? "items-center justify-end pb-[26px] text-center" : "items-center justify-end text-center",
      onSelect && "cursor-pointer transition-colors hover:bg-foreground/5 focus-visible:outline-2 focus-visible:outline-ring",
      selected === k && "bg-foreground/[0.07]")
    const style = vertical ? { left: 0, right: 0, top: p.y - 24, height: STEP - 8 }
      : main ? { left: p.x - col / 2 + 2, width: col - 4, top: 0, height: MAIN_Y + 14 }
      : { left: p.x - col / 2 + 2, width: col - 4, top: p.y - 12, height: 40 }
    return onSelect
      ? <button key={k} type="button" title={k} aria-pressed={selected === k} onClick={() => onSelect(selected === k ? null : k)} className={cls} style={style}>{label}</button>
      : <div key={k} title={k} className={cls} style={style}>{label}</div>
  }

  return (
    <div className={className}>
      <div ref={box} className="relative" style={{ height: w ? height : 130 }} role="group"
        aria-label={`Pipeline path: ${path.join(", then ")}${tone === "fault" && rootKey ? `. The fault starts at ${rootKey}` : ""}`}>
        {w > 0 && (
          <>
            <svg width={w} height={height} className="absolute inset-0" aria-hidden="true">
              {lines.map((l) => {
                const a = at(l.source), b = at(l.target)
                if (!a || !b) return null
                const bend = Math.max(a.x, b.x - Math.abs(a.y - b.y))
                return <path key={`${l.source}>${l.target}`} d={a.y === b.y || vertical ? `M${a.x} ${a.y}L${b.x} ${b.y}` : `M${a.x} ${a.y}H${bend}L${b.x} ${b.y}`}
                  fill="none" strokeLinecap="round" strokeLinejoin="round" strokeWidth={l.main ? 8 : 4}
                  stroke={l.hot ? hot : l.main ? "var(--primary)" : "var(--input)"} />
              })}
              {[...sides.map((s) => s.key), ...path].map((k) => {
                const p = at(k)
                if (!p) return null
                const isRoot = tone === "fault" && k === rootKey
                const main = path.includes(k)
                return <circle key={k} cx={p.x} cy={p.y} r={isRoot ? 12 : main ? 8 : 5} strokeWidth={main ? 3 : 2.5}
                  fill={isRoot ? hot : "var(--card)"} stroke={isRoot ? "var(--card)" : main ? "var(--foreground)" : "var(--muted-foreground)"} />
              })}
            </svg>
            {path.map((k) => stop(k, true))}
            {!vertical && sides.map((s) => stop(s.key, false))}
          </>
        )}
      </div>
      {vertical && sides.length > 0 && <p className="mt-1 text-[13px] text-muted-foreground">Also feeding this line: {sides.map((s) => names.get(s.key) ?? s.key).join(", ")}</p>}
    </div>
  )
}
