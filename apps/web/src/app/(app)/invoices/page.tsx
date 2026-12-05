"use client"

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query"
import { BookmarkPlus, Plus, Search, Trash2, Upload, X } from "lucide-react"
import Link from "next/link"
import { useRouter, useSearchParams } from "next/navigation"
import { Suspense, useMemo, useState } from "react"

import { FieldFilter, filterable, formatCustom, useCustomFields } from "@/components/custom-fields"
import { type Col, DataTable } from "@/components/data-table"
import { EditInvoiceDialog, NewInvoiceDialog } from "@/components/invoice-dialog"
import { PageHeader } from "@/components/page-header"
import { StatusBadge } from "@/components/status-badge"
import { Badge } from "@/components/ui/badge"
import { Button } from "@/components/ui/button"
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle } from "@/components/ui/dialog"
import { Input } from "@/components/ui/input"
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/components/ui/select"
import { api, type Schemas, unwrap } from "@/lib/api/client"
import { daysOverdue, formatDate, formatPaise } from "@/lib/format"
import { orgKey } from "@/lib/org-query"
import { useDebounced } from "@/lib/use-debounced"
import { toast } from "sonner"

type Invoice = Schemas["InvoiceOut"]
const PAGE = 25

function InvoicesInner() {
  const params = useSearchParams()
  const router = useRouter()
  const customer = params.get("customer") ?? undefined
  const viewId = params.get("view") ?? undefined
  const qc = useQueryClient()
  const fields = useCustomFields("invoice")
  const custFields = useCustomFields("customer")
  const views = useQuery({ queryKey: orgKey("saved-views"), queryFn: () => unwrap(api.GET("/saved-views")) })
  const view = views.data?.find((v) => v.id === viewId)
  // ?cf=key:value / ?ccf=region:South (e.g. from the dashboard breakdown) seed the filters
  const fromUrl = (name: string) => Object.fromEntries(params.getAll(name).map((p) => {
    const i = p.indexOf(":"); return [p.slice(0, i), p.slice(i + 1)] }).filter(([k]) => k))
  const [cf, setCf] = useState<Record<string, string>>(() => fromUrl("cf"))
  const [ccf, setCcf] = useState<Record<string, string>>(() => fromUrl("ccf"))
  const [overdue, setOverdue] = useState(false)
  const [saving, setSaving] = useState(false)
  const [viewName, setViewName] = useState("")
  const [status, setStatus] = useState("open")
  const [q, setQ] = useState("")
  const query = useDebounced(q, 250)
  const [page, setPage] = useState(0)
  const [creating, setCreating] = useState(false)
  const [editing, setEditing] = useState<Invoice | null>(null)

  const list = useQuery({
    queryKey: orgKey("invoices", status, query, customer, page, viewId, cf, ccf, overdue),
    queryFn: () => unwrap(api.GET("/invoices", { params: { query: {
      status: status === "open" || status === "all" ? undefined : status,
      open_only: status === "open", overdue_only: overdue || undefined, q: query || undefined, customer_id: customer,
      view_id: viewId, cf: Object.entries(cf).filter(([, v]) => v).map(([k, v]) => `${k}:${v}`),
      ccf: Object.entries(ccf).filter(([, v]) => v).map(([k, v]) => `${k}:${v}`),
      limit: PAGE, offset: page * PAGE,
    } } })),
    placeholderData: (p) => p,
  })

  const columns = useMemo<Col<Invoice>[]>(() => [
    { header: "Invoice", cell: ({ row }) => (
      <button className="font-medium hover:underline" onClick={() => setEditing(row.original)}>{row.original.number}</button>) },
    { header: "Customer", cell: ({ row }) => (
      <Link className="hover:underline" href={`/invoices?customer=${row.original.customer_id}`}>{row.original.customer_name}</Link>) },
    { header: "Invoice date", cell: ({ row }) => formatDate(row.original.issue_date) },
    { header: "Due", cell: ({ row }) => {
      const d = row.original.days_overdue || daysOverdue(row.original.due_date)
      const open = row.original.outstanding_paise > 0 && row.original.status !== "written_off"
      return <div>{formatDate(row.original.due_date)}
        {open && d > 0 && <div className="text-xs font-medium text-red-600">{d} days overdue</div>}
        {open && d <= 0 && d > -7 && <div className="text-xs text-amber-600">{d === 0 ? "due today" : `in ${-d} days`}</div>}
        {row.original.paused_until && <Badge variant="outline" className="mt-1 text-xs">paused till {formatDate(row.original.paused_until)}</Badge>}
      </div> } },
    { header: "Amount", meta: { className: "text-right" }, cell: ({ row }) => <span className="tabular-nums">{formatPaise(row.original.amount_paise)}</span> },
    { header: "Outstanding", meta: { className: "text-right" }, cell: ({ row }) => (
      <span className="font-medium tabular-nums">{formatPaise(row.original.outstanding_paise)}</span>) },
    { header: "Status", cell: ({ row }) => <StatusBadge status={row.original.status} /> },
    ...(custFields.data ?? []).filter((f) => f.show_in_list).map((f): Col<Invoice> => ({
      header: f.label, cell: ({ row }) => <span className="text-sm">{formatCustom(f, row.original.customer_custom?.[f.key])}</span> })),
    ...(fields.data ?? []).filter((f) => f.show_in_list).map((f): Col<Invoice> => ({
      header: f.label, cell: ({ row }) => <span className="text-sm">{formatCustom(f, row.original.custom?.[f.key])}</span> })),
    { header: "Source", cell: ({ row }) => <span className="text-xs capitalize text-muted-foreground">{row.original.source}</span> },
  ], [setEditing, fields.data, custFields.data])

  const saveView = useMutation({
    mutationFn: () => unwrap(api.POST("/saved-views", { body: { name: viewName.trim(), position: views.data?.length ?? 0, filters: {
      status: status === "open" || status === "all" ? null : status, open_only: status === "open", overdue_only: overdue,
      q: query || null, custom: Object.fromEntries(Object.entries(cf).filter(([, v]) => v)),
      customer_custom: Object.fromEntries(Object.entries(ccf).filter(([, v]) => v)),
    } } })),
    onSuccess: (v) => { toast.success(`View "${v.name}" saved to the sidebar`); setSaving(false); setViewName("")
      qc.invalidateQueries({ queryKey: ["org"] }); router.push(`/invoices?view=${v.id}`) },
    onError: (e) => toast.error(e.message),
  })
  const deleteView = useMutation({
    mutationFn: (id: string) => unwrap(api.DELETE("/saved-views/{view_id}", { params: { path: { view_id: id } } })),
    onSuccess: () => { qc.invalidateQueries({ queryKey: ["org"] }); router.push("/invoices") },
  })

  return (
    <>
      <PageHeader title={view ? view.name : "Invoices"} description={view ? "Saved view. Filters below narrow it further." : "Money owed to you, oldest due first."}>
        <div className="flex gap-2">
          <Button variant="outline" asChild><Link href="/imports"><Upload /> Import</Link></Button>
          {view ? <Button variant="ghost" onClick={() => deleteView.mutate(view.id)}><Trash2 /> Delete view</Button>
            : <Button variant="outline" onClick={() => setSaving(true)}><BookmarkPlus /> Save as view</Button>}
          <Button onClick={() => setCreating(true)}><Plus /> Add invoice</Button>
        </div>
      </PageHeader>
      <div className="mb-4 flex flex-wrap items-center gap-2">
        <div className="relative w-full max-w-xs">
          <Search className="absolute left-2.5 top-2.5 size-4 text-muted-foreground" />
          <Input className="pl-8" placeholder="Invoice no. or customer" value={q} onChange={(e) => { setQ(e.target.value); setPage(0) }} />
        </div>
        <Select value={status} onValueChange={(v) => { setStatus(v); setPage(0) }}>
          <SelectTrigger className="w-44"><SelectValue /></SelectTrigger>
          <SelectContent>
            <SelectItem value="open">Open (unpaid)</SelectItem>
            <SelectItem value="all">All</SelectItem>
            <SelectItem value="pending">Pending</SelectItem>
            <SelectItem value="partially_paid">Partially paid</SelectItem>
            <SelectItem value="paid">Paid</SelectItem>
            <SelectItem value="disputed">Disputed</SelectItem>
            <SelectItem value="written_off">Written off</SelectItem>
          </SelectContent>
        </Select>
        <Button variant={overdue ? "secondary" : "outline"} size="sm" onClick={() => { setOverdue(!overdue); setPage(0) }}>Overdue only</Button>
        {filterable(custFields.data).map((f) => (
          <FieldFilter key={`c-${f.key}`} field={f} value={ccf[f.key] ?? ""}
            onChange={(v) => { setCcf({ ...ccf, [f.key]: v }); setPage(0) }} />
        ))}
        {filterable(fields.data).map((f) => (
          <FieldFilter key={`i-${f.key}`} field={f} value={cf[f.key] ?? ""}
            onChange={(v) => { setCf({ ...cf, [f.key]: v }); setPage(0) }} />
        ))}
        {customer && (
          <Button variant="secondary" size="sm" onClick={() => router.push("/invoices")}>
            {list.data?.items[0]?.customer_name ?? "Customer"} <X />
          </Button>
        )}
      </div>
      <DataTable columns={columns} data={list.data?.items} total={list.data?.total} page={page} pageSize={PAGE}
        onPageChange={setPage} loading={list.isLoading}
        empty={<span>No invoices. <Link className="underline" href="/imports">Import from Excel or Zoho Books</Link>.</span>} />
      <NewInvoiceDialog open={creating} onOpenChange={setCreating} />
      <Dialog open={saving} onOpenChange={setSaving}>
        <DialogContent>
          <DialogHeader><DialogTitle>Save as view</DialogTitle>
            <DialogDescription>Like a tab in your Excel tracker (e.g. CHENNAI, 90+ DAYS). It appears in the sidebar for your whole team.</DialogDescription></DialogHeader>
          <Input autoFocus placeholder="View name" value={viewName} onChange={(e) => setViewName(e.target.value)} />
          <DialogFooter><Button disabled={!viewName.trim() || saveView.isPending} onClick={() => saveView.mutate()}>Save</Button></DialogFooter>
        </DialogContent>
      </Dialog>
      <EditInvoiceDialog invoice={editing} onOpenChange={(o) => !o && setEditing(null)} />
    </>
  )
}

export default function InvoicesPage() {
  return <Suspense><InvoicesInner /></Suspense>
}
