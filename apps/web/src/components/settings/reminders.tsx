"use client"

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query"
import { Play, Plus, Trash2 } from "lucide-react"
import { useState } from "react"
import { toast } from "sonner"

import { Badge } from "@/components/ui/badge"
import { Button } from "@/components/ui/button"
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card"
import { Input } from "@/components/ui/input"
import { Label } from "@/components/ui/label"
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/components/ui/select"
import { Switch } from "@/components/ui/switch"
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui/table"
import { Tabs, TabsList, TabsTrigger } from "@/components/ui/tabs"
import { api, type Schemas, unwrap } from "@/lib/api/client"
import { orgKey } from "@/lib/org-query"

import { useOrgSettings } from "./use-settings"

const describe = (d: number) => d < 0 ? `${-d} days before due` : d === 0 ? "On the due date" : `${d} days after due`

export function ReminderSettings() {
  const qc = useQueryClient()
  const { settings, save } = useOrgSettings()
  const rules = useQuery({ queryKey: orgKey("rules"), queryFn: () => unwrap(api.GET("/reminder-rules")) })
  const templates = useQuery({ queryKey: orgKey("templates"), queryFn: () => unwrap(api.GET("/message-templates")) })
  const names = [...new Set(templates.data?.map((t) => t.name).filter((n) => !n.startsWith("reply_")) ?? [])]
  const [offset, setOffset] = useState("")
  const [tpl, setTpl] = useState("")
  const [result, setResult] = useState<Schemas["ReminderRunOut"] | null>(null)
  const inv = () => qc.invalidateQueries({ queryKey: ["org"] })
  const add = useMutation({
    mutationFn: () => unwrap(api.POST("/reminder-rules", { body: { offset_days: Number(offset), template_name: tpl, channel: "whatsapp", active: true } })),
    onSuccess: () => { setOffset(""); inv() }, onError: (e) => toast.error(e.message),
  })
  const patch = useMutation({
    mutationFn: ({ id, body }: { id: string; body: Schemas["ReminderRuleUpdate"] }) => unwrap(api.PATCH("/reminder-rules/{rule_id}", { params: { path: { rule_id: id } }, body })),
    onSuccess: inv, onError: (e) => toast.error(e.message),
  })
  const del = useMutation({
    mutationFn: (id: string) => unwrap(api.DELETE("/reminder-rules/{rule_id}", { params: { path: { rule_id: id } } })),
    onSuccess: inv,
  })
  const preview = useMutation({ mutationFn: () => unwrap(api.GET("/reminders/preview")), onSuccess: setResult, onError: (e) => toast.error(e.message) })
  const run = useMutation({
    mutationFn: () => unwrap(api.POST("/reminders/run", { params: { query: { ignore_window: false } } })),
    onSuccess: (r) => { setResult(r); toast[r.ran ? "success" : "info"](r.ran ? `Done: ${r.queued} queued, ${r.dry_run} dry-run, ${r.skipped} skipped` : r.reason ?? "Nothing to do"); inv() },
    onError: (e) => toast.error(e.message),
  })
  const [rate, setRate] = useState<string | null>(null)

  return (
    <div className="grid gap-6">
      <Card>
        <CardHeader><CardTitle>Sending mode</CardTitle>
          <CardDescription>Start with dry run: messages are prepared and shown in timelines but nothing is sent.</CardDescription></CardHeader>
        <CardContent className="grid gap-4">
          {settings && <>
            <Tabs value={settings.reminders_mode} onValueChange={(v) => save.mutate({ reminders_mode: v })}>
              <TabsList><TabsTrigger value="off">Off</TabsTrigger><TabsTrigger value="dry_run">Dry run</TabsTrigger><TabsTrigger value="live">Live (WhatsApp)</TabsTrigger></TabsList>
            </Tabs>
            <div className="flex items-end gap-2">
              <div className="grid gap-1"><Label>Max messages per minute</Label>
                <Input className="w-32" type="number" min={1} max={1000} value={rate ?? settings.max_messages_per_minute} onChange={(e) => setRate(e.target.value)} /></div>
              <Button variant="outline" disabled={rate === null} onClick={() => { save.mutate({ max_messages_per_minute: Number(rate) }); setRate(null) }}>Save</Button>
            </div>
          </>}
          <div className="flex gap-2">
            <Button variant="outline" onClick={() => preview.mutate()} disabled={preview.isPending}>Preview today</Button>
            <Button onClick={() => run.mutate()} disabled={run.isPending}><Play /> Run now</Button>
          </div>
          {result && (
            <div className="rounded-lg border">
              <div className="flex flex-wrap gap-2 border-b p-3 text-sm">
                <Badge variant="outline">mode: {result.mode}</Badge>
                <Badge variant={result.window_open ? "secondary" : "outline"}>{result.window_open ? "send window open" : result.window_reason}</Badge>
                {result.reason && <span className="text-muted-foreground">{result.reason}</span>}
              </div>
              <Table>
                <TableHeader><TableRow><TableHead>Customer</TableHead><TableHead>Invoice</TableHead><TableHead>Rule</TableHead><TableHead>Status</TableHead><TableHead>Message</TableHead></TableRow></TableHeader>
                <TableBody>
                  {result.items.length === 0 && <TableRow><TableCell colSpan={5} className="h-16 text-center text-muted-foreground">No reminders due today.</TableCell></TableRow>}
                  {result.items.map((i) => (
                    <TableRow key={i.invoice_id + i.offset_days}>
                      <TableCell>{i.customer}</TableCell><TableCell>{i.invoice_number}</TableCell><TableCell>{describe(i.offset_days)}</TableCell>
                      <TableCell><Badge variant="secondary">{i.status}</Badge>{i.reason && <div className="text-xs text-muted-foreground">{i.reason}</div>}</TableCell>
                      <TableCell className="max-w-md whitespace-pre-wrap text-xs">{i.content}</TableCell>
                    </TableRow>))}
                </TableBody>
              </Table>
            </div>
          )}
        </CardContent>
      </Card>

      <Card>
        <CardHeader><CardTitle>Reminder schedule</CardTitle>
          <CardDescription>One WhatsApp message per rule per invoice. Paid, disputed, paused or promised invoices are skipped automatically.</CardDescription></CardHeader>
        <CardContent className="grid gap-4">
          <Table>
            <TableHeader><TableRow><TableHead>When</TableHead><TableHead>Template</TableHead><TableHead>Active</TableHead><TableHead /></TableRow></TableHeader>
            <TableBody>
              {rules.data?.map((r) => (
                <TableRow key={r.id}>
                  <TableCell>{describe(r.offset_days)}</TableCell>
                  <TableCell>
                    <Select value={r.template_name} onValueChange={(v) => patch.mutate({ id: r.id, body: { template_name: v } })}>
                      <SelectTrigger className="w-64"><SelectValue /></SelectTrigger>
                      <SelectContent>{[...new Set([...names, r.template_name])].map((n) => <SelectItem key={n} value={n}>{n}</SelectItem>)}</SelectContent>
                    </Select>
                  </TableCell>
                  <TableCell><Switch checked={r.active} onCheckedChange={(v) => patch.mutate({ id: r.id, body: { active: v } })} /></TableCell>
                  <TableCell className="text-right"><Button size="icon" variant="ghost" onClick={() => del.mutate(r.id)} aria-label="Delete rule"><Trash2 /></Button></TableCell>
                </TableRow>))}
            </TableBody>
          </Table>
          <div className="flex flex-wrap items-end gap-2">
            <div className="grid gap-1"><Label>Days from due date</Label><Input className="w-40" type="number" placeholder="e.g. -3 or 10" value={offset} onChange={(e) => setOffset(e.target.value)} /></div>
            <div className="grid gap-1"><Label>Template</Label>
              <Select value={tpl} onValueChange={setTpl}><SelectTrigger className="w-64"><SelectValue placeholder="Choose" /></SelectTrigger>
                <SelectContent>{names.map((n) => <SelectItem key={n} value={n}>{n}</SelectItem>)}</SelectContent></Select></div>
            <Button disabled={offset === "" || !tpl || add.isPending} onClick={() => add.mutate()}><Plus /> Add rule</Button>
          </div>
        </CardContent>
      </Card>
    </div>
  )
}
