"use client"

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query"
import { Copy, KeyRound, MoreHorizontal, Send, UserMinus } from "lucide-react"
import { useState } from "react"
import { toast } from "sonner"

import { Badge } from "@/components/ui/badge"
import { Button } from "@/components/ui/button"
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card"
import {
  Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle,
} from "@/components/ui/dialog"
import {
  DropdownMenu, DropdownMenuContent, DropdownMenuItem, DropdownMenuTrigger,
} from "@/components/ui/dropdown-menu"
import { Input } from "@/components/ui/input"
import { Label } from "@/components/ui/label"
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/components/ui/select"
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui/table"
import { api, unwrap } from "@/lib/api/client"
import { getActiveOrg } from "@/lib/auth"
import { formatDateTime } from "@/lib/format"
import { orgKey } from "@/lib/org-query"
import { useMe } from "@/lib/session"

const RANK: Record<string, number> = { viewer: 0, member: 1, admin: 2, owner: 3 }
const ROLE_HELP: Record<string, string> = {
  owner: "Everything, including billing and other owners",
  admin: "Settings, team and all data",
  member: "Works on customers, invoices and replies",
  viewer: "Can only look",
}

type Shared = { title: string; description: string; link: string; message: string }

export function TeamSettings() {
  const qc = useQueryClient()
  const me = useMe()
  const myRole = me.data?.memberships.find((m) => m.org.id === getActiveOrg())?.role ?? "viewer"
  const canManage = RANK[myRole] >= RANK.admin
  const members = useQuery({ queryKey: orgKey("members"), queryFn: () => unwrap(api.GET("/org/members")) })
  const invites = useQuery({
    queryKey: orgKey("invites"), enabled: canManage, queryFn: () => unwrap(api.GET("/org/invites")),
  })
  const [email, setEmail] = useState("")
  const [role, setRole] = useState("member")
  const [shared, setShared] = useState<Shared | null>(null)
  const refresh = () => qc.invalidateQueries({ queryKey: ["org"] })

  const invite = useMutation({
    mutationFn: () => unwrap(api.POST("/org/invites", { body: { email, role } })),
    onSuccess: (r) => {
      setEmail("")
      refresh()
      setShared({
        title: "Invite link ready",
        description: `Send this link to ${r.invite.email}. They sign up (or sign in) with that email and join as ${r.invite.role}. It works once and expires in 7 days.`,
        link: r.link,
        message: `You're invited to join our team on Collect. Open this link and sign up with ${r.invite.email}: ${r.link}`,
      })
    },
    onError: (e) => toast.error(e.message),
  })
  const revoke = useMutation({
    mutationFn: (id: string) => unwrap(api.DELETE("/org/invites/{invite_id}", { params: { path: { invite_id: id } } })),
    onSuccess: () => { toast.success("Invite cancelled"); refresh() },
    onError: (e) => toast.error(e.message),
  })
  const changeRole = useMutation({
    mutationFn: (v: { id: string; role: string }) =>
      unwrap(api.PATCH("/org/members/{user_id}", { params: { path: { user_id: v.id } }, body: { role: v.role } })),
    onSuccess: () => { toast.success("Role changed"); refresh(); qc.invalidateQueries({ queryKey: ["me"] }) },
    onError: (e) => toast.error(e.message),
  })
  const remove = useMutation({
    mutationFn: (id: string) => unwrap(api.DELETE("/org/members/{user_id}", { params: { path: { user_id: id } } })),
    onSuccess: () => { toast.success("Removed from the team"); refresh() },
    onError: (e) => toast.error(e.message),
  })
  const resetLink = useMutation({
    mutationFn: (m: { id: string; email: string }) =>
      unwrap(api.POST("/org/members/{user_id}/reset-link", { params: { path: { user_id: m.id } } })),
    onSuccess: (r, m) => setShared({
      title: "Password reset link",
      description: `Send this privately to ${m.email}. It lets them set a new password, works once and expires ${formatDateTime(r.expires_at)}.`,
      link: r.link,
      message: `Open this link to set a new password for Collect: ${r.link}`,
    }),
    onError: (e) => toast.error(e.message),
  })

  // which roles I may hand out / whose row I may change
  const assignable = (["owner", "admin", "member", "viewer"] as const).filter((r) => RANK[r] <= RANK[myRole])
  const manageable = (targetRole: string) => canManage && (myRole === "owner" || targetRole !== "owner")

  return (
    <div className="grid gap-6">
      <Card>
        <CardHeader>
          <CardTitle>Team</CardTitle>
          <CardDescription>
            Owner: everything · Admin: settings, team and all data · Member: day-to-day work · Viewer: read only.
          </CardDescription>
        </CardHeader>
        <CardContent className="grid gap-4">
          <Table>
            <TableHeader>
              <TableRow><TableHead>Email</TableHead><TableHead>Role</TableHead><TableHead className="w-10" /></TableRow>
            </TableHeader>
            <TableBody>
              {members.data?.map((m) => {
                const isMe = m.user_id === me.data?.id
                const editable = manageable(m.role)
                return (
                  <TableRow key={m.user_id}>
                    <TableCell>
                      {m.email} {isMe && <Badge variant="outline" className="ml-1">You</Badge>}
                    </TableCell>
                    <TableCell>
                      {editable ? (
                        <Select value={m.role} onValueChange={(v) => changeRole.mutate({ id: m.user_id, role: v })}>
                          <SelectTrigger className="h-8 w-32 capitalize" aria-label={`Role of ${m.email}`}><SelectValue /></SelectTrigger>
                          <SelectContent>
                            {assignable.map((r) => <SelectItem key={r} value={r} className="capitalize">{r}</SelectItem>)}
                          </SelectContent>
                        </Select>
                      ) : (
                        <Badge variant="secondary" className="capitalize">{m.role}</Badge>
                      )}
                    </TableCell>
                    <TableCell className="text-right">
                      {editable && (
                        <DropdownMenu>
                          <DropdownMenuTrigger asChild>
                            <Button size="icon" variant="ghost" aria-label={`Actions for ${m.email}`}><MoreHorizontal /></Button>
                          </DropdownMenuTrigger>
                          <DropdownMenuContent align="end">
                            <DropdownMenuItem onClick={() => resetLink.mutate({ id: m.user_id, email: m.email })}>
                              <KeyRound /> Password reset link
                            </DropdownMenuItem>
                            {!isMe && (
                              <DropdownMenuItem
                                variant="destructive"
                                onClick={() => { if (confirm(`Remove ${m.email} from the team?`)) remove.mutate(m.user_id) }}
                              >
                                <UserMinus /> Remove from team
                              </DropdownMenuItem>
                            )}
                          </DropdownMenuContent>
                        </DropdownMenu>
                      )}
                    </TableCell>
                  </TableRow>
                )
              })}
            </TableBody>
          </Table>

          {canManage && (
            <form
              className="flex flex-wrap items-end gap-2 border-t pt-4"
              onSubmit={(e) => { e.preventDefault(); if (email) invite.mutate() }}
            >
              <div className="grid gap-1">
                <Label htmlFor="invite-email">Invite by email</Label>
                <Input id="invite-email" type="email" required className="w-64" value={email}
                  onChange={(e) => setEmail(e.target.value)} placeholder="colleague@business.in" />
              </div>
              <div className="grid gap-1">
                <Label>Role</Label>
                <Select value={role} onValueChange={setRole}>
                  <SelectTrigger className="w-32 capitalize"><SelectValue /></SelectTrigger>
                  <SelectContent>
                    {assignable.filter((r) => r !== "owner").map((r) => (
                      <SelectItem key={r} value={r} className="capitalize">{r}</SelectItem>
                    ))}
                  </SelectContent>
                </Select>
              </div>
              <Button type="submit" disabled={invite.isPending}><Send /> Create invite link</Button>
              <p className="w-full text-xs text-muted-foreground">{ROLE_HELP[role]}. You get a link to send on WhatsApp or email.</p>
            </form>
          )}
        </CardContent>
      </Card>

      {canManage && (invites.data?.length ?? 0) > 0 && (
        <Card>
          <CardHeader>
            <CardTitle>Pending invites</CardTitle>
            <CardDescription>Links not used yet. A new invite to the same email replaces the old link.</CardDescription>
          </CardHeader>
          <CardContent>
            <Table>
              <TableHeader>
                <TableRow><TableHead>Email</TableHead><TableHead>Role</TableHead><TableHead>Expires</TableHead><TableHead /></TableRow>
              </TableHeader>
              <TableBody>
                {invites.data?.map((i) => (
                  <TableRow key={i.id}>
                    <TableCell>{i.email}</TableCell>
                    <TableCell className="capitalize">{i.role}</TableCell>
                    <TableCell>{i.expired ? <Badge variant="outline">Expired</Badge> : formatDateTime(i.expires_at)}</TableCell>
                    <TableCell className="text-right">
                      <Button size="sm" variant="ghost" onClick={() => revoke.mutate(i.id)}>Cancel</Button>
                    </TableCell>
                  </TableRow>
                ))}
              </TableBody>
            </Table>
          </CardContent>
        </Card>
      )}

      <ChangePassword />

      <Dialog open={!!shared} onOpenChange={(o) => !o && setShared(null)}>
        <DialogContent>
          <DialogHeader>
            <DialogTitle>{shared?.title}</DialogTitle>
            <DialogDescription>{shared?.description}</DialogDescription>
          </DialogHeader>
          <Input readOnly value={shared?.link ?? ""} onFocus={(e) => e.target.select()} aria-label="Link" />
          <DialogFooter className="gap-2 sm:justify-start">
            <Button onClick={async () => {
              try { await navigator.clipboard.writeText(shared?.link ?? ""); toast.success("Link copied") }
              catch { toast.error("Couldn't copy. Select the link and copy it.") }
            }}><Copy /> Copy link</Button>
            <Button variant="outline" asChild>
              <a href={`https://wa.me/?text=${encodeURIComponent(shared?.message ?? "")}`} target="_blank" rel="noreferrer">
                Share on WhatsApp
              </a>
            </Button>
          </DialogFooter>
        </DialogContent>
      </Dialog>
    </div>
  )
}

function ChangePassword() {
  const [current, setCurrent] = useState("")
  const [next, setNext] = useState("")
  const save = useMutation({
    mutationFn: () => unwrap(api.POST("/auth/change-password", { body: { current_password: current, new_password: next } })),
    onSuccess: () => { setCurrent(""); setNext(""); toast.success("Password changed") },
    onError: (e) => toast.error(e.message),
  })
  return (
    <Card>
      <CardHeader>
        <CardTitle>Your password</CardTitle>
        <CardDescription>Forgot it? Ask an owner or admin for a reset link.</CardDescription>
      </CardHeader>
      <CardContent>
        <form className="flex flex-wrap items-end gap-2" onSubmit={(e) => { e.preventDefault(); save.mutate() }}>
          <div className="grid gap-1">
            <Label htmlFor="pw-current">Current password</Label>
            <Input id="pw-current" type="password" autoComplete="current-password" required className="w-56"
              value={current} onChange={(e) => setCurrent(e.target.value)} />
          </div>
          <div className="grid gap-1">
            <Label htmlFor="pw-new">New password</Label>
            <Input id="pw-new" type="password" autoComplete="new-password" required minLength={8} className="w-56"
              value={next} onChange={(e) => setNext(e.target.value)} />
          </div>
          <Button type="submit" variant="outline" disabled={save.isPending}>Change password</Button>
        </form>
      </CardContent>
    </Card>
  )
}
