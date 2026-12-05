"use client"

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query"
import { CheckCircle2, Download, FileSpreadsheet, Loader2, UploadCloud, XCircle } from "lucide-react"
import { useRef, useState } from "react"
import { toast } from "sonner"

import { Badge } from "@/components/ui/badge"
import { Button } from "@/components/ui/button"
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card"
import { Progress } from "@/components/ui/progress"
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/components/ui/select"
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui/table"
import { Tabs, TabsList, TabsTrigger } from "@/components/ui/tabs"
import { api, authedFetch, downloadFile, type Schemas, unwrap } from "@/lib/api/client"
import { orgKey } from "@/lib/org-query"

type Detail = Schemas["ImportDetail"]
const NONE = "__none__"

const LABELS: Record<string, string> = {
  name: "Customer name", customer_name: "Customer name", phone: "Mobile number", email: "Email", gstin: "GSTIN",
  language: "Language", whatsapp_opt_in: "WhatsApp consent (yes/no)", invoice_number: "Invoice number",
  issue_date: "Invoice date", due_date: "Due date", credit_days: "Credit days", amount: "Invoice total",
  amount_paid: "Amount paid", outstanding: "Outstanding / pending",
}

export function ExcelImport() {
  const qc = useQueryClient()
  const fileRef = useRef<HTMLInputElement>(null)
  const [kind, setKind] = useState<"invoices" | "customers">("invoices")
  const [imp, setImp] = useState<Detail | null>(null)
  const [mapping, setMapping] = useState<Record<string, string | null>>({})
  const [dragging, setDragging] = useState(false)

  const uploadM = useMutation({
    mutationFn: async (file: File) => {
      const fd = new FormData()
      fd.append("file", file)
      fd.append("kind", kind)
      return (await authedFetch("/imports", { method: "POST", body: fd })).json() as Promise<Detail>
    },
    onSuccess: (d) => { setImp(d); setMapping(d.suggested_mapping ?? {}) },
    onError: (e) => toast.error(e.message),
  })

  const startM = useMutation({
    mutationFn: () => unwrap(api.POST("/imports/{import_id}/start", {
      params: { path: { import_id: imp!.id } }, body: { mapping } })),
    onSuccess: (d) => setImp(d),
    onError: (e) => toast.error(e.message),
  })

  const sheetM = useMutation({
    mutationFn: (sheet: string) => unwrap(api.POST("/imports/{import_id}/sheet", {
      params: { path: { import_id: imp!.id } }, body: { sheet } })),
    onSuccess: (d) => { setImp(d); setMapping(d.suggested_mapping ?? {}) },
    onError: (e) => toast.error(e.message),
  })

  const running = imp && ["queued", "running"].includes(imp.status)
  useQuery({
    queryKey: orgKey("import-poll", imp?.id),
    enabled: !!running,
    refetchInterval: 1000,
    queryFn: async () => {
      const d = await unwrap(api.GET("/imports/{import_id}", { params: { path: { import_id: imp!.id } } }))
      setImp(d)
      if (d.status === "done") {
        toast.success(`Import finished: ${d.created_rows} added, ${d.updated_rows} updated`)
        qc.invalidateQueries({ queryKey: ["org"] })
      }
      return d
    },
  })

  function pick(f: File | undefined) { if (f) uploadM.mutate(f) }
  const reset = () => { setImp(null); setMapping({}); if (fileRef.current) fileRef.current.value = "" }

  // ---- step 1: upload
  if (!imp) return (
    <Card>
      <CardHeader>
        <CardTitle>Upload Excel or CSV</CardTitle>
        <CardDescription>Tally / Busy “Bills Receivable” or “Outstanding” reports, Zoho exports, or your own sheet.</CardDescription>
      </CardHeader>
      <CardContent className="space-y-4">
        <Tabs value={kind} onValueChange={(v) => setKind(v as typeof kind)}>
          <TabsList><TabsTrigger value="invoices">Invoices (with customers)</TabsTrigger><TabsTrigger value="customers">Customers only</TabsTrigger></TabsList>
        </Tabs>
        <label
          onDragOver={(e) => { e.preventDefault(); setDragging(true) }} onDragLeave={() => setDragging(false)}
          onDrop={(e) => { e.preventDefault(); setDragging(false); pick(e.dataTransfer.files[0]) }}
          className={`flex cursor-pointer flex-col items-center justify-center gap-2 rounded-xl border-2 border-dashed p-10 text-center transition ${dragging ? "border-primary bg-primary/5" : "hover:bg-muted/50"}`}>
          {uploadM.isPending ? <Loader2 className="size-8 animate-spin text-muted-foreground" /> : <UploadCloud className="size-8 text-muted-foreground" />}
          <div className="font-medium">{uploadM.isPending ? "Reading file…" : "Drop a file here or click to choose"}</div>
          <div className="text-sm text-muted-foreground">.xlsx or .csv, up to 20 MB. Dates are read as dd/mm/yyyy.</div>
          <input ref={fileRef} type="file" accept=".xlsx,.xlsm,.csv" className="hidden" data-testid="file-input"
            onChange={(e) => pick(e.target.files?.[0])} />
        </label>
      </CardContent>
    </Card>
  )

  // ---- step 2: mapping
  if (imp.status === "mapping") {
    const required = new Set(imp.required)
    if (imp.kind === "invoices") { required.add("amount|outstanding"); required.add("due_date|credit_days") }
    const ok = imp.required.every((f) => mapping[f]) && (imp.kind !== "invoices" ||
      ((mapping.amount || mapping.outstanding) && (mapping.due_date || mapping.credit_days)))
    return (
      <Card>
        <CardHeader>
          <CardTitle className="flex items-center gap-2"><FileSpreadsheet className="size-5" /> {imp.filename}</CardTitle>
          <CardDescription>{imp.total_rows.toLocaleString("en-IN")} rows found. Match your columns. We guessed where we could.</CardDescription>
        </CardHeader>
        <CardContent className="space-y-6">
          {(imp.sheets?.length ?? 0) > 1 && (
            <div className="flex flex-wrap items-center gap-2 text-sm">
              <span className="font-medium">Sheet</span>
              <Tabs value={imp.sheet ?? undefined} onValueChange={(v) => sheetM.mutate(v)}>
                <TabsList className="h-auto flex-wrap">
                  {imp.sheets!.map((s) => <TabsTrigger key={s} value={s} disabled={sheetM.isPending}>{s}</TabsTrigger>)}
                </TabsList>
              </Tabs>
              <span className="text-muted-foreground">We picked the tab that looks like invoice data; choose another if needed.</span>
            </div>
          )}
          <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-3">
            {imp.fields.map((f) => {
              const req = imp.required.includes(f)
              const either = (f === "amount" || f === "outstanding") ? "amount or outstanding"
                : (f === "due_date" || f === "credit_days") ? "due date or credit days" : null
              return (
                <div key={f} className="space-y-1">
                  <div className="flex items-center gap-2 text-sm font-medium">
                    {imp.field_labels?.[f] ?? LABELS[f] ?? f}
                    {req && <Badge variant="secondary" className="text-[10px]">required</Badge>}
                    {imp.kind === "invoices" && either && <Badge variant="outline" className="text-[10px]">{either}</Badge>}
                  </div>
                  <Select value={mapping[f] ?? NONE} onValueChange={(v) => setMapping({ ...mapping, [f]: v === NONE ? null : v })}>
                    <SelectTrigger className="w-full" data-testid={`map-${f}`}><SelectValue /></SelectTrigger>
                    <SelectContent>
                      <SelectItem value={NONE}>— not in file —</SelectItem>
                      {imp.columns.map((c) => <SelectItem key={c} value={c}>{c}</SelectItem>)}
                    </SelectContent>
                  </Select>
                </div>
              )
            })}
          </div>
          <div>
            <div className="mb-2 text-sm font-medium">Preview (first {imp.preview.length} rows)</div>
            <div className="overflow-x-auto rounded-lg border">
              <Table>
                <TableHeader><TableRow>{imp.columns.map((c) => (
                  <TableHead key={c} className="whitespace-nowrap">{c}
                    {Object.entries(mapping).filter(([, v]) => v === c).map(([k]) => (
                      <div key={k} className="text-[10px] font-normal text-primary">→ {imp.field_labels?.[k] ?? LABELS[k] ?? k}</div>))}
                  </TableHead>))}</TableRow></TableHeader>
                <TableBody>{imp.preview.map((r, i) => (
                  <TableRow key={i}>{r.map((c, j) => <TableCell key={j} className="whitespace-nowrap">{c ?? ""}</TableCell>)}</TableRow>
                ))}</TableBody>
              </Table>
            </div>
          </div>
          <div className="flex justify-end gap-2">
            <Button variant="outline" onClick={reset}>Cancel</Button>
            <Button disabled={!ok || startM.isPending} onClick={() => startM.mutate()}>
              Import {imp.total_rows.toLocaleString("en-IN")} rows
            </Button>
          </div>
        </CardContent>
      </Card>
    )
  }

  // ---- step 3: progress / result
  const pct = imp.total_rows ? Math.round((imp.processed_rows / imp.total_rows) * 100) : 0
  const errs = (imp.meta?.first_errors ?? []) as { row: number; error: string }[]
  return (
    <Card>
      <CardHeader>
        <CardTitle className="flex items-center gap-2">
          {running && <Loader2 className="size-5 animate-spin" />}
          {imp.status === "done" && <CheckCircle2 className="size-5 text-emerald-600" />}
          {imp.status === "failed" && <XCircle className="size-5 text-red-600" />}
          {running ? "Importing…" : imp.status === "done" ? "Import complete" : "Import failed"}
        </CardTitle>
        <CardDescription>{imp.filename}</CardDescription>
      </CardHeader>
      <CardContent className="space-y-4">
        <Progress value={imp.status === "done" ? 100 : pct} />
        <div className="grid grid-cols-2 gap-3 sm:grid-cols-4">
          {[["Rows", imp.total_rows], ["Added", imp.created_rows], ["Updated", imp.updated_rows], ["Errors", imp.error_rows]].map(([l, v]) => (
            <div key={l as string} className="rounded-lg border p-3">
              <div className="text-xs text-muted-foreground">{l}</div>
              <div className={`text-xl font-semibold tabular-nums ${l === "Errors" && Number(v) > 0 ? "text-red-600" : ""}`}>{Number(v).toLocaleString("en-IN")}</div>
            </div>
          ))}
        </div>
        {imp.status === "done" && (Number(imp.meta?.skipped ?? 0) > 0 || Number(imp.meta?.payments ?? 0) > 0) && (
          <p className="text-sm text-muted-foreground">
            {Number(imp.meta?.skipped ?? 0) > 0 && `${imp.meta?.skipped} draft/cancelled invoices skipped. `}
            {Number(imp.meta?.payments ?? 0) > 0 && `${imp.meta?.payments} new payments recorded (balance went down since the last import).`}
          </p>
        )}
        {imp.error_message && <p className="text-sm text-red-600">{imp.error_message}</p>}
        {errs.length > 0 && (
          <div className="rounded-lg border">
            <div className="flex items-center justify-between border-b p-3">
              <span className="text-sm font-medium">Rows that were skipped</span>
              {imp.has_error_report && (
                <Button size="sm" variant="outline" onClick={() => downloadFile(`/imports/${imp.id}/errors.csv`, `import-errors-${imp.id}.csv`)}>
                  <Download /> Download all {imp.error_rows} as CSV
                </Button>)}
            </div>
            <ul className="max-h-60 divide-y overflow-auto text-sm">
              {errs.map((e) => <li key={e.row} className="flex gap-3 px-3 py-2"><span className="w-16 shrink-0 text-muted-foreground">Row {e.row}</span>{e.error}</li>)}
            </ul>
          </div>
        )}
        {!running && <div className="flex justify-end"><Button onClick={reset}>Import another file</Button></div>}
      </CardContent>
    </Card>
  )
}
