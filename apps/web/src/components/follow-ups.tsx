"use client"

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query"
import { CalendarClock, Check, Plus, RotateCcw, Trash2 } from "lucide-react"
import Link from "next/link"
import { useState } from "react"
import { toast } from "sonner"

import { CustomerPicker } from "@/components/customer-picker"
import { Badge } from "@/components/ui/badge"
import { Button } from "@/components/ui/button"
import {
  Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle,
} from "@/components/ui/dialog"
import { Input } from "@/components/ui/input"
import { Label } from "@/components/ui/label"
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/components/ui/select"
import { api, type Schemas, unwrap } from "@/lib/api/client"
import { formatDate, formatDateTime } from "@/lib/format"
import { orgKey } from "@/lib/org-query"
import { useMe } from "@/lib/session"
import { cn } from "@/lib/utils"

export type FollowUp = Schemas["FollowUpOut"]

/** yyyy-mm-dd in the browser's local time (India for our users). */
export function isoDay(offsetDays = 0): string {
  const d = new Date()
  d.setDate(d.getDate() + offsetDays)
  return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-${String(d.getDate()).padStart(2, "0")}`
}

function useInvalidate() {
  const qc = useQueryClient()
  return () => qc.invalidateQueries({ queryKey: ["org"] })
}

export function useMembers() {
  return useQuery({ queryKey: orgKey("members"), queryFn: () => unwrap(api.GET("/org/members")) })
}

const BUCKET_STYLE: Record<string, string> = {
  overdue: "text-red-600",
  today: "text-amber-600",
  upcoming: "text-muted-foreground",
  done: "text-muted-foreground",
}

export function FollowUpRow({ f, showCustomer = true, canEdit }: { f: FollowUp; showCustomer?: boolean; canEdit: boolean }) {
  const invalidate = useInvalidate()
  const [doneOpen, setDoneOpen] = useState(false)
  const [note, setNote] = useState("")
  const patch = useMutation({
    mutationFn: (body: Schemas["FollowUpPatch"]) =>
      unwrap(api.PATCH("/follow-ups/{follow_up_id}", { params: { path: { follow_up_id: f.id } }, body })),
    onSuccess: () => invalidate(),
    onError: (e) => toast.error(e.message),
  })
  const del = useMutation({
    mutationFn: () => unwrap(api.DELETE("/follow-ups/{follow_up_id}", { params: { path: { follow_up_id: f.id } } })),
    onSuccess: () => { toast.success("Follow-up deleted"); invalidate() },
    onError: (e) => toast.error(e.message),
  })
  const done = f.bucket === "done"

  return (
    <li className="flex items-start gap-3 py-3">
      {canEdit && (
        <Button
          size="icon" variant="outline" className={cn("mt-0.5 size-6 shrink-0 rounded-full", done && "bg-primary text-primary-foreground")}
          aria-label={done ? `Reopen ${f.title}` : `Mark ${f.title} done`}
          onClick={() => (done ? patch.mutate({ done: false }) : setDoneOpen(true))}
        >
          {done ? <RotateCcw className="size-3" /> : <Check className="size-3 opacity-40" />}
        </Button>
      )}
      <div className="min-w-0 flex-1">
        <div className={cn("text-sm font-medium", done && "text-muted-foreground line-through")}>{f.title}</div>
        <div className="mt-0.5 flex flex-wrap items-center gap-x-3 gap-y-1 text-xs text-muted-foreground">
          {showCustomer && <Link className="underline-offset-2 hover:underline" href={`/customers/${f.customer_id}`}>{f.customer_name}</Link>}
          {f.invoice_number && <Badge variant="outline" className="text-[10px]">{f.invoice_number}</Badge>}
          <span className={cn("inline-flex items-center gap-1", BUCKET_STYLE[f.bucket])}>
            <CalendarClock className="size-3" />
            {done ? `Done ${formatDateTime(f.done_at)}` : f.bucket === "today" ? "Today" : formatDate(f.due_date)}
          </span>
          <span>{f.assignee_email ?? "Unassigned"}</span>
        </div>
        {f.done_note && <p className="mt-1 text-xs">{f.done_note}</p>}
      </div>
      {canEdit && !done && (
        <div className="flex shrink-0 items-center gap-1">
          <Input
            type="date" className="h-8 w-36 text-xs" aria-label={`Due date of ${f.title}`} value={f.due_date}
            onChange={(e) => e.target.value && patch.mutate({ due_date: e.target.value })}
          />
          <Button size="sm" variant="ghost" className="h-8 px-2 text-xs" onClick={() => patch.mutate({ due_date: isoDay(1) })}>
            Tomorrow
          </Button>
        </div>
      )}
      {canEdit && (
        <Button size="icon" variant="ghost" className="size-8 shrink-0" aria-label={`Delete ${f.title}`}
          onClick={() => { if (confirm("Delete this follow-up?")) del.mutate() }}>
          <Trash2 className="size-4" />
        </Button>
      )}

      <Dialog open={doneOpen} onOpenChange={setDoneOpen}>
        <DialogContent>
          <DialogHeader>
            <DialogTitle>Mark as done</DialogTitle>
            <DialogDescription>{f.title} · {f.customer_name}. A remark is added to the customer&apos;s timeline.</DialogDescription>
          </DialogHeader>
          <div className="grid gap-1">
            <Label htmlFor={`done-note-${f.id}`}>What happened? (optional)</Label>
            <Input id={`done-note-${f.id}`} value={note} onChange={(e) => setNote(e.target.value)}
              placeholder="Spoke to accountant, cheque on 15th" />
          </div>
          <DialogFooter>
            <Button onClick={() => { patch.mutate({ done: true, done_note: note || null }); setDoneOpen(false); setNote("") }}>
              Done
            </Button>
          </DialogFooter>
        </DialogContent>
      </Dialog>
    </li>
  )
}

export function AddFollowUpButton({ customerId, customerName, invoiceId, size = "default" }: {
  customerId?: string; customerName?: string; invoiceId?: string; size?: "default" | "sm"
}) {
  const invalidate = useInvalidate()
  const me = useMe()
  const members = useMembers()
  const [open, setOpen] = useState(false)
  const [cust, setCust] = useState<{ id?: string; name?: string }>({ id: customerId, name: customerName })
  const [title, setTitle] = useState("")
  const [due, setDue] = useState(isoDay(1))
  const [assignee, setAssignee] = useState<string>("")
  const create = useMutation({
    mutationFn: () => unwrap(api.POST("/follow-ups", { body: {
      customer_id: cust.id ?? null, invoice_id: invoiceId ?? null, title, due_date: due,
      assigned_to: assignee || me.data?.id || null,
    } })),
    onSuccess: () => {
      toast.success("Follow-up added")
      setOpen(false); setTitle(""); setDue(isoDay(1)); setAssignee("")
      if (!customerId) setCust({})
      invalidate()
    },
    onError: (e) => toast.error(e.message),
  })

  return (
    <>
      <Button size={size} onClick={() => setOpen(true)}><Plus /> Add follow-up</Button>
      <Dialog open={open} onOpenChange={setOpen}>
        <DialogContent>
          <DialogHeader>
            <DialogTitle>New follow-up</DialogTitle>
            <DialogDescription>A dated to-do for you or a teammate, like a call, a visit or collecting a cheque.</DialogDescription>
          </DialogHeader>
          <form className="grid gap-3" onSubmit={(e) => { e.preventDefault(); if (cust.id || invoiceId) create.mutate(); else toast.error("Pick a customer") }}>
            {!customerId && (
              <div className="grid gap-1">
                <Label>Customer</Label>
                <CustomerPicker value={cust.id} label={cust.name} onChange={(id, name) => setCust({ id, name })} />
              </div>
            )}
            <div className="grid gap-1">
              <Label htmlFor="fu-title">What to do</Label>
              <Input id="fu-title" required maxLength={300} value={title} onChange={(e) => setTitle(e.target.value)}
                placeholder="Call accountant about INV-104" autoFocus />
            </div>
            <div className="grid grid-cols-2 gap-3">
              <div className="grid gap-1">
                <Label htmlFor="fu-due">When</Label>
                <Input id="fu-due" type="date" required value={due} onChange={(e) => setDue(e.target.value)} />
                <div className="flex gap-1">
                  {[["Today", 0], ["Tomorrow", 1], ["Next week", 7]].map(([l, d]) => (
                    <Button key={l} type="button" size="sm" variant="ghost" className="h-6 px-2 text-xs"
                      onClick={() => setDue(isoDay(d as number))}>{l}</Button>
                  ))}
                </div>
              </div>
              <div className="grid content-start gap-1">
                <Label>Who</Label>
                <Select value={assignee || me.data?.id || ""} onValueChange={setAssignee}>
                  <SelectTrigger><SelectValue placeholder="Me" /></SelectTrigger>
                  <SelectContent>
                    {members.data?.filter((m) => m.role !== "viewer").map((m) => (
                      <SelectItem key={m.user_id} value={m.user_id}>{m.user_id === me.data?.id ? `Me (${m.email})` : m.email}</SelectItem>
                    ))}
                  </SelectContent>
                </Select>
              </div>
            </div>
            <DialogFooter><Button type="submit" disabled={create.isPending}>Add follow-up</Button></DialogFooter>
          </form>
        </DialogContent>
      </Dialog>
    </>
  )
}

/** Open follow-ups for one customer (customer page). */
export function FollowUpsPanel({ customerId, customerName, canEdit }: { customerId: string; customerName?: string; canEdit: boolean }) {
  const list = useQuery({
    queryKey: orgKey("follow-ups", "customer", customerId),
    queryFn: () => unwrap(api.GET("/follow-ups", { params: { query: { customer_id: customerId, status: "open" } } })),
  })
  return (
    <div className="grid gap-2">
      {list.data?.length === 0 && <p className="text-sm text-muted-foreground">No open follow-ups.</p>}
      <ul className="divide-y">
        {list.data?.map((f) => <FollowUpRow key={f.id} f={f} showCustomer={false} canEdit={canEdit} />)}
      </ul>
      {canEdit && <div><AddFollowUpButton customerId={customerId} customerName={customerName} size="sm" /></div>}
    </div>
  )
}
