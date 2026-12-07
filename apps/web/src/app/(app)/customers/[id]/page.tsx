"use client"

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query"
import { AlertTriangle, CalendarCheck, IndianRupee, MessageCircle, MessageSquare, StickyNote } from "lucide-react"
import Link from "next/link"
import { use } from "react"
import { toast } from "sonner"

import { CustomFieldsEditor, useCustomFields } from "@/components/custom-fields"
import { FollowUpsPanel } from "@/components/follow-ups"
import { NotesPanel } from "@/components/notes-panel"
import { PageHeader } from "@/components/page-header"
import { Badge } from "@/components/ui/badge"
import { Button } from "@/components/ui/button"
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card"
import { api, unwrap } from "@/lib/api/client"
import { formatPaise, formatDateTime } from "@/lib/format"
import { orgKey } from "@/lib/org-query"
import { useMyRole } from "@/lib/session"

const ICON = { message_out: MessageCircle, message_in: MessageSquare, note: StickyNote, payment: IndianRupee,
  promise: CalendarCheck, dispute: AlertTriangle } as const

export default function CustomerPage({ params }: { params: Promise<{ id: string }> }) {
  const { id } = use(params)
  const qc = useQueryClient()
  const customer = useQuery({ queryKey: orgKey("customer", id), queryFn: () => unwrap(api.GET("/customers/{customer_id}", { params: { path: { customer_id: id } } })) })
  const tl = useQuery({ queryKey: orgKey("timeline", id), queryFn: () => unwrap(api.GET("/customers/{customer_id}/timeline", { params: { path: { customer_id: id } } })) })
  const fields = useCustomFields("customer")
  const { canEdit } = useMyRole()
  const saveCustom = useMutation({
    mutationFn: (custom: Record<string, string | null>) => unwrap(api.PATCH("/customers/{customer_id}", { params: { path: { customer_id: id } }, body: { custom } })),
    onSuccess: () => { toast.success("Saved"); qc.invalidateQueries({ queryKey: ["org"] }) },
    onError: (e) => toast.error(e.message),
  })
  const c = customer.data
  const s = tl.data

  return (
    <>
      <PageHeader title={c?.name ?? "Customer"} description={c ? [c.phone_e164, c.email, c.gstin].filter(Boolean).join(" · ") : ""}>
        <Button variant="outline" asChild><Link href={`/invoices?customer=${id}`}>View invoices</Link></Button>
      </PageHeader>
      {c && (
        <div className="mb-4 flex flex-wrap gap-2">
          <Badge variant={c.whatsapp_opt_in ? "default" : "outline"}>{c.whatsapp_opt_in ? "WhatsApp opted in" : "No WhatsApp consent"}</Badge>
          <Badge variant="outline">Language: {c.language}</Badge>
          {c.opt_in_source && <Badge variant="outline">Consent source: {c.opt_in_source}</Badge>}
        </div>
      )}
      <div className="grid gap-4 sm:grid-cols-2 xl:grid-cols-4">
        {[["Outstanding", s && formatPaise(s.outstanding_paise)], ["Overdue", s && formatPaise(s.overdue_paise)],
          ["Open invoices", s?.open_invoices], ["Paid (last 90 days)", s && formatPaise(s.paid_paise_90d)]].map(([l, v]) => (
          <Card key={l as string}><CardHeader><CardDescription>{l}</CardDescription><CardTitle className="text-xl tabular-nums">{v ?? "…"}</CardTitle></CardHeader></Card>
        ))}
      </div>
      <div className="mt-6 grid gap-6 xl:grid-cols-5">
        <Card className="xl:col-span-3">
          <CardHeader><CardTitle>Timeline</CardTitle><CardDescription>Reminders, replies, promises, payments and remarks.</CardDescription></CardHeader>
          <CardContent>
            <ol className="relative space-y-4 border-l pl-6">
              {s?.timeline.length === 0 && <li className="text-sm text-muted-foreground">Nothing yet.</li>}
              {s?.timeline.map((e, i) => {
                const Icon = ICON[e.kind as keyof typeof ICON] ?? MessageCircle
                return (
                  <li key={i} className="relative">
                    <span className="absolute -left-[35px] flex size-6 items-center justify-center rounded-full border bg-background"><Icon className="size-3.5" /></span>
                    <div className="flex flex-wrap items-center gap-2 text-sm">
                      <span className="font-medium">{e.title}</span>
                      {e.invoice_number && <Badge variant="outline" className="text-xs">{e.invoice_number}</Badge>}
                      {e.status && <Badge variant="secondary" className="text-xs">{e.status.replace("_", " ")}</Badge>}
                      {e.amount_paise != null && <span className="tabular-nums">{formatPaise(e.amount_paise)}</span>}
                      <span className="ml-auto text-xs text-muted-foreground">{formatDateTime(e.at)}</span>
                    </div>
                    {e.body && <p className="mt-1 whitespace-pre-wrap rounded-md bg-muted px-3 py-2 text-sm">{e.body}</p>}
                    {typeof e.meta?.reason === "string" && <p className="mt-1 text-xs text-muted-foreground">{e.meta.reason}</p>}
                    {typeof e.meta?.error === "string" && <p className="mt-1 text-xs text-red-600">{e.meta.error}</p>}
                  </li>
                )
              })}
            </ol>
          </CardContent>
        </Card>
        <div className="space-y-6 xl:col-span-2">
          <Card><CardHeader><CardTitle>Follow-ups</CardTitle></CardHeader>
            <CardContent><FollowUpsPanel customerId={id} customerName={c?.name} canEdit={canEdit} /></CardContent></Card>
          <Card><CardHeader><CardTitle>Remarks</CardTitle></CardHeader><CardContent><NotesPanel customerId={id} /></CardContent></Card>
          <Card><CardHeader><CardTitle>Custom fields</CardTitle></CardHeader><CardContent>
            {c && fields.data && <CustomFieldsEditor key={c.id + JSON.stringify(c.custom)} fields={fields.data} values={c.custom ?? {}}
              onSave={(ch) => saveCustom.mutate(ch)} saving={saveCustom.isPending} />}
          </CardContent></Card>
        </div>
      </div>
    </>
  )
}
