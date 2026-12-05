"use client"

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query"
import { MessageCircle, MoreHorizontal, Plus, Search, Upload } from "lucide-react"
import Link from "next/link"
import { useMemo, useState } from "react"
import { toast } from "sonner"

import { CustomerDialog } from "@/components/customer-dialog"
import { FieldFilter, filterable, formatCustom, useCustomFields } from "@/components/custom-fields"
import { type Col, DataTable } from "@/components/data-table"
import { PageHeader } from "@/components/page-header"
import { Badge } from "@/components/ui/badge"
import { Button } from "@/components/ui/button"
import {
  DropdownMenu, DropdownMenuContent, DropdownMenuItem, DropdownMenuTrigger,
} from "@/components/ui/dropdown-menu"
import { Input } from "@/components/ui/input"
import { api, type Schemas, unwrap } from "@/lib/api/client"
import { orgKey } from "@/lib/org-query"
import { useDebounced } from "@/lib/use-debounced"

type Customer = Schemas["CustomerOut"]
const PAGE = 25

export default function CustomersPage() {
  const qc = useQueryClient()
  const [q, setQ] = useState("")
  const query = useDebounced(q, 250)
  const [page, setPage] = useState(0)
  const [editing, setEditing] = useState<Customer | null>(null)
  const [open, setOpen] = useState(false)
  const fields = useCustomFields("customer")
  const [cf, setCf] = useState<Record<string, string>>({})

  const list = useQuery({
    queryKey: orgKey("customers", query, page, cf),
    queryFn: () => unwrap(api.GET("/customers", { params: { query: { q: query || undefined, limit: PAGE, offset: page * PAGE,
      cf: Object.entries(cf).filter(([, v]) => v).map(([k, v]) => `${k}:${v}`) } } })),
    placeholderData: (p) => p,
  })

  const del = useMutation({
    mutationFn: (id: string) => unwrap(api.DELETE("/customers/{customer_id}", { params: { path: { customer_id: id } } })),
    onSuccess: () => { toast.success("Customer deleted"); qc.invalidateQueries({ queryKey: ["org"] }) },
    onError: (e) => toast.error(e.message),
  })

  const columns = useMemo<Col<Customer>[]>(() => [
    { header: "Name", cell: ({ row }) => (
      <div><Link href={`/customers/${row.original.id}`} className="font-medium hover:underline">{row.original.name}</Link>
        {row.original.gstin && <div className="font-mono text-xs text-muted-foreground">{row.original.gstin}</div>}</div>) },
    { header: "Mobile", cell: ({ row }) => row.original.phone_e164
      ? <span className="font-mono text-sm">{row.original.phone_e164}</span>
      : <span className="text-muted-foreground">—</span> },
    { header: "WhatsApp", cell: ({ row }) => row.original.whatsapp_opt_in
      ? <Badge variant="outline" className="border-emerald-200 bg-emerald-50 text-emerald-800"><MessageCircle className="size-3" /> Opted in</Badge>
      : <Badge variant="outline" className="text-muted-foreground">No opt-in</Badge> },
    { header: "Language", cell: ({ row }) => <span className="uppercase text-muted-foreground">{row.original.language}</span> },
    ...(fields.data ?? []).filter((f) => f.show_in_list).map((f): Col<Customer> => ({
      header: f.label, cell: ({ row }) => <span className="text-sm">{formatCustom(f, row.original.custom?.[f.key])}</span> })),
    { header: "Source", cell: ({ row }) => <Badge variant="secondary" className="capitalize">{row.original.source}</Badge> },
    { id: "actions", meta: { className: "w-10" }, cell: ({ row }) => (
      <DropdownMenu>
        <DropdownMenuTrigger asChild><Button variant="ghost" size="icon" aria-label="Actions"><MoreHorizontal /></Button></DropdownMenuTrigger>
        <DropdownMenuContent align="end">
          <DropdownMenuItem asChild><Link href={`/invoices?customer=${row.original.id}`}>View invoices</Link></DropdownMenuItem>
          <DropdownMenuItem onSelect={() => { setEditing(row.original); setOpen(true) }}>Edit</DropdownMenuItem>
          <DropdownMenuItem variant="destructive"
            onSelect={() => confirm(`Delete ${row.original.name}?`) && del.mutate(row.original.id)}>Delete</DropdownMenuItem>
        </DropdownMenuContent>
      </DropdownMenu>) },
  ], [del, fields.data])

  return (
    <>
      <PageHeader title="Customers" description="Parties who owe you money.">
        <div className="flex gap-2">
          <Button variant="outline" asChild><Link href="/imports"><Upload /> Import</Link></Button>
          <Button onClick={() => { setEditing(null); setOpen(true) }}><Plus /> Add customer</Button>
        </div>
      </PageHeader>
      <div className="mb-4 flex flex-wrap items-center gap-2">
        <div className="relative w-full max-w-sm">
          <Search className="absolute left-2.5 top-2.5 size-4 text-muted-foreground" />
          <Input className="pl-8" placeholder="Search name or mobile" value={q} onChange={(e) => { setQ(e.target.value); setPage(0) }} />
        </div>
        {filterable(fields.data).map((f) => (
          <FieldFilter key={f.key} field={f} value={cf[f.key] ?? ""} onChange={(v) => { setCf({ ...cf, [f.key]: v }); setPage(0) }} />
        ))}
      </div>
      <DataTable columns={columns} data={list.data?.items} total={list.data?.total} page={page} pageSize={PAGE}
        onPageChange={setPage} loading={list.isLoading}
        empty={<span>No customers yet. <Link className="underline" href="/imports">Import from Excel or Zoho</Link> or add one.</span>} />
      <CustomerDialog open={open} onOpenChange={setOpen} customer={editing} />
    </>
  )
}
