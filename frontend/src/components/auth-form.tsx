"use client"

import Link from "next/link"
import { useRouter, useSearchParams } from "next/navigation"
import { useEffect, useState } from "react"
import { Eye, EyeOff, Loader2 } from "lucide-react"
import { Button } from "@/components/ui/button"
import { Brand } from "@/components/app-shell"
import { LineMap } from "@/components/line-map"
import { EXAMPLE } from "@/lib/example"
import { Input } from "@/components/ui/input"
import { Label } from "@/components/ui/label"
import { Alert, AlertDescription } from "@/components/ui/alert"
import { useAuth } from "@/lib/auth"
import { ApiError } from "@/lib/api"

export function AuthForm({ mode }: { mode: "login" | "register" }) {
  const { user, loading, login, register } = useAuth()
  const router = useRouter()
  const params = useSearchParams()
  const next = params.get("next")
  const dest = next && next.startsWith("/") && !next.startsWith("//") ? next : "/dashboard"
  const [name, setName] = useState("")
  const [email, setEmail] = useState("")
  const [password, setPassword] = useState("")
  const [show, setShow] = useState(false)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const [fieldErrors, setFieldErrors] = useState<Record<string, string>>({})

  useEffect(() => {
    if (!loading && user) router.replace(dest)
  }, [loading, user, router, dest])

  function validate() {
    const e: Record<string, string> = {}
    if (mode === "register" && name.trim().length < 2) e.name = "Enter your name (at least 2 characters)."
    if (!/^[^\s@]+@[^\s@]+\.[^\s@]+$/.test(email)) e.email = "Enter a valid email address."
    if (mode === "register") {
      if (password.length < 8) e.password = "Use at least 8 characters."
      else if (!/[A-Za-z]/.test(password) || !/\d/.test(password)) e.password = "Use both letters and digits."
      else if (new TextEncoder().encode(password).length > 72) e.password = "Password is too long."
    } else if (!password) e.password = "Enter your password."
    setFieldErrors(e)
    return !Object.keys(e).length
  }

  async function submit(ev: React.FormEvent) {
    ev.preventDefault()
    setError(null)
    if (!validate()) return
    setBusy(true)
    try {
      if (mode === "login") await login(email.trim(), password)
      else await register(name.trim(), email.trim(), password)
      router.replace(dest)
    } catch (e) {
      setError(e instanceof ApiError ? e.full : String(e))
    } finally {
      setBusy(false)
    }
  }

  return (
    <div className="grid min-h-dvh lg:grid-cols-[minmax(0,1fr)_minmax(0,1.1fr)]">
      <div className="flex flex-col px-5 py-6 sm:px-10">
        <Brand href="/" />
        <div className="m-auto w-full max-w-sm py-10">
          <h1 className="text-3xl font-semibold">{mode === "login" ? "Sign in" : "Create your account"}</h1>
          <p className="mt-2 mb-7 text-[15px] text-muted-foreground">
            {mode === "login" ? "Pick up your investigations where you left them." : "A demo revenue pipeline with an injected fault is added to your workspace."}
          </p>
        <form onSubmit={submit} noValidate>
          <div className="space-y-4">
            {error && <Alert variant="destructive"><AlertDescription className="whitespace-pre-line">{error}</AlertDescription></Alert>}
            {mode === "register" && (
              <div className="space-y-1.5">
                <Label htmlFor="name">Full name</Label>
                <Input id="name" autoComplete="name" value={name} onChange={(e) => setName(e.target.value)} aria-invalid={!!fieldErrors.name} />
                {fieldErrors.name && <p className="text-xs text-destructive">{fieldErrors.name}</p>}
              </div>
            )}
            <div className="space-y-1.5">
              <Label htmlFor="email">Email</Label>
              <Input id="email" type="email" autoComplete="email" value={email} onChange={(e) => setEmail(e.target.value)} aria-invalid={!!fieldErrors.email} />
              {fieldErrors.email && <p className="text-xs text-destructive">{fieldErrors.email}</p>}
            </div>
            <div className="space-y-1.5">
              <Label htmlFor="password">Password</Label>
              <div className="relative">
                <Input id="password" type={show ? "text" : "password"} autoComplete={mode === "login" ? "current-password" : "new-password"}
                  value={password} onChange={(e) => setPassword(e.target.value)} aria-invalid={!!fieldErrors.password} className="pr-10" />
                <Button type="button" variant="ghost" size="icon" className="absolute top-0 right-0 h-full" onClick={() => setShow(!show)}
                  aria-label={show ? "Hide password" : "Show password"}>
                  {show ? <EyeOff /> : <Eye />}
                </Button>
              </div>
              {fieldErrors.password ? <p className="text-xs text-destructive">{fieldErrors.password}</p>
                : mode === "register" && <p className="text-xs text-muted-foreground">At least 8 characters, with letters and digits.</p>}
            </div>
          </div>
          <div className="mt-6 space-y-4">
            <Button type="submit" size="lg" className="w-full" disabled={busy}>
              {busy && <Loader2 className="animate-spin" />}
              {mode === "login" ? "Sign in" : "Create account"}
            </Button>
            <p className="text-sm text-muted-foreground">
              {mode === "login" ? <>No account yet? <Link className="text-primary underline-offset-4 hover:underline" href="/register">Create one</Link></>
                : <>Already registered? <Link className="text-primary underline-offset-4 hover:underline" href="/login">Sign in</Link></>}
            </p>
          </div>
        </form>
        </div>
      </div>
      <aside className="hidden items-center bg-secondary/70 p-12 lg:flex">
        <div className="mx-auto w-full max-w-md">
          <p className="text-2xl font-semibold text-balance">See where the wrong number got in, and every table it passed through.</p>
          <LineMap className="mt-8" path={EXAMPLE.path} graph={EXAMPLE.graph} rootKey="raw_readings" tone="fault" notes={EXAMPLE.notes} />
          <p className="mt-4 text-sm text-muted-foreground">Example from the synthetic smart meters dataset.</p>
        </div>
      </aside>
    </div>
  )
}
