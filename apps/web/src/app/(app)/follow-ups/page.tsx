"use client"

import { useQuery } from "@tanstack/react-query"
import { useRouter, useSearchParams } from "next/navigation"
import { Suspense } from "react"

import { AddFollowUpButton, type FollowUp, FollowUpRow, useMembers } from "@/components/follow-ups"
import { PageHeader } from "@/components/page-header"
import { Badge } from "@/components/ui/badge"
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card"
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/components/ui/select"
import { Skeleton } from "@/components/ui/skeleton"
import { Tabs, TabsList, TabsTrigger } from "@/components/ui/tabs"
import { api, unwrap } from "@/lib/api/client"
import { orgKey } from "@/lib/org-query"
import { useMe, useMyRole } from "@/lib/session"

const SECTIONS = [
  { key: "overdue", title: "Overdue", tone: "destructive" as const },
  { key: "today", title: "Today", tone: "default" as const },
  { key: "upcoming", title: "Upcoming", tone: "secondary" as const },
]

function Inner() {
  const params = useSearchParams()
  const router = useRouter()
  const who = params.get("who") ?? "mine"          // mine | all | <user id>
  const status = params.get("status") === "done" ? "done" : "open"
  const { canEdit } = useMyRole()
  const me = useMe()
  const members = useMembers()
  const set = (k: string, v: string) => {
    const p = new URLSearchParams(params.toString())
    p.set(k, v)
    router.replace(`/follow-ups?${p}`)
  }
  const query = who === "mine" || who === "all" ? { scope: who, status } : { scope: "all", status, assigned_to: who }
  const list = useQuery({
    queryKey: orgKey("follow-ups", "list", who, status),
    queryFn: () => unwrap(api.GET("/follow-ups", { params: { query } })),
  })
  const by = (b: string) => (list.data ?? []).filter((f: FollowUp) => f.bucket === b)

  return (
    <>
      <PageHeader title="Follow-ups" description="Calls, visits and cheques to collect, with a date and a person.">
        {canEdit && <AddFollowUpButton />}
      </PageHeader>
      <div className="mb-4 flex flex-wrap items-center gap-3">
        <Tabs value={status} onValueChange={(v) => set("status", v)}>
          <TabsList><TabsTrigger value="open">To do</TabsTrigger><TabsTrigger value="done">Done</TabsTrigger></TabsList>
        </Tabs>
        <Select value={who} onValueChange={(v) => set("who", v)}>
          <SelectTrigger className="w-56" aria-label="Whose follow-ups"><SelectValue /></SelectTrigger>
          <SelectContent>
            <SelectItem value="mine">Mine</SelectItem>
            <SelectItem value="all">Everyone</SelectItem>
            {members.data?.filter((m) => m.user_id !== me.data?.id).map((m) => (
              <SelectItem key={m.user_id} value={m.user_id}>{m.email}</SelectItem>
            ))}
          </SelectContent>
        </Select>
      </div>

      {list.isLoading && <Skeleton className="h-40 w-full" />}
      {list.data?.length === 0 && (
        <Card><CardContent className="py-10 text-center text-sm text-muted-foreground">
          {status === "done" ? "Nothing completed yet." : "Nothing to follow up. Add one from here or from a customer's page."}
        </CardContent></Card>
      )}

      {status === "done" ? (
        (list.data?.length ?? 0) > 0 && (
          <Card><CardContent><ul className="divide-y">
            {list.data?.map((f) => <FollowUpRow key={f.id} f={f} canEdit={canEdit} />)}
          </ul></CardContent></Card>
        )
      ) : (
        <div className="grid gap-4">
          {SECTIONS.map((s) => by(s.key).length > 0 && (
            <Card key={s.key}>
              <CardHeader className="pb-0">
                <CardTitle className="flex items-center gap-2 text-base">
                  {s.title} <Badge variant={s.tone}>{by(s.key).length}</Badge>
                </CardTitle>
              </CardHeader>
              <CardContent><ul className="divide-y">
                {by(s.key).map((f) => <FollowUpRow key={f.id} f={f} canEdit={canEdit} />)}
              </ul></CardContent>
            </Card>
          ))}
        </div>
      )}
    </>
  )
}

export default function FollowUpsPage() {
  return <Suspense><Inner /></Suspense>
}
