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

/** Stored value -> editable text. Tags are shown as "South, Key account". */
function toDraft(v: unknown): string {
  if (v == null) return ""
  return Array.isArray(v) ? v.join(", ") : String(v)
}

export function formatCustom(f: Field, v: unknown): string {
  if (v === undefined || v === null || v === "") return "—"
  if (Array.isArray(v)) return v.length ? v.join(", ") : "—"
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
    () => Object.fromEntries(fields.map((f) => [f.key, toDraft(values[f.key])])))
  if (fields.length === 0) return <p className="text-sm text-muted-foreground">No custom fields yet. Add them in Settings → Custom fields.</p>
  const changes = Object.fromEntries(fields
    .filter((f) => (draft[f.key] ?? "") !== toDraft(values[f.key]))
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
            ) : f.type === "tags" ? (
              <div className="grid gap-1">
                <Input value={draft[f.key] ?? ""} placeholder="e.g. South, Key account"
                  onChange={(e) => setDraft({ ...draft, [f.key]: e.target.value })} />
                <span className="text-xs text-muted-foreground">
                  {f.options.length ? `Separate with commas. Allowed: ${f.options.join(", ")}` : "Separate tags with commas."}
                </span>
              </div>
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

/** Fields you can filter a list by: dropdowns, and tags (fixed list or typed). */
export function filterable(fields: Field[] | undefined): Field[] {
  return (fields ?? []).filter((f) => f.type === "select" || f.type === "tags")
}

/** One filter control. Fixed options -> dropdown; free tags -> type and press Enter. */
export function FieldFilter({ field, value, onChange, prefix = "" }: {
  field: Field; value: string; onChange: (v: string) => void; prefix?: string
}) {
  const [text, setText] = useState(value)
  const label = `${prefix}${field.label}`
  if (field.options.length) {
    return (
      <Select value={value || "__all__"} onValueChange={(v) => onChange(v === "__all__" ? "" : v)}>
        <SelectTrigger className="w-40"><SelectValue placeholder={label} /></SelectTrigger>
        <SelectContent>
          <SelectItem value="__all__">All {label}</SelectItem>
          {field.options.map((o) => <SelectItem key={o} value={o}>{o}</SelectItem>)}
        </SelectContent>
      </Select>
    )
  }
  return (
    <Input className="w-40" placeholder={`${label}…`} value={text} onChange={(e) => setText(e.target.value)}
      onBlur={() => text.trim() !== value && onChange(text.trim())}
      onKeyDown={(e) => { if (e.key === "Enter") onChange(text.trim()) }} />
  )
}
