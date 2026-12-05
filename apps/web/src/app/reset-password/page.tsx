"use client"

import { useQueryClient } from "@tanstack/react-query"
import { KeyRound } from "lucide-react"
import { useRouter, useSearchParams } from "next/navigation"
import { Suspense, useState } from "react"
import { toast } from "sonner"

import { Button } from "@/components/ui/button"
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card"
import { Input } from "@/components/ui/input"
import { Label } from "@/components/ui/label"
import { resetPassword } from "@/lib/auth"

export default function ResetPasswordPage() {
  return <Suspense><ResetInner /></Suspense>
}

function ResetInner() {
  const token = useSearchParams().get("token") ?? ""
  const router = useRouter()
  const qc = useQueryClient()
  const [pw, setPw] = useState("")
  const [pw2, setPw2] = useState("")
  const [busy, setBusy] = useState(false)

  async function submit(e: React.FormEvent) {
    e.preventDefault()
    if (pw.length < 8) return toast.error("At least 8 characters")
    if (pw !== pw2) return toast.error("The two passwords don't match")
    setBusy(true)
    try {
      await resetPassword(token, pw)
      qc.clear()
      toast.success("Password changed. You're signed in.")
      router.replace("/dashboard")
    } catch (err) {
      toast.error((err as Error).message)
    } finally {
      setBusy(false)
    }
  }

  return (
    <main className="flex min-h-svh items-center justify-center bg-muted/40 p-6">
      <Card className="w-full max-w-sm">
        <CardHeader className="text-center">
          <div className="mx-auto mb-2 flex size-10 items-center justify-center rounded-lg bg-primary text-primary-foreground">
            <KeyRound className="size-5" />
          </div>
          <CardTitle>Set a new password</CardTitle>
          <CardDescription>This link works once.</CardDescription>
        </CardHeader>
        <CardContent>
          {!token ? (
            <p className="text-sm text-muted-foreground">This link is incomplete. Ask your owner or admin for a new one.</p>
          ) : (
            <form onSubmit={submit} className="space-y-4">
              <div className="grid gap-1">
                <Label htmlFor="pw">New password</Label>
                <Input id="pw" type="password" autoComplete="new-password" value={pw} onChange={(e) => setPw(e.target.value)} />
              </div>
              <div className="grid gap-1">
                <Label htmlFor="pw2">Repeat it</Label>
                <Input id="pw2" type="password" autoComplete="new-password" value={pw2} onChange={(e) => setPw2(e.target.value)} />
              </div>
              <Button type="submit" className="w-full" disabled={busy}>Save and sign in</Button>
            </form>
          )}
        </CardContent>
      </Card>
    </main>
  )
}
