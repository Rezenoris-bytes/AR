"use client"

import { useQuery } from "@tanstack/react-query"

import { PageHeader } from "@/components/page-header"
import { Card, CardDescription, CardHeader, CardTitle } from "@/components/ui/card"
import { Skeleton } from "@/components/ui/skeleton"
import { api, unwrap } from "@/lib/api/client"
import { getActiveOrg } from "@/lib/auth"
import { formatPaise } from "@/lib/format"

export default function DashboardPage() {
  const org = getActiveOrg()
  // org id in every query key: cache can never show one org's data under another.
  const customers = useQuery({
    queryKey: ["org", org, "customers", "count"],
    queryFn: () => unwrap(api.GET("/customers", { params: { query: { limit: 1 } } })),
  })
  const invoices = useQuery({
    queryKey: ["org", org, "invoices", "all"],
    queryFn: () => unwrap(api.GET("/invoices", { params: { query: { limit: 500 } } })),
  })
  const outstanding = invoices.data?.items.reduce((s, i) => s + i.outstanding_paise, 0) ?? 0

  const cards = [
    { label: "Total outstanding", value: invoices.data ? formatPaise(outstanding) : null },
    { label: "Open invoices", value: invoices.data?.items.filter((i) => i.outstanding_paise > 0).length },
    { label: "Customers", value: customers.data?.total },
    { label: "Promises due this week", value: "—" },
  ]

  return (
    <>
      <PageHeader title="Dashboard" description="Your receivables at a glance. Full dashboard arrives in Phase 7." />
      <div className="grid gap-4 sm:grid-cols-2 xl:grid-cols-4">
        {cards.map((c) => (
          <Card key={c.label}>
            <CardHeader>
              <CardDescription>{c.label}</CardDescription>
              <CardTitle className="text-2xl tabular-nums">
                {c.value === undefined || c.value === null ? <Skeleton className="h-8 w-24" /> : c.value}
              </CardTitle>
            </CardHeader>
          </Card>
        ))}
      </div>
    </>
  )
}
