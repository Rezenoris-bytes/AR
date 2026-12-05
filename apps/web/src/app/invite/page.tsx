"use client"

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query"
import { Users } from "lucide-react"
import Link from "next/link"
import { useRouter, useSearchParams } from "next/navigation"
import { Suspense, useEffect, useState } from "react"

import { Button } from "@/components/ui/button"
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card"
import { api, unwrap } from "@/lib/api/client"
import { getAccessToken, setActiveOrg, signOut } from "@/lib/auth"

export default function InvitePage() {
  return <Suspense><InviteInner /></Suspense>
}

function InviteInner() {
  const token = useSearchParams().get("token") ?? ""
  const router = useRouter()
  const qc = useQueryClient()
  const [loggedIn, setLoggedIn] = useState<boolean | null>(null)
  useEffect(() => { getAccessToken().then((t) => setLoggedIn(!!t)) }, [])

  const preview = useQuery({
    queryKey: ["invite", token], enabled: token.length > 0, retry: false,
    queryFn: () => unwrap(api.GET("/invites/preview", { params: { query: { token } } })),
  })
  const me = useQuery({ queryKey: ["me"], enabled: !!loggedIn, retry: false, queryFn: () => unwrap(api.GET("/me")) })
  const accept = useMutation({
    mutationFn: () => unwrap(api.POST("/invites/accept", { body: { token } })),
    onSuccess: (org) => { setActiveOrg(org.id); qc.clear(); router.replace("/dashboard") },
  })

  const here = `/invite?token=${encodeURIComponent(token)}`
  const p = preview.data
  const wrongUser = !!(p && me.data && me.data.email.toLowerCase() !== p.email.toLowerCase())

  let body: React.ReactNode
  if (!token || preview.isError) {
    body = <p className="text-sm text-muted-foreground">This invite link isn&apos;t valid. Ask the person who invited you for a new one.</p>
  } else if (!p || loggedIn === null) {
    body = <p className="text-sm text-muted-foreground">Checking the invite…</p>
  } else if (p.status !== "valid") {
    body = <p className="text-sm text-muted-foreground">
      {p.status === "used" ? "This invite has already been used." : p.status === "expired"
        ? "This invite has expired." : "This invite was cancelled."} Ask for a new link, or <Link className="underline" href="/login">sign in</Link>.
    </p>
  } else if (!loggedIn) {
    const q = `next=${encodeURIComponent(here)}&email=${encodeURIComponent(p.email)}`
    body = (
      <div className="grid gap-2">
        <Button asChild><Link href={`/login?mode=signup&${q}`}>Create an account to join</Link></Button>
        <Button asChild variant="outline"><Link href={`/login?${q}`}>I already have an account</Link></Button>
        <p className="text-xs text-muted-foreground">Use the email <b>{p.email}</b>.</p>
      </div>
    )
  } else if (wrongUser) {
    body = (
      <div className="grid gap-2 text-sm">
        <p>You&apos;re signed in as <b>{me.data?.email}</b>, but this invite is for <b>{p.email}</b>.</p>
        <Button variant="outline" onClick={async () => { await signOut(); qc.clear(); setLoggedIn(false) }}>
          Sign out and use {p.email}
        </Button>
      </div>
    )
  } else {
    body = (
      <div className="grid gap-2">
        <Button onClick={() => accept.mutate()} disabled={accept.isPending || !me.data}>Join {p.org_name}</Button>
        {accept.error && <p className="text-sm text-destructive">{accept.error.message}</p>}
      </div>
    )
  }

  return (
    <main className="flex min-h-svh items-center justify-center bg-muted/40 p-6">
      <Card className="w-full max-w-sm">
        <CardHeader className="text-center">
          <div className="mx-auto mb-2 flex size-10 items-center justify-center rounded-lg bg-primary text-primary-foreground">
            <Users className="size-5" />
          </div>
          <CardTitle>{p ? `Join ${p.org_name}` : "Team invite"}</CardTitle>
          {p && <CardDescription>You&apos;ve been invited as <span className="capitalize">{p.role}</span>.</CardDescription>}
        </CardHeader>
        <CardContent>{body}</CardContent>
      </Card>
    </main>
  )
}
