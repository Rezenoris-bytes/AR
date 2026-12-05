"use client"

import { useQuery } from "@tanstack/react-query"
import { useRouter, useSearchParams } from "next/navigation"
import { Suspense } from "react"

import { PageHeader } from "@/components/page-header"
import { Badge } from "@/components/ui/badge"
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card"
import { CustomFieldSettings } from "@/components/settings/custom-fields"
import { GeneralSettings } from "@/components/settings/general"
import { ReminderSettings } from "@/components/settings/reminders"
import { TemplateSettings } from "@/components/settings/templates"
import { AISettings, WhatsAppSettings } from "@/components/settings/whatsapp-ai"
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui/table"
import { Tabs, TabsContent, TabsList, TabsTrigger } from "@/components/ui/tabs"
import { api, unwrap } from "@/lib/api/client"
import { getActiveOrg } from "@/lib/auth"

function SettingsInner() {
  const params = useSearchParams()
  const router = useRouter()
  const tab = params.get("tab") ?? "general"
  const org = getActiveOrg()
  const info = useQuery({ queryKey: ["org", org, "info"], queryFn: () => unwrap(api.GET("/org")) })
  const members = useQuery({ queryKey: ["org", org, "members"], queryFn: () => unwrap(api.GET("/org/members")) })

  return (
    <>
      <PageHeader title="Settings" description="Everything here is per organisation and editable by owners and admins." />
      <Tabs value={tab} onValueChange={(v) => router.replace(`/settings?tab=${v}`)}>
        <TabsList className="h-auto flex-wrap">
          <TabsTrigger value="general">General</TabsTrigger>
          <TabsTrigger value="reminders">Reminders</TabsTrigger>
          <TabsTrigger value="templates">Templates</TabsTrigger>
          <TabsTrigger value="fields">Custom fields</TabsTrigger>
          <TabsTrigger value="whatsapp">WhatsApp</TabsTrigger>
          <TabsTrigger value="ai">AI replies</TabsTrigger>
          <TabsTrigger value="team">Team</TabsTrigger>
        </TabsList>
        <TabsContent value="general"><GeneralSettings /></TabsContent>
        <TabsContent value="reminders"><ReminderSettings /></TabsContent>
        <TabsContent value="templates"><TemplateSettings /></TabsContent>
        <TabsContent value="fields"><CustomFieldSettings /></TabsContent>
        <TabsContent value="whatsapp"><WhatsAppSettings /></TabsContent>
        <TabsContent value="ai"><AISettings /></TabsContent>
        <TabsContent value="team">
      <div className="grid gap-6 lg:grid-cols-2">
        <Card>
          <CardHeader>
            <CardTitle>Organisation</CardTitle>
            <CardDescription>ID used for support. Data is isolated per organisation.</CardDescription>
          </CardHeader>
          <CardContent className="space-y-1 text-sm">
            <div className="font-medium">{info.data?.name}</div>
            <div className="font-mono text-xs text-muted-foreground">{info.data?.id}</div>
          </CardContent>
        </Card>
        <Card>
          <CardHeader>
            <CardTitle>Team</CardTitle>
            <CardDescription>Roles: owner, admin, member, viewer. Invites arrive in a later phase.</CardDescription>
          </CardHeader>
          <CardContent>
            <Table>
              <TableHeader><TableRow><TableHead>Email</TableHead><TableHead>Role</TableHead></TableRow></TableHeader>
              <TableBody>
                {members.data?.map((m) => (
                  <TableRow key={m.user_id}>
                    <TableCell>{m.email}</TableCell>
                    <TableCell><Badge variant="secondary" className="capitalize">{m.role}</Badge></TableCell>
                  </TableRow>
                ))}
              </TableBody>
            </Table>
          </CardContent>
        </Card>
      </div>
        </TabsContent>
      </Tabs>
    </>
  )
}

export default function SettingsPage() {
  return <Suspense><SettingsInner /></Suspense>
}
