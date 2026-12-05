"use client"

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query"
import { CalendarCheck, CheckCircle2, IndianRupee, MessageSquareReply, ShieldAlert, X } from "lucide-react"
import Link from "next/link"
import { useRouter, useSearchParams } from "next/navigation"
import { Suspense, useState } from "react"
import { toast } from "sonner"

import { PageHeader } from "@/components/page-header"
import { Badge } from "@/components/ui/badge"
import { Button } from "@/components/ui/button"
import { Card, CardContent } from "@/components/ui/card"
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle } from "@/components/ui/dialog"
import { Input } from "@/components/ui/input"
import { Label } from "@/components/ui/label"
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui/table"
import { Tabs, TabsContent, TabsList, TabsTrigger } from "@/components/ui/tabs"
import { Textarea } from "@/components/ui/textarea"
import { api, type Schemas, unwrap } from "@/lib/api/client"
import { formatDate, formatPaise, rupeesToPaise } from "@/lib/format"
import { orgKey } from "@/lib/org-query"

type Item = Schemas["InboxItem"]
type Action = "promise" | "dispute" | "paid" | "reply" | "dismiss"
const INTENT_LABEL: Record<string, string> = {
  promise: "Promise", dispute: "Dispute", paid_claim: "Says paid", question: "Question", other: "Other",
}

function ResolveDialog({ item, action, onClose }: { item: Item | null; action: Action | null; onClose: () => void }) {
  const qc = useQueryClient()
  const [date, setDate] = useState("")
  const [amount, setAmount] = useState("")
  const [text, setText] = useState("")
  const [ref, setRef] = useState("")
  const close = () => { setDate(""); setAmount(""); setText(""); setRef(""); onClose() }
  const m = useMutation({
    mutationFn: () => unwrap(api.POST("/inbox/{interaction_id}/resolve", {
      params: { path: { interaction_id: item!.id } },
      body: {
        action: action!, promised_date: date || null, reason: action === "dispute" ? text : null,
        reply_text: action === "reply" ? text : null, reference: ref || null,
        amount_paise: amount ? rupeesToPaise(amount) : null,
      },
    })),
    onSuccess: () => { toast.success("Done"); qc.invalidateQueries({ queryKey: ["org"] }); close() },
    onError: (e) => toast.error(e.message),
  })
  const titles: Record<Action, string> = {
    promise: "Record promise to pay", dispute: "Open a dispute", paid: "Record payment", reply: "Reply on WhatsApp", dismiss: "",
  }
  return (
    <Dialog open={!!item && !!action && action !== "dismiss"} onOpenChange={(o) => !o && close()}>
      <DialogContent>
        <DialogHeader>
          <DialogTitle>{action ? titles[action] : ""}</DialogTitle>
          <DialogDescription>{item?.customer_name}{item?.invoice_number && ` · invoice ${item.invoice_number}`}</DialogDescription>
        </DialogHeader>
        <div className="grid gap-3">
          {action === "promise" && <>
            <div className="grid gap-1"><Label>Promised date</Label><Input type="date" value={date} onChange={(e) => setDate(e.target.value)} /></div>
            <div className="grid gap-1"><Label>Amount (₹, optional)</Label><Input inputMode="decimal" value={amount} onChange={(e) => setAmount(e.target.value)} /></div>
            <p className="text-xs text-muted-foreground">Reminders pause until this date; if it passes unpaid they resume automatically.</p>
          </>}
          {action === "paid" && <>
            <div className="grid gap-1"><Label>Amount received (₹)</Label><Input inputMode="decimal" value={amount} onChange={(e) => setAmount(e.target.value)} placeholder="25,000.00" /></div>
            <div className="grid gap-1"><Label>UTR / cheque no.</Label><Input value={ref} onChange={(e) => setRef(e.target.value)} /></div>
          </>}
          {(action === "dispute" || action === "reply") && (
            <div className="grid gap-1"><Label>{action === "dispute" ? "Reason" : "Message"}</Label>
              <Textarea rows={4} value={text} onChange={(e) => setText(e.target.value)} /></div>)}
          {action === "reply" && <p className="text-xs text-muted-foreground">Free-form replies are allowed only within 24 hours of the customer&apos;s last message.</p>}
        </div>
        <DialogFooter>
          <Button variant="outline" onClick={close}>Cancel</Button>
          <Button disabled={m.isPending || (action === "promise" && !date) || (action === "paid" && !rupeesToPaise(amount)) || (action === "reply" && !text.trim())}
            onClick={() => m.mutate()}>Save</Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  )
}

function InboxInner() {
  const qc = useQueryClient()
  const params = useSearchParams()
  const router = useRouter()
  const tab = params.get("tab") ?? "inbox"
  const [sel, setSel] = useState<{ item: Item; action: Action } | null>(null)
  const inbox = useQuery({ queryKey: orgKey("inbox"), queryFn: () => unwrap(api.GET("/inbox", { params: { query: { limit: 100 } } })) })
  const promises = useQuery({ queryKey: orgKey("promises"), queryFn: () => unwrap(api.GET("/promises", { params: { query: { status: "open" } } })) })
  const missed = useQuery({ queryKey: orgKey("promises", "missed"), queryFn: () => unwrap(api.GET("/promises", { params: { query: { status: "missed" } } })) })
  const disputes = useQuery({ queryKey: orgKey("disputes"), queryFn: () => unwrap(api.GET("/disputes")) })
  const dismiss = useMutation({
    mutationFn: (id: string) => unwrap(api.POST("/inbox/{interaction_id}/resolve", { params: { path: { interaction_id: id } }, body: { action: "dismiss" } })),
    onSuccess: () => qc.invalidateQueries({ queryKey: ["org"] }),
  })
  const resolveDispute = useMutation({
    mutationFn: ({ id, writeOff }: { id: string; writeOff: boolean }) => unwrap(api.POST("/disputes/{dispute_id}/resolve", {
      params: { path: { dispute_id: id } },
      body: { resolution: writeOff ? "Written off" : "Resolved, invoice reopened", invoice_status: writeOff ? "written_off" : "pending" } })),
    onSuccess: () => { toast.success("Dispute resolved"); qc.invalidateQueries({ queryKey: ["org"] }) },
    onError: (e) => toast.error(e.message),
  })

  return (
    <>
      <PageHeader title="Human inbox" description="Customer replies the AI was unsure about, plus promises and disputes to follow up." />
      <Tabs value={tab} onValueChange={(v) => router.replace(`/inbox?tab=${v}`)}>
        <TabsList>
          <TabsTrigger value="inbox">Needs you {inbox.data ? `(${inbox.data.total})` : ""}</TabsTrigger>
          <TabsTrigger value="promises">Promises {promises.data ? `(${promises.data.length})` : ""}</TabsTrigger>
          <TabsTrigger value="disputes">Disputes {disputes.data ? `(${disputes.data.length})` : ""}</TabsTrigger>
        </TabsList>

        <TabsContent value="inbox" className="space-y-3">
          {inbox.data?.items.length === 0 && <Card><CardContent className="py-10 text-center text-muted-foreground">All caught up.</CardContent></Card>}
          {inbox.data?.items.map((it) => (
            <Card key={it.id}>
              <CardContent className="space-y-3">
                <div className="flex flex-wrap items-center gap-2 text-sm">
                  <Link href={`/customers/${it.customer_id}`} className="font-semibold hover:underline">{it.customer_name}</Link>
                  <span className="text-muted-foreground">{it.customer_phone}</span>
                  {it.invoice_number && <Badge variant="outline">{it.invoice_number}</Badge>}
                  {it.intent && <Badge variant="secondary">{INTENT_LABEL[it.intent] ?? it.intent}
                    {it.intent_confidence != null && ` · ${Math.round(it.intent_confidence * 100)}%`}</Badge>}
                  {it.actions.map((a) => <Badge key={a} variant="outline" className="text-xs">{a.replaceAll("_", " ")}</Badge>)}
                  <span className="ml-auto text-xs text-muted-foreground">{new Date(it.created_at).toLocaleString("en-IN")}</span>
                </div>
                <p className="whitespace-pre-wrap rounded-lg bg-muted px-3 py-2 text-sm">{it.content}</p>
                {it.ai_reason && <p className="text-xs text-muted-foreground">AI: {it.ai_reason}</p>}
                <div className="flex flex-wrap gap-2">
                  <Button size="sm" variant="outline" onClick={() => setSel({ item: it, action: "promise" })} disabled={!it.invoice_id}><CalendarCheck /> Promise</Button>
                  <Button size="sm" variant="outline" onClick={() => setSel({ item: it, action: "paid" })} disabled={!it.invoice_id}><IndianRupee /> Paid</Button>
                  <Button size="sm" variant="outline" onClick={() => setSel({ item: it, action: "dispute" })} disabled={!it.invoice_id}><ShieldAlert /> Dispute</Button>
                  <Button size="sm" variant="outline" onClick={() => setSel({ item: it, action: "reply" })} disabled={!it.can_reply_free_form}><MessageSquareReply /> Reply</Button>
                  <Button size="sm" variant="ghost" onClick={() => dismiss.mutate(it.id)}><X /> Dismiss</Button>
                </div>
              </CardContent>
            </Card>
          ))}
        </TabsContent>

        <TabsContent value="promises" className="space-y-6">
          {[["Open promises", promises.data], ["Missed (reminders resumed)", missed.data]].map(([title, rows]) => (
            <div key={title as string}>
              <div className="mb-2 text-sm font-medium">{title as string}</div>
              <div className="rounded-xl border">
                <Table>
                  <TableHeader><TableRow><TableHead>Customer</TableHead><TableHead>Invoice</TableHead><TableHead>Promised</TableHead>
                    <TableHead className="text-right">Amount</TableHead><TableHead className="text-right">Outstanding</TableHead></TableRow></TableHeader>
                  <TableBody>
                    {(rows as Schemas["PromiseOut"][] | undefined)?.map((p) => (
                      <TableRow key={p.id}><TableCell>{p.customer_name}</TableCell><TableCell>{p.invoice_number}</TableCell>
                        <TableCell>{formatDate(p.promised_date)}</TableCell>
                        <TableCell className="text-right tabular-nums">{p.amount_paise ? formatPaise(p.amount_paise) : "—"}</TableCell>
                        <TableCell className="text-right tabular-nums">{formatPaise(p.outstanding_paise)}</TableCell></TableRow>))}
                    {(rows as unknown[] | undefined)?.length === 0 && <TableRow><TableCell colSpan={5} className="h-16 text-center text-muted-foreground">None</TableCell></TableRow>}
                  </TableBody>
                </Table>
              </div>
            </div>
          ))}
        </TabsContent>

        <TabsContent value="disputes">
          <div className="rounded-xl border">
            <Table>
              <TableHeader><TableRow><TableHead>Customer</TableHead><TableHead>Invoice</TableHead><TableHead>Reason</TableHead>
                <TableHead className="text-right">Outstanding</TableHead><TableHead /></TableRow></TableHeader>
              <TableBody>
                {disputes.data?.length === 0 && <TableRow><TableCell colSpan={5} className="h-16 text-center text-muted-foreground">No open disputes</TableCell></TableRow>}
                {disputes.data?.map((d) => (
                  <TableRow key={d.id}><TableCell>{d.customer_name}</TableCell><TableCell>{d.invoice_number}</TableCell>
                    <TableCell className="max-w-sm whitespace-normal">{d.reason}</TableCell>
                    <TableCell className="text-right tabular-nums">{formatPaise(d.outstanding_paise)}</TableCell>
                    <TableCell className="space-x-2 text-right">
                      <Button size="sm" variant="outline" onClick={() => resolveDispute.mutate({ id: d.id, writeOff: false })}><CheckCircle2 /> Resolve</Button>
                      <Button size="sm" variant="ghost" onClick={() => resolveDispute.mutate({ id: d.id, writeOff: true })}>Write off</Button>
                    </TableCell></TableRow>))}
              </TableBody>
            </Table>
          </div>
        </TabsContent>
      </Tabs>
      <ResolveDialog item={sel?.item ?? null} action={sel?.action ?? null} onClose={() => setSel(null)} />
    </>
  )
}

export default function InboxPage() {
  return <Suspense><InboxInner /></Suspense>
}
