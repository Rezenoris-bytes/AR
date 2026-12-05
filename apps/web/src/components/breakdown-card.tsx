"use client"

import { useQuery } from "@tanstack/react-query"
import Link from "next/link"
import { useState } from "react"

import { useCustomFields } from "@/components/custom-fields"
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card"
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/components/ui/select"
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui/table"
import { api, unwrap } from "@/lib/api/client"
import { formatPaise } from "@/lib/format"
import { orgKey } from "@/lib/org-query"

/** Outstanding grouped by any dropdown / tags / text field the org defined (Region, Salesperson…). */
export function BreakdownCard() {
  const cust = useCustomFields("customer")
  const inv = useCustomFields("invoice")
  const rank = { select: 0, tags: 1, text: 2 } as Record<string, number>
  const usable = (fs: typeof cust.data) => (fs ?? []).filter((f) => f.type in rank)
    .sort((a, b) => rank[a.type] - rank[b.type])  // dropdowns (Region) first, free text last
  const options = [
    ...usable(cust.data).map((f) => ({ id: `customer:${f.key}`, label: f.label, r: rank[f.type] })),
    ...usable(inv.data).map((f) => ({ id: `invoice:${f.key}`, label: `${f.label} (invoice)`, r: rank[f.type] + 0.5 })),
  ].sort((a, b) => a.r - b.r)
  const [picked, setPicked] = useState<string | null>(null)
  const current = picked ?? options[0]?.id ?? null
  const [entity, field] = current ? current.split(":") : [null, null]
  const q = useQuery({
    queryKey: orgKey("breakdown", current),
    enabled: !!field,
    queryFn: () => unwrap(api.GET("/dashboard/breakdown", { params: { query: { field: field!, entity: entity! } } })),
  })
  const b = q.data
  const max = Math.max(1, ...(b?.rows.map((r) => r.outstanding_paise) ?? [1]))
  const param = entity === "customer" ? "ccf" : "cf"

  return (
    <Card className="mt-6">
      <CardHeader className="flex flex-row items-start justify-between gap-4">
        <div className="grid gap-1.5">
          <CardTitle>Outstanding by {b?.label ?? "field"}</CardTitle>
          <CardDescription>
            {options.length === 0 ? "Add a field like Region in Settings → Custom fields to see this."
              : b?.multi_valued ? "Tags: an invoice with several tags counts in each, so rows can add up to more than the total."
                : "Open invoices grouped by the field you pick."}
          </CardDescription>
        </div>
        {options.length > 0 && (
          <Select value={current ?? undefined} onValueChange={setPicked}>
            <SelectTrigger className="w-52"><SelectValue /></SelectTrigger>
            <SelectContent>{options.map((o) => <SelectItem key={o.id} value={o.id}>{o.label}</SelectItem>)}</SelectContent>
          </Select>
        )}
      </CardHeader>
      {b && (
        <CardContent>
          <Table>
            <TableHeader><TableRow>
              <TableHead>{b.label}</TableHead><TableHead className="w-1/3" /><TableHead className="text-right">Outstanding</TableHead>
              <TableHead className="text-right">Overdue</TableHead><TableHead className="text-right">Invoices</TableHead>
              <TableHead className="text-right">Customers</TableHead>
            </TableRow></TableHeader>
            <TableBody>
              {b.rows.length === 0 && <TableRow><TableCell colSpan={6} className="h-16 text-center text-muted-foreground">Nothing outstanding</TableCell></TableRow>}
              {b.rows.map((r) => (
                <TableRow key={r.value ?? "__none__"}>
                  <TableCell>
                    {r.value === null ? <span className="text-muted-foreground">Not set</span> : (
                      <Link className="font-medium hover:underline" href={`/invoices?${param}=${encodeURIComponent(`${b.field}:${r.value}`)}`}>
                        {r.value}
                      </Link>)}
                  </TableCell>
                  <TableCell>
                    <div className="h-2 rounded-full bg-muted">
                      <div className="h-2 rounded-full bg-[var(--chart-1)]" style={{ width: `${(r.outstanding_paise / max) * 100}%` }} />
                    </div>
                  </TableCell>
                  <TableCell className="text-right tabular-nums">{formatPaise(r.outstanding_paise)}</TableCell>
                  <TableCell className="text-right tabular-nums text-red-600">{r.overdue_paise ? formatPaise(r.overdue_paise) : "—"}</TableCell>
                  <TableCell className="text-right tabular-nums">{r.invoices}</TableCell>
                  <TableCell className="text-right tabular-nums">{r.customers}</TableCell>
                </TableRow>
              ))}
            </TableBody>
          </Table>
        </CardContent>
      )}
    </Card>
  )
}
