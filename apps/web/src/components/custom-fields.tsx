"use client"

import { useQuery } from "@tanstack/react-query"
import { useState } from "react"

import { Button } from "@/components/ui/button"
import { Input } from "@/components/ui/input"
import { Label } from "@/components/ui/label"
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/components/ui/select"
import { api, type Schemas, unwrap } from "@/lib/api/client"
import { orgKey } from "@/lib/org-query"

export type Field = Schemas["CustomFieldOut"]
const NONE = "__none__"

export function useCustomFields(entity: "invoice" | "customer") {
  return useQuery({
    queryKey: orgKey("custom-fields", entity),
    queryFn: () => unwrap(api.GET("/custom-fields", { params: { query: { entity } } })),
    staleTime: 60_000,
  })
}

export function formatCustom(f: Field, v: unknown): string {
  if (v === undefined || v === null || v === "") return "—"
  if (f.type === "date" && typeof v === "string") {
    const [y, m, d] = v.split("-")
    return `${d}/${m}/${y}`
  }
  return String(v)
}

/** Edits org-defined fields. Values are sent as strings; the API validates and normalises them. */
export function CustomFieldsEditor({ fields, values, onSave, saving }: {
  fields: Field[]; values: Record<string, unknown>; onSave: (changes: Record<string, string | null>) => void; saving?: boolean
}) {
  const [draft, setDraft] = useState<Record<string, string>>(
    () => Object.fromEntries(fields.map((f) => [f.key, values[f.key] == null ? "" : String(values[f.key])])))
  if (fields.length === 0) return <p className="text-sm text-muted-foreground">No custom fields yet. Add them in Settings → Custom fields.</p>
  const changes = Object.fromEntries(fields
    .filter((f) => (draft[f.key] ?? "") !== (values[f.key] == null ? "" : String(values[f.key])))
    .map((f) => [f.key, draft[f.key] ? draft[f.key] : null]))
  return (
    <div className="grid gap-3">
      <div className="grid gap-3 sm:grid-cols-2">
        {fields.map((f) => (
          <div key={f.key} className="grid gap-1">
            <Label className="text-xs">{f.label}</Label>
            {f.type === "select" ? (
              <Select value={draft[f.key] || NONE} onValueChange={(v) => setDraft({ ...draft, [f.key]: v === NONE ? "" : v })}>
                <SelectTrigger className="w-full"><SelectValue /></SelectTrigger>
                <SelectContent>
                  <SelectItem value={NONE}>—</SelectItem>
                  {f.options.map((o) => <SelectItem key={o} value={o}>{o}</SelectItem>)}
                </SelectContent>
              </Select>
            ) : (
              <Input type={f.type === "date" ? "date" : "text"} inputMode={f.type === "number" ? "decimal" : undefined}
                value={draft[f.key] ?? ""} onChange={(e) => setDraft({ ...draft, [f.key]: e.target.value })} />
            )}
          </div>
        ))}
      </div>
      <div><Button size="sm" disabled={saving || Object.keys(changes).length === 0} onClick={() => onSave(changes)}>Save fields</Button></div>
    </div>
  )
}
