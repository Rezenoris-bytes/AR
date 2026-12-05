"use client"

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query"
import { useState } from "react"
import { toast } from "sonner"

import { Badge } from "@/components/ui/badge"
import { Button } from "@/components/ui/button"
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card"
import { Input } from "@/components/ui/input"
import { Label } from "@/components/ui/label"
import { Switch } from "@/components/ui/switch"
import { api, unwrap } from "@/lib/api/client"
import { API_URL } from "@/lib/auth"
import { orgKey } from "@/lib/org-query"

import { useOrgSettings } from "./use-settings"

export function WhatsAppSettings() {
  const qc = useQueryClient()
  const status = useQuery({ queryKey: orgKey("whatsapp"), queryFn: () => unwrap(api.GET("/integrations/whatsapp")) })
  const [pnid, setPnid] = useState("")
  const [waba, setWaba] = useState("")
  const [token, setToken] = useState("")
  const connect = useMutation({
    mutationFn: () => unwrap(api.PUT("/integrations/whatsapp", { body: { phone_number_id: pnid || status.data!.phone_number_id!, waba_id: waba || null, access_token: token || null, verify: true } })),
    onSuccess: () => { toast.success("WhatsApp connected"); setToken(""); qc.invalidateQueries({ queryKey: ["org"] }) },
    onError: (e) => toast.error(e.message),
  })
  const disconnect = useMutation({
    mutationFn: () => unwrap(api.DELETE("/integrations/whatsapp")),
    onSuccess: () => qc.invalidateQueries({ queryKey: ["org"] }),
  })
  const s = status.data
  return (
    <Card>
      <CardHeader><CardTitle>WhatsApp Business (Meta Cloud API)</CardTitle>
        <CardDescription>Your own WhatsApp Business number. The access token is encrypted and never shown again.</CardDescription></CardHeader>
      <CardContent className="grid gap-4">
        <div className="flex flex-wrap items-center gap-2 text-sm">
          <Badge variant={s?.status === "active" ? "default" : "outline"}>{s?.status ?? "…"}</Badge>
          {s?.display_phone && <span>{s.display_phone}</span>}{s?.verified_name && <span className="text-muted-foreground">({s.verified_name})</span>}
          {s && !s.webhook_configured && <Badge variant="outline" className="text-amber-700">server webhook secret not set</Badge>}
        </div>
        <div className="grid gap-3 sm:grid-cols-2">
          <div className="grid gap-1"><Label>Phone number ID</Label><Input value={pnid} placeholder={s?.phone_number_id ?? "from Meta → WhatsApp → API setup"} onChange={(e) => setPnid(e.target.value.trim())} /></div>
          <div className="grid gap-1"><Label>WhatsApp Business Account ID (optional)</Label><Input value={waba} placeholder={s?.waba_id ?? ""} onChange={(e) => setWaba(e.target.value.trim())} /></div>
          <div className="grid gap-1 sm:col-span-2"><Label>Permanent access token</Label>
            <Input type="password" autoComplete="off" value={token} placeholder={s?.status === "active" ? "•••••• (leave empty to keep)" : "System user token"} onChange={(e) => setToken(e.target.value.trim())} /></div>
        </div>
        <p className="text-xs text-muted-foreground">Webhook URL for Meta: <code>{API_URL}/webhooks/whatsapp</code> (subscribe to <code>messages</code>).</p>
        <div className="flex gap-2">
          <Button disabled={connect.isPending || !(pnid || s?.phone_number_id) || !(token || s?.status === "active")} onClick={() => connect.mutate()}>{s?.status === "active" ? "Update" : "Connect"}</Button>
          {s?.status === "active" && <Button variant="ghost" onClick={() => disconnect.mutate()}>Disconnect</Button>}
        </div>
      </CardContent>
    </Card>
  )
}

export function AISettings() {
  const { settings, save } = useOrgSettings()
  const [th, setTh] = useState<string | null>(null)
  if (!settings) return null
  return (
    <Card>
      <CardHeader><CardTitle>AI reply handling</CardTitle>
        <CardDescription>Customer replies are read by AI: promises pause reminders, disputes stop them, payment claims pause them for checking. Anything unsure goes to the human inbox.</CardDescription></CardHeader>
      <CardContent className="grid gap-4">
        <label className="flex items-center gap-3 text-sm"><Switch checked={settings.ai_enabled} onCheckedChange={(v) => save.mutate({ ai_enabled: v })} /> Understand replies with AI</label>
        <label className="flex items-center gap-3 text-sm"><Switch checked={settings.auto_reply} onCheckedChange={(v) => save.mutate({ auto_reply: v })} /> Send automatic acknowledgements (within 24 hours of the customer&apos;s message)</label>
        <div className="flex items-end gap-2">
          <div className="grid gap-1"><Label>Confidence needed to act automatically (%)</Label>
            <Input className="w-32" type="number" min={0} max={100} value={th ?? Math.round(settings.ai_confidence_threshold * 100)} onChange={(e) => setTh(e.target.value)} /></div>
          <Button variant="outline" disabled={th === null} onClick={() => { save.mutate({ ai_confidence_threshold: Number(th) / 100 }); setTh(null) }}>Save</Button>
        </div>
      </CardContent>
    </Card>
  )
}
