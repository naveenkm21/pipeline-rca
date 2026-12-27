"use client"

import Link from "next/link"
import { ArrowRight } from "lucide-react"
import { Button } from "@/components/ui/button"
import { Brand, ThemeToggle } from "@/components/app-shell"
import { LineMap } from "@/components/line-map"
import { useAuth } from "@/lib/auth"
import { EXAMPLE } from "@/lib/example"

const AGENTS = [
  ["Metric Interpreter", "Turns the incident description into a structured problem and checks the reported change against the warehouse."],
  ["Dependency Discovery", "Builds the lineage graph from dbt, OpenLineage and manual edges and finds every upstream asset of the metric."],
  ["Change Investigation", "Collects code diffs, schema changes, failed tests, logs, run states and data profiles along the dependency path."],
  ["Hypothesis Testing", "Forms candidate causes, correlates evidence for and against each one and validates them with read-only SQL."],
  ["Explanation", "Writes a traceable report: root cause, propagation path, evidence, uncertainty and recommended actions."],
]

const PRINCIPLES = [
  ["Read-only diagnostics", "Agents never modify data or pipelines. Every query is validated (single SELECT, table allow-list, LIMIT) and runs on a read-only connection."],
  ["Evidence before conclusions", "Correlation is not treated as proof. Hypotheses are confirmed only by counterfactual or direct validation."],
  ["Runs locally", "Works without paid APIs. Rule-based agents by default; an optional local LLM (Ollama) or OpenAI-compatible endpoint can enrich the interpretation and narrative."],
  ["Honest uncertainty", "If the evidence is insufficient, the report says the root cause could not be conclusively identified."],
]

export default function Landing() {
  const { user } = useAuth()
  const start = user ? "/investigations/new" : "/register"
  return (
    <div className="min-h-dvh">
      <div className="bg-bar text-bar-foreground">
        <header className="mx-auto flex max-w-6xl items-center justify-between gap-2 px-4 py-4 sm:px-6">
          <Brand href="/" />
          <div className="flex items-center gap-1 sm:gap-2">
            <ThemeToggle className="hover:bg-white/10 hover:text-bar-foreground dark:hover:bg-white/10" />
            <Button variant="ghost" asChild className="hover:bg-white/10 hover:text-bar-foreground dark:hover:bg-white/10"><Link href={user ? "/dashboard" : "/login"}>{user ? "Open overview" : "Sign in"}</Link></Button>
          </div>
        </header>
        <section className="mx-auto max-w-6xl px-4 pt-12 pb-32 sm:px-6 lg:pt-16">
          <h1 className="max-w-[19ch] text-[40px] leading-[1.05] font-semibold text-balance sm:text-6xl">Find out why a business metric changed, not just that it changed.</h1>
          <p className="mt-6 max-w-[62ch] text-lg text-bar-foreground/85 text-pretty">
            PipelineRCA follows the metric upstream through your pipeline, collects evidence from code, schemas, logs and data, and tests each possible cause with read-only queries before drawing a conclusion.
          </p>
          <div className="mt-8 flex flex-wrap gap-3">
            <Button size="lg" asChild className="bg-bar-foreground text-[#0b3b36] hover:bg-white"><Link href={start}>{user ? "Start an investigation" : "Try the demo pipeline"} <ArrowRight /></Link></Button>
          </div>
        </section>
      </div>

      <main>
        <section className="mx-auto -mt-20 max-w-6xl px-4 sm:px-6">
          <div className="rounded-lg border bg-card px-4 pt-6 pb-5 shadow-[0_12px_32px_-16px_rgb(0_0_0/0.25)] md:px-8 md:pt-8">
            <p className="text-[15px] text-muted-foreground">Example result, from the synthetic smart meters dataset</p>
            <h2 className="mt-1 max-w-[34ch] text-2xl font-semibold text-balance md:text-[28px]">A schema or type change in raw_readings caused the rise in Energy Consumption</h2>
            <LineMap className="mt-6" path={EXAMPLE.path} graph={EXAMPLE.graph} rootKey="raw_readings" tone="fault" notes={EXAMPLE.notes} />
            <p className="mt-3 max-w-[80ch] text-[15px]">The type of energy_used went from double to bigint and its average jumped 978 times on 8 December. Every table after it passed the wrong number on.</p>
          </div>
        </section>

        <section className="mx-auto max-w-6xl px-4 py-20 sm:px-6">
          <h2 className="text-3xl font-semibold">Five agents, one after the other</h2>
          <p className="mt-2 max-w-[65ch] text-base text-muted-foreground">Each agent has one job, writes its findings to the investigation record, and passes them to the next.</p>
          <ol className="mt-8 divide-y border-y">
            {AGENTS.map(([name, text], i) => (
              <li key={name} className="grid gap-x-8 gap-y-1 py-5 md:grid-cols-[280px_minmax(0,1fr)]">
                <h3 className="text-lg font-semibold">{i + 1}. {name}</h3>
                <p className="max-w-[70ch] text-base text-muted-foreground">{text}</p>
              </li>
            ))}
          </ol>
        </section>

        <section className="bg-secondary/70">
          <div className="mx-auto grid max-w-6xl gap-10 px-4 py-16 sm:px-6 lg:grid-cols-[minmax(0,1fr)_minmax(0,1.6fr)]">
            <h2 className="max-w-[16ch] text-3xl font-semibold text-balance">What it will and won’t do</h2>
            <dl className="space-y-6">
              {PRINCIPLES.map(([t, d]) => <div key={t}><dt className="text-lg font-semibold">{t}</dt><dd className="mt-1 max-w-[65ch] text-base text-muted-foreground">{d}</dd></div>)}
            </dl>
          </div>
        </section>

        <section className="mx-auto flex max-w-6xl flex-col items-start justify-between gap-5 px-4 py-14 sm:flex-row sm:items-center sm:px-6">
          <div>
            <h2 className="text-2xl font-semibold">A demo is ready in every new account</h2>
            <p className="mt-1 max-w-[65ch] text-base text-muted-foreground">A synthetic revenue pipeline with a controlled fault. Or register your own: dbt manifest, SQL, Git history, logs, test results and OpenLineage events.</p>
          </div>
          <Button size="lg" asChild><Link href={start}>{user ? "Start an investigation" : "Create account"} <ArrowRight /></Link></Button>
        </section>
      </main>

      <footer className="border-t"><p className="mx-auto max-w-6xl px-4 py-6 text-[13px] text-muted-foreground sm:px-6">
        AI-Based Multi-Agent Framework for Dependency-Aware Root Cause Analysis in Data Engineering Pipelines · academic research prototype
      </p></footer>
    </div>
  )
}
