"use client"

import { useQuery } from "@tanstack/react-query"
import { Download } from "lucide-react"
import { useSearchParams } from "next/navigation"
import { Suspense, useEffect, useState } from "react"
import { toast } from "sonner"

import { ExcelImport } from "@/components/imports/excel-import"
import { ZohoPanel } from "@/components/imports/zoho-panel"
import { PageHeader } from "@/components/page-header"
import { StatusBadge } from "@/components/status-badge"
import { Button } from "@/components/ui/button"
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui/table"
import { Tabs, TabsContent, TabsList, TabsTrigger } from "@/components/ui/tabs"
import { api, downloadFile, unwrap } from "@/lib/api/client"
import { orgKey } from "@/lib/org-query"
import { useRequireOrg } from "@/lib/session"
import { formatDateTime } from "@/lib/format"

const ZOHO_MSG: Record<string, string> = {
  connected: "Zoho Books connected. Click “Sync now” to pull invoices.",
  select_org: "Zoho connected. Choose which organisation to use.",
}

function ImportsInner() {
  const params = useSearchParams()
  const { active } = useRequireOrg()
  const [tab, setTab] = useState(params.get("tab") ?? "excel")
  const history = useQuery({ queryKey: orgKey("imports"), queryFn: () => unwrap(api.GET("/imports")), refetchInterval: 5000 })

  useEffect(() => {
    const z = params.get("zoho")
    if (z === "error") toast.error(`Zoho connection failed: ${params.get("reason") ?? "unknown error"}`)
    else if (z && ZOHO_MSG[z]) toast.success(ZOHO_MSG[z])
  }, [params])

  return (
    <>
      <PageHeader title="Import" description="Bring in customers and invoices from Excel/CSV or Zoho Books." />
      <Tabs value={tab} onValueChange={setTab} className="space-y-4">
        <TabsList>
          <TabsTrigger value="excel">Excel / CSV</TabsTrigger>
          <TabsTrigger value="zoho">Zoho Books</TabsTrigger>
          <TabsTrigger value="history">History</TabsTrigger>
        </TabsList>
        <TabsContent value="excel"><ExcelImport /></TabsContent>
        <TabsContent value="zoho"><ZohoPanel canAdmin={["owner", "admin"].includes(active?.role ?? "")} /></TabsContent>
        <TabsContent value="history">
          <div className="rounded-xl border">
            <Table>
              <TableHeader><TableRow>
                <TableHead>When</TableHead><TableHead>Source</TableHead><TableHead>File</TableHead><TableHead>Status</TableHead>
                <TableHead className="text-right">Added</TableHead><TableHead className="text-right">Updated</TableHead>
                <TableHead className="text-right">Errors</TableHead><TableHead />
              </TableRow></TableHeader>
              <TableBody>
                {history.data?.items.length === 0 && <TableRow><TableCell colSpan={8} className="h-24 text-center text-muted-foreground">No imports yet.</TableCell></TableRow>}
                {history.data?.items.map((i) => (
                  <TableRow key={i.id}>
                    <TableCell>{formatDateTime(i.created_at)}</TableCell>
                    <TableCell className="capitalize">{i.source}</TableCell>
                    <TableCell className="max-w-48 truncate">{i.filename}</TableCell>
                    <TableCell><StatusBadge status={i.status} /></TableCell>
                    <TableCell className="text-right tabular-nums">{i.created_rows}</TableCell>
                    <TableCell className="text-right tabular-nums">{i.updated_rows}</TableCell>
                    <TableCell className="text-right tabular-nums">{i.error_rows}</TableCell>
                    <TableCell>{i.has_error_report && (
                      <Button size="icon" variant="ghost" aria-label="Download errors"
                        onClick={() => downloadFile(`/imports/${i.id}/errors.csv`, `import-errors-${i.id}.csv`)}><Download /></Button>)}
                    </TableCell>
                  </TableRow>
                ))}
              </TableBody>
            </Table>
          </div>
        </TabsContent>
      </Tabs>
    </>
  )
}

export default function ImportsPage() {
  return <Suspense><ImportsInner /></Suspense>
}
