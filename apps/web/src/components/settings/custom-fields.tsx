"use client"

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query"
import { Trash2 } from "lucide-react"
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
import { api, unwrap } from "@/lib/api/client"
import { orgKey } from "@/lib/org-query"

export function CustomFieldSettings() {
  const qc = useQueryClient()
  const list = useQuery({ queryKey: orgKey("custom-fields", "all"), queryFn: () => unwrap(api.GET("/custom-fields")) })
  const [entity, setEntity] = useState<"invoice" | "customer">("invoice")
  const [label, setLabel] = useState("")
  const [type, setType] = useState("text")
  const [options, setOptions] = useState("")
  const inv = () => qc.invalidateQueries({ queryKey: ["org"] })
  const add = useMutation({
    mutationFn: () => unwrap(api.POST("/custom-fields", { body: { entity, label, type, show_in_list: true, position: list.data?.length ?? 0,
      options: type === "select" || type === "tags" ? options.split(",").map((o) => o.trim()).filter(Boolean) : [] } })),
    onSuccess: () => { setLabel(""); setOptions(""); inv() }, onError: (e) => toast.error(e.message),
  })
  const patch = useMutation({
    mutationFn: ({ id, show }: { id: string; show: boolean }) => unwrap(api.PATCH("/custom-fields/{field_id}", { params: { path: { field_id: id } }, body: { show_in_list: show } })),
    onSuccess: inv,
  })
  const del = useMutation({
    mutationFn: (id: string) => unwrap(api.DELETE("/custom-fields/{field_id}", { params: { path: { field_id: id } } })),
    onSuccess: inv,
  })
  return (
    <Card>
      <CardHeader><CardTitle>Custom fields</CardTitle>
        <CardDescription>Your own columns, like Branch, Salesperson, Follow-up date or Remarks. They can be filled from Excel imports (match by column name), shown in lists and used in saved views.</CardDescription></CardHeader>
      <CardContent className="grid gap-4">
        <Table>
          <TableHeader><TableRow><TableHead>Label</TableHead><TableHead>On</TableHead><TableHead>Type</TableHead><TableHead>Key</TableHead><TableHead>Show in list</TableHead><TableHead /></TableRow></TableHeader>
          <TableBody>
            {list.data?.length === 0 && <TableRow><TableCell colSpan={6} className="h-16 text-center text-muted-foreground">No custom fields yet.</TableCell></TableRow>}
            {list.data?.map((f) => (
              <TableRow key={f.id}>
                <TableCell className="font-medium">{f.label}</TableCell><TableCell className="capitalize">{f.entity}</TableCell>
                <TableCell>{f.type === "tags" ? "Tags" : f.type}{(f.type === "select" || f.type === "tags") && <div className="flex flex-wrap gap-1 pt-1">{f.options.map((o) => <Badge key={o} variant="outline" className="text-[10px]">{o}</Badge>)}</div>}</TableCell>
                <TableCell className="font-mono text-xs">{f.key}</TableCell>
                <TableCell><Switch checked={f.show_in_list} onCheckedChange={(v) => patch.mutate({ id: f.id, show: v })} /></TableCell>
                <TableCell className="text-right"><Button size="icon" variant="ghost" onClick={() => del.mutate(f.id)} aria-label="Delete field"><Trash2 /></Button></TableCell>
              </TableRow>))}
          </TableBody>
        </Table>
        <div className="flex flex-wrap items-end gap-2">
          <div className="grid gap-1"><Label>Label</Label><Input className="w-48" value={label} onChange={(e) => setLabel(e.target.value)} placeholder="Branch" /></div>
          <div className="grid gap-1"><Label>On</Label>
            <Select value={entity} onValueChange={(v) => setEntity(v as typeof entity)}><SelectTrigger className="w-32"><SelectValue /></SelectTrigger>
              <SelectContent><SelectItem value="invoice">Invoices</SelectItem><SelectItem value="customer">Customers</SelectItem></SelectContent></Select></div>
          <div className="grid gap-1"><Label>Type</Label>
            <Select value={type} onValueChange={setType}><SelectTrigger className="w-32"><SelectValue /></SelectTrigger>
              <SelectContent><SelectItem value="text">Text</SelectItem><SelectItem value="number">Number</SelectItem><SelectItem value="date">Date</SelectItem><SelectItem value="select">Dropdown</SelectItem><SelectItem value="tags">Tags (several)</SelectItem></SelectContent></Select></div>
          {(type === "select" || type === "tags") && <div className="grid gap-1"><Label>{type === "tags" ? "Allowed tags (optional, comma separated)" : "Options (comma separated)"}</Label><Input className="w-64" value={options} onChange={(e) => setOptions(e.target.value)} placeholder="Chennai, Whole, Account team" /></div>}
          <Button disabled={!label.trim() || add.isPending} onClick={() => add.mutate()}>Add field</Button>
        </div>
      </CardContent>
    </Card>
  )
}
