"use client"

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query"
import { Plus } from "lucide-react"
import { useState } from "react"
import { toast } from "sonner"

import { Badge } from "@/components/ui/badge"
import { Button } from "@/components/ui/button"
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card"
import { Input } from "@/components/ui/input"
import { Label } from "@/components/ui/label"
import { Textarea } from "@/components/ui/textarea"
import { api, type Schemas, unwrap } from "@/lib/api/client"
import { orgKey } from "@/lib/org-query"

type Tpl = Schemas["MessageTemplateOut"]

function Editor({ t, onDone }: { t: Tpl | null; onDone: () => void }) {
  const qc = useQueryClient()
  const [name, setName] = useState(t?.name ?? "")
  const [lang, setLang] = useState(t?.language ?? "en")
  const [body, setBody] = useState(t?.body ?? "")
  const [wa, setWa] = useState(t?.wa_template_name ?? "")
  const [waLang, setWaLang] = useState(t?.wa_language_code ?? "")
  const vars = useQuery({ queryKey: ["template-vars"], queryFn: () => unwrap(api.GET("/message-templates/variables")), staleTime: Infinity })
  const preview = useQuery({
    queryKey: orgKey("tpl-preview", body),
    queryFn: () => unwrap(api.POST("/message-templates/preview", { body: { body } })),
    enabled: body.length > 0, placeholderData: (p) => p,
  })
  const save = useMutation({
    mutationFn: () => t
      ? unwrap(api.PATCH("/message-templates/{template_id}", { params: { path: { template_id: t.id } },
        body: { body, wa_template_name: wa || null, wa_language_code: waLang || null } }))
      : unwrap(api.POST("/message-templates", { body: { name, language: lang, body, wa_template_name: wa || null, wa_language_code: waLang || null } })),
    onSuccess: () => { toast.success("Template saved"); qc.invalidateQueries({ queryKey: ["org"] }); onDone() },
    onError: (e) => toast.error(e.message),
  })
  const del = useMutation({
    mutationFn: () => unwrap(api.DELETE("/message-templates/{template_id}", { params: { path: { template_id: t!.id } } })),
    onSuccess: () => { qc.invalidateQueries({ queryKey: ["org"] }); onDone() },
    onError: (e) => toast.error(e.message),
  })
  return (
    <div className="grid gap-4 lg:grid-cols-2">
      <div className="grid gap-3">
        {!t && <div className="grid grid-cols-3 gap-2">
          <div className="col-span-2 grid gap-1"><Label>Name</Label><Input placeholder="payment_reminder_custom" value={name} onChange={(e) => setName(e.target.value.toLowerCase().replace(/[^a-z0-9_]/g, "_"))} /></div>
          <div className="grid gap-1"><Label>Language</Label><Input maxLength={2} value={lang} onChange={(e) => setLang(e.target.value.toLowerCase())} /></div>
        </div>}
        <div className="grid gap-1"><Label>Message</Label><Textarea rows={8} value={body} onChange={(e) => setBody(e.target.value)} /></div>
        <div className="flex flex-wrap gap-1">
          {vars.data?.map((v) => (
            <button key={v.name} type="button" title={v.description} onClick={() => setBody(`${body}{{${v.name}}}`)}
              className="rounded border px-1.5 py-0.5 font-mono text-[11px] hover:bg-muted">{`{{${v.name}}}`}</button>))}
        </div>
        <div className="grid grid-cols-3 gap-2">
          <div className="col-span-2 grid gap-1"><Label>Approved WhatsApp template name</Label><Input value={wa} onChange={(e) => setWa(e.target.value)} /></div>
          <div className="grid gap-1"><Label>WA language code</Label><Input value={waLang} placeholder="en / hi / en_US" onChange={(e) => setWaLang(e.target.value)} /></div>
        </div>
        <p className="text-xs text-muted-foreground">Scheduled reminders use the Meta-approved Utility template with this name; its body variables are filled in the order they appear here. The text above is what replies inside the 24-hour window and previews use.</p>
        <div className="flex gap-2">
          <Button disabled={!body || (!t && !name) || save.isPending} onClick={() => save.mutate()}>Save</Button>
          <Button variant="outline" onClick={onDone}>Cancel</Button>
          {t && <Button variant="ghost" className="ml-auto text-red-600" onClick={() => del.mutate()}>Delete</Button>}
        </div>
      </div>
      <div>
        <Label>Preview</Label>
        <div className="mt-1 max-w-sm rounded-2xl rounded-tl-none bg-emerald-50 p-3 text-sm whitespace-pre-wrap shadow-sm dark:bg-emerald-950">
          {preview.data?.text || <span className="text-muted-foreground">Type a message…</span>}
        </div>
        {(preview.data?.unknown_variables.length ?? 0) > 0 && <p className="mt-2 text-xs text-red-600">Unknown: {preview.data!.unknown_variables.join(", ")}</p>}
      </div>
    </div>
  )
}

export function TemplateSettings() {
  const list = useQuery({ queryKey: orgKey("templates"), queryFn: () => unwrap(api.GET("/message-templates")) })
  const [editing, setEditing] = useState<Tpl | "new" | null>(null)
  return (
    <Card>
      <CardHeader className="flex-row items-start justify-between">
        <div><CardTitle>Message templates</CardTitle><CardDescription>Edit the wording per language. Customers get their own language when available.</CardDescription></div>
        <Button size="sm" onClick={() => setEditing("new")}><Plus /> New template</Button>
      </CardHeader>
      <CardContent className="grid gap-3">
        {editing && <div className="rounded-lg border p-4"><Editor key={editing === "new" ? "new" : editing.id} t={editing === "new" ? null : editing} onDone={() => setEditing(null)} /></div>}
        {list.data?.map((t) => (
          <button key={t.id} onClick={() => setEditing(t)} className="rounded-lg border p-3 text-left hover:bg-muted/50">
            <div className="flex items-center gap-2 text-sm font-medium">{t.name}<Badge variant="outline">{t.language}</Badge>
              {t.wa_template_name && <Badge variant="secondary" className="text-xs">WA: {t.wa_template_name}</Badge>}</div>
            <p className="mt-1 line-clamp-2 text-xs text-muted-foreground">{t.body}</p>
          </button>
        ))}
      </CardContent>
    </Card>
  )
}
