"use client"

import { useEffect, useMemo, useRef, useState } from "react"
import {
  Controls, Handle, MiniMap, Position, ReactFlow, useReactFlow, type Edge, type Node, type NodeProps,
} from "@xyflow/react"
import "@xyflow/react/dist/style.css"
import { useTheme } from "next-themes"
import type { GraphPayload, GraphNode } from "@/lib/types"
import { cn } from "@/lib/utils"

type Direction = "LR" | "TB"
type NodeData = GraphNode & { state: "root" | "path" | "selected" | "upstream" | "downstream" | "dim" | "normal"; dir: Direction }

// Layout grid (px, in graph space) for each orientation.
const NODE = { LR: { w: 170, h: 84 }, TB: { w: 200, h: 56 } }
const GAP = { LR: { layer: 190, row: 104 }, TB: { layer: 92, row: 225 } }

/** Pick the orientation that fits the container at the larger zoom, so labels stay readable. */
function pickDirection(layers: number, widest: number, w: number, h: number): Direction {
  if (!w || !h) return "LR"
  const zoom = (gw: number, gh: number) => Math.min(w / gw, h / gh)
  const lr = zoom((layers - 1) * GAP.LR.layer + NODE.LR.w, (widest - 1) * GAP.LR.row + NODE.LR.h)
  const tb = zoom((widest - 1) * GAP.TB.row + NODE.TB.w, (layers - 1) * GAP.TB.layer + NODE.TB.h)
  return tb > lr * 1.15 ? "TB" : "LR"
}

/** A stop: the dot sits on the line, the label beside it (top to bottom) or under it (left to right). */
function AssetNode({ data }: NodeProps<Node<NodeData>>) {
  const failed = data.last_run && data.last_run.state !== "COMPLETE"
  const tb = data.dir === "TB"
  const tests = data.failing_tests?.length ?? 0
  const handle = { opacity: 0, left: tb ? 16 : "50%", top: tb ? "50%" : 16, right: "auto", bottom: "auto", transform: "translate(-50%, -50%)", pointerEvents: "none" as const }
  return (
    <div style={{ width: NODE[data.dir].w, height: NODE[data.dir].h }}
      className={cn("relative flex cursor-pointer rounded-md transition-opacity", tb ? "items-center pl-9 text-left" : "flex-col items-center pt-8 text-center", data.state === "dim" && "opacity-45")}>
      <Handle type="target" position={tb ? Position.Top : Position.Left} style={handle} />
      <Handle type="source" position={tb ? Position.Bottom : Position.Right} style={handle} />
      <span className={cn("absolute size-5 -translate-x-1/2 -translate-y-1/2 rounded-full border-[3px] border-foreground bg-card", tb ? "top-1/2 left-4" : "top-4 left-1/2",
        data.state === "root" && "size-7 border-card bg-fault outline-2 outline-fault",
        data.state === "path" && "border-primary",
        data.state === "selected" && "size-6 border-primary bg-primary outline-3 outline-primary/30",
        data.state === "upstream" && "border-(--chart-2)",
        data.state === "downstream" && "border-(--chart-4)")} />
      <span className={cn("relative min-w-0 max-w-full rounded-sm bg-card px-1", data.state === "selected" && "bg-accent")}>
        <span className={cn("block truncate text-[13px] leading-tight font-semibold", data.state === "root" && "text-fault")}>{data.name}</span>
        <span className="block truncate font-mono text-[11px] text-muted-foreground">{data.key}</span>
        {failed ? <span className="block truncate text-xs text-fault">run {data.last_run!.state.toLowerCase()}</span>
          : tests > 0 ? <span className="block truncate text-xs text-warn">{tests} test{tests > 1 ? "s" : ""} failing</span>
          : data.provenance?.includes("openlineage") && !data.provenance.includes("dbt") && <span className="block truncate text-xs text-muted-foreground">runtime only</span>}
      </span>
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
      const fromRoot = onPath && !!rootKey && highlightPath.includes(rootKey) && highlightPath.indexOf(e.source) >= highlightPath.indexOf(rootKey)
      const downhill = focusing && (down.has(e.target) && (down.has(e.source) || e.source === selected))
      const color = fromRoot ? "var(--fault)" : onPath ? "var(--primary)" : focusing && inFocus ? (downhill ? "var(--chart-4)" : "var(--chart-2)") : "var(--input)"
      return {
        id, source: e.source, target: e.target, type: "smoothstep", animated: false,
        style: { stroke: color, strokeWidth: onPath || (focusing && inFocus) ? 6 : 4, strokeDasharray: runtimeOnly ? "10 6" : declaredOnly ? "4 4" : undefined, opacity: (path.size && !onPath && !focusing) || (focusing && !inFocus) ? 0.35 : 1 },
        label: undefined,
        data: { provenance: e.provenance },
      }
    })
    return { nodes, edges }
  }, [graph, byLayer, dir, highlightPath, rootKey, selected, focus])

  return (
    <div ref={box} className="overflow-hidden rounded-lg border bg-card" style={{ height }}>
      <ReactFlow
        key={dir /* remount so the initial fitView uses the new layout */}
        nodes={nodes} edges={edges} nodeTypes={nodeTypes} fitView fitViewOptions={{ padding: 0.15 }}
        minZoom={0.2} maxZoom={2} nodesDraggable nodesConnectable={false} forceColorMode={resolvedTheme === "dark" ? "dark" : "light"}
        onNodeClick={(_, n) => onSelect?.(n.id === selected ? null : n.id)} onPaneClick={() => onSelect?.(null)}
        proOptions={{ hideAttribution: true }} style={{ backgroundColor: "transparent" }}
      >
        <FitOnResize target={box} depKey={dir + graph.nodes.map((n) => n.key).join(",")} />
        <Controls showInteractive={false} />
        <MiniMap pannable zoomable className="!hidden lg:!block" style={{ width: 140, height: 90 }} nodeStrokeWidth={2} />
      </ReactFlow>
    </div>
  )
}

export function GraphLegend({ showPath = false }: { showPath?: boolean }) {
  return (
    <div className="flex flex-wrap items-center gap-x-4 gap-y-1 text-[13px] text-muted-foreground">
      {showPath && <span className="flex items-center gap-1.5"><span className="h-1.5 w-5 rounded-full bg-primary" /> investigated path</span>}
      {showPath && <span className="flex items-center gap-1.5"><span className="size-3 rounded-full bg-fault" /> root cause</span>}
      <span className="flex items-center gap-1.5"><span className="h-0 w-5 border-t border-dashed border-muted-foreground" /> runtime only (OpenLineage)</span>
      <span className="flex items-center gap-1.5"><span className="h-0 w-5 border-t border-dotted border-muted-foreground" /> declared, not observed</span>
      <span className="flex items-center gap-1.5"><span className="size-3 rounded-full border-[3px] border-(--chart-2)" /> upstream of selection</span>
      <span className="flex items-center gap-1.5"><span className="size-3 rounded-full border-[3px] border-(--chart-4)" /> downstream of selection</span>
    </div>
  )
}
