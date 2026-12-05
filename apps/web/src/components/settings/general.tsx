"use client"

import { useState } from "react"

import { Button } from "@/components/ui/button"
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card"
import { Input } from "@/components/ui/input"
import { Label } from "@/components/ui/label"
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/components/ui/select"
import { Switch } from "@/components/ui/switch"
import type { Schemas } from "@/lib/api/client"

import { useOrgSettings } from "./use-settings"

const LANGS = [["en", "English"], ["hi", "Hindi"], ["ta", "Tamil"], ["te", "Telugu"], ["mr", "Marathi"], ["gu", "Gujarati"],
  ["kn", "Kannada"], ["bn", "Bengali"], ["ml", "Malayalam"]]

function Form({ s, onSave, saving }: { s: Schemas["OrgSettingsOut"]; onSave: (b: Schemas["OrgSettingsUpdate"]) => void; saving: boolean }) {
  const [name, setName] = useState(s.business_display_name ?? "")
  const [start, setStart] = useState(s.send_window_start.slice(0, 5))
  const [end, setEnd] = useState(s.send_window_end.slice(0, 5))
  const [sundays, setSundays] = useState(s.skip_sundays)
  const [tz, setTz] = useState(s.timezone)
  const [lang, setLang] = useState(s.default_language)
  const [buckets, setBuckets] = useState(s.aging_buckets.join(", "))
  const parsed = buckets.split(",").map((x) => Number(x.trim())).filter((n) => Number.isInteger(n) && n > 0)
  const bucketsOk = parsed.length > 0 && parsed.every((n, i) => i === 0 || n > parsed[i - 1])
  return (
    <div className="grid gap-5">
      <div className="grid gap-1 sm:max-w-md"><Label>Business name in messages</Label>
        <Input value={name} onChange={(e) => setName(e.target.value)} placeholder="Defaults to the organisation name" />
        <p className="text-xs text-muted-foreground">Used as {"{{business_name}}"} in templates.</p></div>
      <div className="grid gap-4 sm:grid-cols-3">
        <div className="grid gap-1"><Label>Send from</Label><Input type="time" value={start} onChange={(e) => setStart(e.target.value)} /></div>
        <div className="grid gap-1"><Label>Send until</Label><Input type="time" value={end} onChange={(e) => setEnd(e.target.value)} /></div>
        <div className="grid gap-1"><Label>Timezone</Label><Input value={tz} onChange={(e) => setTz(e.target.value)} /></div>
      </div>
      <label className="flex items-center gap-3 text-sm"><Switch checked={sundays} onCheckedChange={setSundays} /> Don&apos;t send on Sundays</label>
      <div className="grid gap-4 sm:grid-cols-2">
        <div className="grid gap-1"><Label>Default message language</Label>
          <Select value={lang} onValueChange={setLang}>
            <SelectTrigger className="w-full"><SelectValue /></SelectTrigger>
            <SelectContent>{LANGS.map(([k, v]) => <SelectItem key={k} value={k}>{v}</SelectItem>)}</SelectContent>
          </Select>
          <p className="text-xs text-muted-foreground">Used when a customer has no language or no template exists in theirs.</p></div>
        <div className="grid gap-1"><Label>Ageing buckets (days)</Label>
          <Input value={buckets} onChange={(e) => setBuckets(e.target.value)} placeholder="30, 60, 90" />
          <p className={`text-xs ${bucketsOk ? "text-muted-foreground" : "text-red-600"}`}>
            {bucketsOk ? `Not due · ${parsed.map((b, i) => `${i ? parsed[i - 1] + 1 : 0}–${b}`).join(" · ")} · ${parsed.at(-1)}+` : "Increasing whole numbers, e.g. 30, 60, 90"}</p></div>
      </div>
      <div><Button disabled={saving || !bucketsOk || start >= end} onClick={() => onSave({
        business_display_name: name.trim() || null, send_window_start: start, send_window_end: end, skip_sundays: sundays,
        timezone: tz, default_language: lang, aging_buckets: parsed })}>Save</Button></div>
    </div>
  )
}

export function GeneralSettings() {
  const { settings, save } = useOrgSettings()
  return (
    <Card>
      <CardHeader><CardTitle>General</CardTitle><CardDescription>When messages may go out and how reports are grouped.</CardDescription></CardHeader>
      <CardContent>{settings && <Form key={JSON.stringify(settings)} s={settings} onSave={(b) => save.mutate(b)} saving={save.isPending} />}</CardContent>
    </Card>
  )
}
