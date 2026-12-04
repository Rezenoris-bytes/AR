"use client"

import { useQuery } from "@tanstack/react-query"

import { PageHeader } from "@/components/page-header"
import { Badge } from "@/components/ui/badge"
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card"
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui/table"
import { api, unwrap } from "@/lib/api/client"
import { getActiveOrg } from "@/lib/auth"

export default function SettingsPage() {
  const org = getActiveOrg()
  const info = useQuery({ queryKey: ["org", org, "info"], queryFn: () => unwrap(api.GET("/org")) })
  const members = useQuery({ queryKey: ["org", org, "members"], queryFn: () => unwrap(api.GET("/org/members")) })

  return (
    <>
      <PageHeader title="Settings" description="Organisation details and team." />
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
    </>
  )
}
