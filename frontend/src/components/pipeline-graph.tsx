"use client"

import { useEffect, useMemo, useRef, useState } from "react"
import {
  Background, Controls, Handle, MarkerType, MiniMap, Position, ReactFlow, useReactFlow, type Edge, type Node, type NodeProps,
} from "@xyflow/react"
import "@xyflow/react/dist/style.css"
import { AlertTriangle, BarChart3, Database, FileCode2, LayoutDashboard, Layers, XCircle } from "lucide-react"
import { useTheme } from "next-themes"
import type { GraphPayload, GraphNode } from "@/lib/types"
import { cn } from "@/lib/utils"

const TYPE_ICON: Record<string, React.ComponentType<{ className?: string }>> = {
  source: Database, staging: Layers, transformation: FileCode2, aggregate: BarChart3, dashboard: LayoutDashboard,
}

type Direction = "LR" | "TB"
type NodeData = GraphNode & { state: "root" | "path" | "selected" | "upstream" | "downstream" | "dim" | "normal"; dir: Direction }

// Layout grid (px, in graph space) for each orientation.
const NODE_W = 200
const NODE_H = 72
const GAP = { LR: { layer: 235, row: 95 }, TB: { layer: 115, row: 225 } }

/** Pick the orientation that fits the container at the larger zoom, so labels stay readable. */
function pickDirection(layers: number, widest: number, w: number, h: number): Direction {
  if (!w || !h) return "LR"
  const zoom = (gw: number, gh: number) => Math.min(w / gw, h / gh)
  const lr = zoom((layers - 1) * GAP.LR.layer + NODE_W, (widest - 1) * GAP.LR.row + NODE_H)
  const tb = zoom((widest - 1) * GAP.TB.row + NODE_W, (layers - 1) * GAP.TB.layer + NODE_H)
  return tb > lr * 1.15 ? "TB" : "LR"
}

function usePrefersReducedMotion() {
  const [reduced, setReduced] = useState(false)
  useEffect(() => {
    const mq = window.matchMedia("(prefers-reduced-motion: reduce)")
    const on = () => setReduced(mq.matches)
    on()
    mq.addEventListener("change", on)
    return () => mq.removeEventListener("change", on)
  }, [])
  return reduced
}

function AssetNode({ data }: NodeProps<Node<NodeData>>) {
  const Icon = TYPE_ICON[data.asset_type] ?? FileCode2
  const failed = data.last_run && data.last_run.state !== "COMPLETE"
  return (
    <div
      className={cn(
        "w-[200px] rounded-lg border bg-card px-3 py-2 text-left shadow-sm transition-all",
        data.state === "root" && "border-red-500 ring-2 ring-red-500/30",
        data.state === "path" && "border-primary ring-2 ring-primary/25",
        data.state === "selected" && "border-primary ring-2 ring-primary/50",
        data.state === "upstream" && "border-sky-500/70 bg-sky-500/5",
        data.state === "downstream" && "border-amber-500/70 bg-amber-500/5",
        data.state === "dim" && "opacity-40",
      )}
    >
      <Handle type="target" position={data.dir === "TB" ? Position.Top : Position.Left} className="!bg-muted-foreground" />
      <div className="flex items-center gap-1.5">
        <Icon className="size-3.5 shrink-0 text-muted-foreground" />
        <span className="truncate text-xs font-semibold">{data.name}</span>
      </div>
      <div className="mt-0.5 truncate font-mono text-[10px] text-muted-foreground">{data.key}</div>
      <div className="mt-1 flex flex-wrap items-center gap-1">
        <span className="rounded bg-muted px-1 text-[10px] capitalize text-muted-foreground">{data.asset_type}</span>
        {data.provenance?.includes("openlineage") && !data.provenance.includes("dbt") && (
          <span className="rounded bg-violet-500/10 px-1 text-[10px] text-violet-700 dark:text-violet-300">runtime only</span>
        )}
        {failed && (
          <span className="flex items-center gap-0.5 rounded bg-red-500/10 px-1 text-[10px] text-red-700 dark:text-red-300">
            <XCircle className="size-2.5" /> run {data.last_run!.state.toLowerCase()}
          </span>
        )}
        {data.failing_tests?.length > 0 && (
          <span className="flex items-center gap-0.5 rounded bg-amber-500/10 px-1 text-[10px] text-amber-700 dark:text-amber-300">
            <AlertTriangle className="size-2.5" /> {data.failing_tests.length} test{data.failing_tests.length > 1 ? "s" : ""}
          </span>
        )}
      </div>
      <Handle type="source" position={data.dir === "TB" ? Position.Bottom : Position.Right} className="!bg-muted-foreground" />
    </div>
  )
}

const nodeTypes = { asset: AssetNode }

function closure(edges: GraphPayload["edges"], start: string, dir: "up" | "down"): Set<string> {
  const out = new Set<string>()
  const stack = [start]
  while (stack.length) {
    const cur = stack.pop()!
    for (const e of edges) {
      const next = dir === "up" ? (e.target === cur ? e.source : null) : (e.source === cur ? e.target : null)
      if (next && !out.has(next)) {
        out.add(next)
        stack.push(next)
      }
    }
  }
  return out
}

/** Re-fit when the container is resized or becomes visible (e.g. inside a tab that was hidden at mount). */
function FitOnResize({ target, depKey }: { target: React.RefObject<HTMLDivElement | null>; depKey: string }) {
  const { fitView } = useReactFlow()
  useEffect(() => {
    const el = target.current
    if (!el) return
    let t: ReturnType<typeof setTimeout> | undefined
    const ro = new ResizeObserver(() => {
      clearTimeout(t)
      t = setTimeout(() => el.clientWidth > 0 && fitView({ padding: 0.12, duration: 0 }), 60)
    })
    ro.observe(el)
    return () => { ro.disconnect(); clearTimeout(t) }
  }, [fitView, target, depKey])
  return null
}

export function PipelineGraph({
  graph, highlightPath = [], rootKey, selected, onSelect, focus = "none", height = 460,
}: {
  graph: GraphPayload
  highlightPath?: string[]
  rootKey?: string | null
  selected?: string | null
  onSelect?: (key: string | null) => void
  focus?: "none" | "upstream" | "downstream" | "both"
  height?: number
}) {
  const { resolvedTheme } = useTheme()
  const box = useRef<HTMLDivElement>(null)
  const reducedMotion = usePrefersReducedMotion()
  const [size, setSize] = useState({ w: 0, h: 0 })
  useEffect(() => {
    const el = box.current
    if (!el) return
    const ro = new ResizeObserver(() => setSize({ w: el.clientWidth, h: el.clientHeight }))
    ro.observe(el)
    return () => ro.disconnect()
  }, [])
  const byLayer = useMemo(() => {
    const out: Record<number, GraphNode[]> = {}
    for (const n of graph.nodes) (out[n.layer] ??= []).push(n)
    for (const ns of Object.values(out)) ns.sort((a, b) => a.key.localeCompare(b.key))
    return out
  }, [graph])
  const dir = pickDirection(Object.keys(byLayer).length, Math.max(1, ...Object.values(byLayer).map((ns) => ns.length)), size.w, size.h)
  const { nodes, edges } = useMemo(() => {
    const pos: Record<string, { x: number; y: number }> = {}
    const g = GAP[dir]
    for (const [layer, ns] of Object.entries(byLayer)) {
      ns.forEach((n, i) => {
        const along = Number(layer) * g.layer
        const across = i * g.row - ((ns.length - 1) * g.row) / 2
        pos[n.key] = dir === "TB" ? { x: across, y: along } : { x: along, y: across }
      })
    }
    const path = new Set(highlightPath)
    const pathEdges = new Set(highlightPath.slice(1).map((k, i) => `${highlightPath[i]}->${k}`))
    const up = selected && (focus === "upstream" || focus === "both") ? closure(graph.edges, selected, "up") : new Set<string>()
    const down = selected && (focus === "downstream" || focus === "both") ? closure(graph.edges, selected, "down") : new Set<string>()
    const focusing = !!selected && focus !== "none"
    const nodes: Node<NodeData>[] = graph.nodes.map((n) => {
      let state: NodeData["state"] = "normal"
      if (n.key === selected) state = "selected"
      else if (focusing) state = up.has(n.key) ? "upstream" : down.has(n.key) ? "downstream" : "dim"
      else if (rootKey && n.key === rootKey) state = "root"
      else if (path.size) state = path.has(n.key) ? "path" : "dim"
      return { id: n.key, type: "asset", position: pos[n.key], data: { ...n, state, dir } }
    })
    const edges: Edge[] = graph.edges.map((e) => {
      const id = `${e.source}->${e.target}`
      const onPath = pathEdges.has(id)
      const inFocus = (up.has(e.source) || e.source === selected) && (up.has(e.target) || e.target === selected) ||
        (down.has(e.target) || e.target === selected) && (down.has(e.source) || e.source === selected)
      const runtimeOnly = e.provenance.includes("openlineage") && !e.provenance.includes("dbt")
      const declaredOnly = e.provenance.includes("dbt") && !e.provenance.includes("openlineage") && graph.edges.some((x) => x.provenance.includes("openlineage"))
      const color = onPath ? "var(--primary)" : inFocus && focusing ? "oklch(0.65 0.13 230)" : "var(--muted-foreground)"
      return {
        id, source: e.source, target: e.target, animated: onPath && !reducedMotion,
        style: { stroke: color, strokeWidth: onPath ? 2.2 : 1.2, strokeDasharray: runtimeOnly ? "6 4" : declaredOnly ? "2 3" : undefined, opacity: (path.size && !onPath && !focusing) || (focusing && !inFocus) ? 0.35 : 1 },
        markerEnd: { type: MarkerType.ArrowClosed, color, width: 16, height: 16 },
        label: undefined,
        data: { provenance: e.provenance },
      }
    })
    return { nodes, edges }
  }, [graph, byLayer, dir, reducedMotion, highlightPath, rootKey, selected, focus])

  return (
    <div ref={box} className="overflow-hidden rounded-lg border bg-muted/20" style={{ height }}>
      <ReactFlow
        key={dir /* remount so the initial fitView uses the new layout */}
        nodes={nodes} edges={edges} nodeTypes={nodeTypes} fitView fitViewOptions={{ padding: 0.15 }}
        minZoom={0.2} maxZoom={2} nodesDraggable nodesConnectable={false} forceColorMode={resolvedTheme === "dark" ? "dark" : "light"}
        onNodeClick={(_, n) => onSelect?.(n.id === selected ? null : n.id)} onPaneClick={() => onSelect?.(null)}
        proOptions={{ hideAttribution: true }}
      >
        <FitOnResize target={box} depKey={dir + graph.nodes.map((n) => n.key).join(",")} />
        <Background gap={18} size={1} />
        <Controls showInteractive={false} />
        <MiniMap pannable zoomable className="!hidden lg:!block" style={{ width: 140, height: 90 }} nodeStrokeWidth={2} />
      </ReactFlow>
    </div>
  )
}

export function GraphLegend({ showPath = false }: { showPath?: boolean }) {
  return (
    <div className="flex flex-wrap items-center gap-x-4 gap-y-1 text-xs text-muted-foreground">
      {showPath && <span className="flex items-center gap-1.5"><span className="h-0.5 w-5 bg-primary" /> investigation path</span>}
      {showPath && <span className="flex items-center gap-1.5"><span className="size-3 rounded border-2 border-red-500" /> root cause</span>}
      <span className="flex items-center gap-1.5"><span className="h-0 w-5 border-t border-dashed border-muted-foreground" /> runtime only (OpenLineage)</span>
      <span className="flex items-center gap-1.5"><span className="h-0 w-5 border-t border-dotted border-muted-foreground" /> declared, not observed</span>
      <span className="flex items-center gap-1.5"><span className="size-3 rounded border border-sky-500 bg-sky-500/10" /> upstream</span>
      <span className="flex items-center gap-1.5"><span className="size-3 rounded border border-amber-500 bg-amber-500/10" /> downstream</span>
    </div>
  )
}
