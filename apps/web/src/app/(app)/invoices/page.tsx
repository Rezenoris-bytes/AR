"use client"

import { useQuery } from "@tanstack/react-query"
import { Plus, Search, Upload, X } from "lucide-react"
import Link from "next/link"
import { useRouter, useSearchParams } from "next/navigation"
import { Suspense, useMemo, useState } from "react"

import { type Col, DataTable } from "@/components/data-table"
import { EditInvoiceDialog, NewInvoiceDialog } from "@/components/invoice-dialog"
import { PageHeader } from "@/components/page-header"
import { StatusBadge } from "@/components/status-badge"
import { Badge } from "@/components/ui/badge"
import { Button } from "@/components/ui/button"
import { Input } from "@/components/ui/input"
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/components/ui/select"
import { api, type Schemas, unwrap } from "@/lib/api/client"
import { daysOverdue, formatDate, formatPaise } from "@/lib/format"
import { orgKey } from "@/lib/org-query"
import { useDebounced } from "@/lib/use-debounced"

type Invoice = Schemas["InvoiceOut"]
const PAGE = 25

function InvoicesInner() {
  const params = useSearchParams()
  const router = useRouter()
  const customer = params.get("customer") ?? undefined
  const [status, setStatus] = useState("open")
  const [q, setQ] = useState("")
  const query = useDebounced(q, 250)
  const [page, setPage] = useState(0)
  const [creating, setCreating] = useState(false)
  const [editing, setEditing] = useState<Invoice | null>(null)

  const list = useQuery({
    queryKey: orgKey("invoices", status, query, customer, page),
    queryFn: () => unwrap(api.GET("/invoices", { params: { query: {
      status: status === "open" || status === "all" ? undefined : status,
      open_only: status === "open", q: query || undefined, customer_id: customer, limit: PAGE, offset: page * PAGE,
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
      const d = daysOverdue(row.original.due_date)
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
    { header: "Source", cell: ({ row }) => <span className="text-xs capitalize text-muted-foreground">{row.original.source}</span> },
  ], [setEditing])

  return (
    <>
      <PageHeader title="Invoices" description="Money owed to you, oldest due first.">
        <div className="flex gap-2">
          <Button variant="outline" asChild><Link href="/imports"><Upload /> Import</Link></Button>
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
      <EditInvoiceDialog invoice={editing} onOpenChange={(o) => !o && setEditing(null)} />
    </>
  )
}

export default function InvoicesPage() {
  return <Suspense><InvoicesInner /></Suspense>
}
