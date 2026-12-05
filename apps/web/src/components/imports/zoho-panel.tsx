"use client"

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query"
import { CheckCircle2, Link2, Loader2, RefreshCw, Unplug } from "lucide-react"
import { useState } from "react"
import { toast } from "sonner"

import { Button } from "@/components/ui/button"
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card"
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/components/ui/select"
import { api, type Schemas, unwrap } from "@/lib/api/client"
import { orgKey } from "@/lib/org-query"
import { formatDateTime } from "@/lib/format"

export function ZohoPanel({ canAdmin }: { canAdmin: boolean }) {
  const qc = useQueryClient()
  const [syncId, setSyncId] = useState<string | null>(null)
  const [zorg, setZorg] = useState("")
  const status = useQuery({ queryKey: orgKey("zoho"), queryFn: () => unwrap(api.GET("/integrations/zoho")) })

  const connect = useMutation({
    mutationFn: () => unwrap(api.POST("/integrations/zoho/authorize")),
    onSuccess: ({ url }) => window.location.assign(url),  // external Zoho consent page
    onError: (e) => toast.error(e.message),
  })
  const selectOrg = useMutation({
    mutationFn: () => unwrap(api.POST("/integrations/zoho/organization", { body: { organization_id: zorg } })),
    onSuccess: () => { toast.success("Zoho organisation selected"); qc.invalidateQueries({ queryKey: orgKey("zoho") }) },
    onError: (e) => toast.error(e.message),
  })
  const sync = useMutation({
    mutationFn: () => unwrap(api.POST("/integrations/zoho/sync")),
    onSuccess: (imp) => setSyncId(imp.id),
    onError: (e) => toast.error(e.message),
  })
  const disconnect = useMutation({
    mutationFn: () => unwrap(api.DELETE("/integrations/zoho")),
    onSuccess: () => { toast.success("Zoho Books disconnected"); qc.invalidateQueries({ queryKey: orgKey("zoho") }) },
    onError: (e) => toast.error(e.message),
  })
  const job = useQuery({
    queryKey: orgKey("zoho-sync", syncId),
    enabled: !!syncId,
    refetchInterval: (q) => (["done", "failed"].includes(q.state.data?.status ?? "") ? false : 1500),
    queryFn: async () => {
      const d = await unwrap(api.GET("/imports/{import_id}", { params: { path: { import_id: syncId! } } }))
      if (d.status === "done") { toast.success("Zoho sync complete"); qc.invalidateQueries({ queryKey: ["org"] }) }
      if (d.status === "failed") toast.error(d.error_message ?? "Zoho sync failed")
      return d
    },
  })

  const s = status.data
  const running = job.data && ["queued", "running"].includes(job.data.status)
  const last = (s?.last_sync ?? null) as Record<string, number> | null

  return (
    <Card>
      <CardHeader>
        <CardTitle className="flex items-center gap-2">
          Zoho Books {s?.status === "active" && <CheckCircle2 className="size-5 text-emerald-600" />}
        </CardTitle>
        <CardDescription>Pull customers and invoices straight from Zoho Books (India). Read-only: we never change your books.</CardDescription>
      </CardHeader>
      <CardContent className="space-y-4">
        {!s ? <Loader2 className="animate-spin" /> : !s.configured ? (
          <p className="rounded-lg border border-amber-200 bg-amber-50 p-3 text-sm text-amber-900">
            The server has no Zoho API client yet. An administrator must set <code>ZOHO_CLIENT_ID</code> and{" "}
            <code>ZOHO_CLIENT_SECRET</code> (from api-console.zoho.in) on the API.
          </p>
        ) : s.status === "disconnected" ? (
          <div className="space-y-2">
            <Button onClick={() => connect.mutate()} disabled={!canAdmin || connect.isPending}><Link2 /> Connect Zoho Books</Button>
            {!canAdmin && <p className="text-sm text-muted-foreground">Only owners and admins can connect Zoho.</p>}
          </div>
        ) : s.status === "needs_org_selection" ? (
          <div className="flex flex-wrap items-end gap-2">
            <div className="min-w-64 space-y-1">
              <div className="text-sm font-medium">Which Zoho Books organisation?</div>
              <Select value={zorg} onValueChange={setZorg}>
                <SelectTrigger className="w-full"><SelectValue placeholder="Choose organisation" /></SelectTrigger>
                <SelectContent>{(s.organizations as { organization_id: string; name: string }[]).map((o) => (
                  <SelectItem key={o.organization_id} value={o.organization_id}>{o.name}</SelectItem>))}</SelectContent>
              </Select>
            </div>
            <Button disabled={!zorg || selectOrg.isPending} onClick={() => selectOrg.mutate()}>Use this organisation</Button>
          </div>
        ) : (
          <div className="space-y-4">
            <div className="text-sm">Connected to <span className="font-medium">{s.account_name}</span>
              <span className="ml-2 font-mono text-xs text-muted-foreground">#{s.external_account_id}</span></div>
            {s.last_sync_at && last && (
              <div className="text-sm text-muted-foreground">
                Last sync {formatDateTime(s.last_sync_at)}: {last.invoices_created} new invoices,{" "}
                {last.invoices_updated} updated, {last.customers_created} new customers.
              </div>
            )}
            {job.data && <SyncResult imp={job.data} />}
            <div className="flex gap-2">
              <Button onClick={() => sync.mutate()} disabled={!!running || sync.isPending}>
                <RefreshCw className={running ? "animate-spin" : ""} /> {running ? "Syncing…" : "Sync now"}
              </Button>
              {canAdmin && <Button variant="outline" onClick={() => confirm("Disconnect Zoho Books?") && disconnect.mutate()}>
                <Unplug /> Disconnect</Button>}
            </div>
          </div>
        )}
      </CardContent>
    </Card>
  )
}

function SyncResult({ imp }: { imp: Schemas["ImportDetail"] }) {
  const z = (imp.meta?.zoho ?? null) as Record<string, number> | null
  const errs = (imp.meta?.first_errors ?? []) as { invoice: string; error: string }[]
  if (imp.status !== "done") return <p className="text-sm text-muted-foreground">{imp.status === "failed" ? imp.error_message : `Processed ${imp.processed_rows}…`}</p>
  return (
    <div className="space-y-2 rounded-lg border p-3 text-sm">
      {z && <div>{z.invoices_created} invoices added, {z.invoices_updated} updated, {z.customers_created} customers added, {z.skipped} drafts skipped.</div>}
      {errs.length > 0 && <ul className="list-disc pl-5 text-red-700">{errs.slice(0, 10).map((e, i) => <li key={i}>{e.invoice}: {e.error}</li>)}</ul>}
    </div>
  )
}
