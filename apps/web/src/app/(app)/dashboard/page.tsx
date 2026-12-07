"use client"

import { useQuery } from "@tanstack/react-query"
import { AlertTriangle, ArrowRight, CalendarClock, Inbox } from "lucide-react"
import Link from "next/link"
import { Bar, BarChart, CartesianGrid, XAxis, YAxis } from "recharts"

import { BreakdownCard } from "@/components/breakdown-card"
import { PageHeader } from "@/components/page-header"
import { StatusBadge } from "@/components/status-badge"
import { Button } from "@/components/ui/button"
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card"
import { type ChartConfig, ChartContainer, ChartTooltip, ChartTooltipContent } from "@/components/ui/chart"
import { Skeleton } from "@/components/ui/skeleton"
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui/table"
import { api, unwrap } from "@/lib/api/client"
import { formatDate, formatPaise } from "@/lib/format"
import { orgKey } from "@/lib/org-query"

const chartConfig = { rupees: { label: "Outstanding", color: "var(--chart-1)" } } satisfies ChartConfig
const compact = new Intl.NumberFormat("en-IN", { notation: "compact", maximumFractionDigits: 1 })

export default function DashboardPage() {
  const q = useQuery({ queryKey: orgKey("dashboard"), queryFn: () => unwrap(api.GET("/dashboard")) })
  const d = q.data
  const fu = useQuery({ queryKey: orgKey("follow-ups", "summary"), queryFn: () => unwrap(api.GET("/follow-ups/summary")) })
  const fuDue = (fu.data?.overdue ?? 0) + (fu.data?.due_today ?? 0)
  const cards = d ? [
    { label: "Total outstanding", value: formatPaise(d.cards.outstanding_paise), sub: `${d.cards.open_invoices} open invoices` },
    { label: "Overdue", value: formatPaise(d.cards.overdue_paise), sub: `${d.cards.overdue_invoices} invoices past due` },
    { label: "Collected this month", value: formatPaise(d.cards.collected_this_month_paise), sub: "payments recorded" },
    { label: "Promised this week", value: formatPaise(d.cards.promises_due_this_week_paise), sub: `${d.cards.promises_due_this_week} promises due` },
  ] : null
  const chartData = d?.aging.map((b) => ({ bucket: b.label, rupees: b.amount_paise / 100, paise: b.amount_paise, invoices: b.invoices }))

  return (
    <>
      <PageHeader title="Dashboard" description={d ? `Receivables as of ${formatDate(d.today)}` : "Your receivables at a glance."} />
      {d && (d.cards.inbox > 0 || d.cards.open_disputes > 0 || fuDue > 0) && (
        <div className="mb-4 flex flex-wrap gap-2">
          {fuDue > 0 && (
            <Button asChild variant={fu.data?.overdue ? "destructive" : "secondary"}>
              <Link href="/follow-ups?who=all">
                <CalendarClock /> {fu.data?.overdue ? `${fu.data.overdue} follow-ups overdue` : ""}
                {fu.data?.overdue && fu.data?.due_today ? " · " : ""}
                {fu.data?.due_today ? `${fu.data.due_today} due today` : ""} <ArrowRight />
              </Link>
            </Button>
          )}
          {d.cards.inbox > 0 && <Button asChild variant="secondary"><Link href="/inbox"><Inbox /> {d.cards.inbox} replies need you <ArrowRight /></Link></Button>}
          {d.cards.open_disputes > 0 && <Button asChild variant="outline"><Link href="/inbox?tab=disputes"><AlertTriangle /> {d.cards.open_disputes} open {d.cards.open_disputes === 1 ? "dispute" : "disputes"}</Link></Button>}
        </div>
      )}
      <div className="grid gap-4 sm:grid-cols-2 xl:grid-cols-4">
        {(cards ?? Array.from({ length: 4 }, () => null)).map((c, i) => (
          <Card key={c?.label ?? i}>
            <CardHeader>
              <CardDescription>{c?.label ?? <Skeleton className="h-4 w-24" />}</CardDescription>
              <CardTitle className="text-2xl tabular-nums">{c?.value ?? <Skeleton className="h-8 w-28" />}</CardTitle>
              <div className="text-xs text-muted-foreground">{c?.sub}</div>
            </CardHeader>
          </Card>
        ))}
      </div>

      <div className="mt-6 grid gap-6 xl:grid-cols-5">
        <Card className="xl:col-span-2">
          <CardHeader>
            <CardTitle>Ageing</CardTitle>
            <CardDescription>Outstanding by days past due. Buckets are set in Settings.</CardDescription>
          </CardHeader>
          <CardContent>
            {chartData ? (
              <ChartContainer config={chartConfig} className="h-64 w-full">
                <BarChart data={chartData} margin={{ left: 4, right: 4 }}>
                  <CartesianGrid vertical={false} strokeOpacity={0.4} />
                  <XAxis dataKey="bucket" tickLine={false} axisLine={false} fontSize={11} interval={0} />
                  <YAxis tickLine={false} axisLine={false} width={48} fontSize={12} tickFormatter={(v) => `₹${compact.format(v)}`} />
                  <ChartTooltip cursor={{ fillOpacity: 0.15 }} content={<ChartTooltipContent hideIndicator
                    formatter={(_, __, item) => (
                      <div className="grid gap-0.5">
                        <span className="font-medium tabular-nums">{formatPaise(item.payload.paise)}</span>
                        <span className="text-muted-foreground">{item.payload.invoices} invoices</span>
                      </div>)} />} />
                  <Bar dataKey="rupees" fill="var(--color-rupees)" radius={[4, 4, 0, 0]} maxBarSize={48} />
                </BarChart>
              </ChartContainer>
            ) : <Skeleton className="h-64 w-full" />}
            {d && (
              <Table className="mt-2 text-xs">
                <TableBody>{d.aging.map((b) => (
                  <TableRow key={b.key}><TableCell>{b.label}</TableCell><TableCell className="text-right">{b.invoices}</TableCell>
                    <TableCell className="text-right tabular-nums">{formatPaise(b.amount_paise)}</TableCell></TableRow>))}
                </TableBody>
              </Table>
            )}
          </CardContent>
        </Card>

        <Card className="xl:col-span-3">
          <CardHeader>
            <CardTitle>Largest overdue</CardTitle>
            <CardDescription>Top 10 by outstanding amount.</CardDescription>
          </CardHeader>
          <CardContent>
            <Table>
              <TableHeader><TableRow><TableHead>Customer</TableHead><TableHead>Invoice</TableHead><TableHead>Overdue</TableHead>
                <TableHead className="text-right">Outstanding</TableHead><TableHead /></TableRow></TableHeader>
              <TableBody>
                {d?.top_overdue.length === 0 && <TableRow><TableCell colSpan={5} className="h-24 text-center text-muted-foreground">Nothing overdue. 🎉</TableCell></TableRow>}
                {d?.top_overdue.map((i) => (
                  <TableRow key={i.invoice_id}>
                    <TableCell><Link className="font-medium hover:underline" href={`/customers/${i.customer_id}`}>{i.customer_name}</Link></TableCell>
                    <TableCell>{i.invoice_number}</TableCell>
                    <TableCell className="text-red-600">{i.days_overdue} days</TableCell>
                    <TableCell className="text-right tabular-nums">{formatPaise(i.outstanding_paise)}</TableCell>
                    <TableCell><StatusBadge status={i.status} /></TableCell>
                  </TableRow>
                ))}
              </TableBody>
            </Table>
            {d && (
              <div className="mt-4 grid grid-cols-2 gap-3 text-sm sm:grid-cols-4">
                {[["Reminders sent (7d)", d.activity.reminders_sent_7d], ["Delivered (7d)", d.activity.delivered_7d],
                  ["Replies (7d)", d.activity.replies_7d], ["Failed (7d)", d.activity.failed_7d]].map(([l, v]) => (
                  <div key={l as string} className="rounded-lg border p-3"><div className="text-xs text-muted-foreground">{l}</div>
                    <div className="text-lg font-semibold tabular-nums">{v}</div></div>))}
              </div>
            )}
          </CardContent>
        </Card>
      </div>
      <BreakdownCard />
    </>
  )
}
