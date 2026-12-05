"use client"

import { zodResolver } from "@hookform/resolvers/zod"
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query"
import { useEffect, useState } from "react"
import { useForm, useWatch } from "react-hook-form"
import { toast } from "sonner"
import { z } from "zod"

import { CustomerPicker } from "@/components/customer-picker"
import { CustomFieldsEditor, useCustomFields } from "@/components/custom-fields"
import { NotesPanel } from "@/components/notes-panel"
import { Button } from "@/components/ui/button"
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle } from "@/components/ui/dialog"
import { Form, FormControl, FormDescription, FormField, FormItem, FormLabel, FormMessage } from "@/components/ui/form"
import { Input } from "@/components/ui/input"
import { Label } from "@/components/ui/label"
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/components/ui/select"
import { Tabs, TabsContent, TabsList, TabsTrigger } from "@/components/ui/tabs"
import { api, type Schemas, unwrap } from "@/lib/api/client"
import { formatPaise, paiseToRupeesInput, rupeesToPaise } from "@/lib/format"
import { orgKey } from "@/lib/org-query"

const today = () => new Date().toISOString().slice(0, 10)
const plusDays = (iso: string, d: number) => {
  const [y, m, dd] = iso.split("-").map(Number)
  const t = new Date(Date.UTC(y, m - 1, dd + d))
  return t.toISOString().slice(0, 10)
}

const createSchema = z.object({
  customer_id: z.string().min(1, "Select a customer"),
  number: z.string().trim().min(1, "Required").max(100),
  issue_date: z.string().min(1, "Required"),
  due_date: z.string().min(1, "Required"),
  amount: z.string().refine((v) => (rupeesToPaise(v) ?? 0) > 0, "Enter the invoice total, e.g. 1,18,000.00"),
}).refine((v) => v.due_date >= v.issue_date, { path: ["due_date"], message: "Due date is before invoice date" })

export function NewInvoiceDialog({ open, onOpenChange }: { open: boolean; onOpenChange: (o: boolean) => void }) {
  const qc = useQueryClient()
  const [custName, setCustName] = useState("")
  const form = useForm<z.infer<typeof createSchema>>({
    resolver: zodResolver(createSchema),
    defaultValues: { customer_id: "", number: "", issue_date: today(), due_date: plusDays(today(), 30), amount: "" },
  })
  // reset when the dialog closes (no setState inside effects)
  const close = (o: boolean) => { if (!o) { form.reset(); setCustName("") } onOpenChange(o) }
  const amount = rupeesToPaise(useWatch({ control: form.control, name: "amount" }) ?? "")

  const save = useMutation({
    mutationFn: (v: z.infer<typeof createSchema>) => unwrap(api.POST("/invoices", { body: {
      customer_id: v.customer_id, number: v.number, issue_date: v.issue_date, due_date: v.due_date,
      amount_paise: rupeesToPaise(v.amount)!,
    } })),
    onSuccess: (i) => { toast.success(`Invoice ${i.number} added`); qc.invalidateQueries({ queryKey: ["org"] }); close(false) },
    onError: (e) => toast.error(e.message),
  })

  return (
    <Dialog open={open} onOpenChange={close}>
      <DialogContent className="sm:max-w-lg">
        <DialogHeader>
          <DialogTitle>Add invoice</DialogTitle>
          <DialogDescription>Enter the total exactly as on the invoice (including GST and round-off).</DialogDescription>
        </DialogHeader>
        <Form {...form}>
          <form onSubmit={form.handleSubmit((v) => save.mutate(v))} className="grid gap-4">
            <FormField control={form.control} name="customer_id" render={({ field }) => (
              <FormItem><FormLabel>Customer</FormLabel>
                <CustomerPicker value={field.value} label={custName} onChange={(id, n) => { field.onChange(id); setCustName(n) }} />
                <FormMessage /></FormItem>
            )} />
            <div className="grid gap-4 sm:grid-cols-2">
              <FormField control={form.control} name="number" render={({ field }) => (
                <FormItem><FormLabel>Invoice number</FormLabel>
                  <FormControl><Input placeholder="SD/2026/0412" {...field} /></FormControl><FormMessage /></FormItem>
              )} />
              <FormField control={form.control} name="amount" render={({ field }) => (
                <FormItem><FormLabel>Invoice total (₹)</FormLabel>
                  <FormControl><Input inputMode="decimal" placeholder="1,18,000.00" {...field} /></FormControl>
                  <FormDescription>{amount ? formatPaise(amount) : " "}</FormDescription><FormMessage /></FormItem>
              )} />
              <FormField control={form.control} name="issue_date" render={({ field }) => (
                <FormItem><FormLabel>Invoice date</FormLabel>
                  <FormControl><Input type="date" {...field} /></FormControl><FormMessage /></FormItem>
              )} />
              <FormField control={form.control} name="due_date" render={({ field }) => (
                <FormItem><FormLabel>Due date</FormLabel>
                  <FormControl><Input type="date" {...field} /></FormControl><FormMessage /></FormItem>
              )} />
            </div>
            <DialogFooter>
              <Button type="button" variant="outline" onClick={() => close(false)}>Cancel</Button>
              <Button type="submit" disabled={save.isPending}>Add invoice</Button>
            </DialogFooter>
          </form>
        </Form>
      </DialogContent>
    </Dialog>
  )
}

const editSchema = z.object({
  due_date: z.string().min(1),
  paused_until: z.string(),
  status: z.enum(["keep", "pending", "disputed", "written_off"]),
  payment_link_url: z.string().trim().refine((v) => !v || /^https?:\/\//.test(v), "Must start with https://"),
  assigned_to: z.string(),
})
const UNASSIGNED = "__none__"

function PaymentForm({ invoice, onDone }: { invoice: Schemas["InvoiceOut"]; onDone: () => void }) {
  const qc = useQueryClient()
  const [amount, setAmount] = useState("")
  const [ref, setRef] = useState("")
  const [on, setOn] = useState(today())
  const paise = rupeesToPaise(amount)
  const m = useMutation({
    mutationFn: () => unwrap(api.POST("/invoices/{invoice_id}/payments", {
      params: { path: { invoice_id: invoice.id } }, body: { amount_paise: paise!, reference: ref || null, paid_on: on } })),
    onSuccess: (p) => {
      toast.success(p.excess_paise ? `Payment recorded (${formatPaise(p.excess_paise)} extra noted)` : "Payment recorded")
      qc.invalidateQueries({ queryKey: ["org"] }); onDone()
    },
    onError: (e) => toast.error(e.message),
  })
  return (
    <div className="grid gap-3">
      <div className="grid gap-3 sm:grid-cols-3">
        <div className="grid gap-1"><Label>Amount (₹)</Label><Input inputMode="decimal" value={amount} placeholder={paiseToRupeesInput(invoice.outstanding_paise)} onChange={(e) => setAmount(e.target.value)} /></div>
        <div className="grid gap-1"><Label>Received on</Label><Input type="date" value={on} onChange={(e) => setOn(e.target.value)} /></div>
        <div className="grid gap-1"><Label>UTR / cheque no.</Label><Input value={ref} onChange={(e) => setRef(e.target.value)} /></div>
      </div>
      <div className="flex items-center gap-2">
        <Button size="sm" disabled={!paise || m.isPending} onClick={() => m.mutate()}>Record payment</Button>
        <Button size="sm" variant="ghost" onClick={() => setAmount(paiseToRupeesInput(invoice.outstanding_paise))}>Full amount</Button>
        <span className="text-xs text-muted-foreground">{paise ? formatPaise(paise) : ""}</span>
      </div>
    </div>
  )
}

export function EditInvoiceDialog({ invoice, onOpenChange }: {
  invoice: Schemas["InvoiceOut"] | null; onOpenChange: (o: boolean) => void
}) {
  const qc = useQueryClient()
  const fields = useCustomFields("invoice")
  const members = useQuery({ queryKey: orgKey("members"), queryFn: () => unwrap(api.GET("/org/members")), staleTime: 60_000 })
  const form = useForm<z.infer<typeof editSchema>>({ resolver: zodResolver(editSchema) })
  useEffect(() => {
    if (invoice) form.reset({ due_date: invoice.due_date, paused_until: invoice.paused_until ?? "", status: "keep",
      payment_link_url: invoice.payment_link_url ?? "", assigned_to: invoice.assigned_to ?? UNASSIGNED })
  }, [invoice, form])

  const save = useMutation({
    mutationFn: (v: z.infer<typeof editSchema>) => unwrap(api.PATCH("/invoices/{invoice_id}", {
      params: { path: { invoice_id: invoice!.id } },
      body: { due_date: v.due_date, paused_until: v.paused_until || null, payment_link_url: v.payment_link_url || null,
        assigned_to: v.assigned_to === UNASSIGNED ? null : v.assigned_to,
        ...(v.status !== "keep" ? { status: v.status } : {}) },
    })),
    onSuccess: () => { toast.success("Invoice updated"); qc.invalidateQueries({ queryKey: ["org"] }); onOpenChange(false) },
    onError: (e) => toast.error(e.message),
  })
  const saveCustom = useMutation({
    mutationFn: (custom: Record<string, string | null>) => unwrap(api.PATCH("/invoices/{invoice_id}", {
      params: { path: { invoice_id: invoice!.id } }, body: { custom } })),
    onSuccess: () => { toast.success("Fields saved"); qc.invalidateQueries({ queryKey: ["org"] }); onOpenChange(false) },
    onError: (e) => toast.error(e.message),
  })

  return (
    <Dialog open={!!invoice} onOpenChange={onOpenChange}>
      <DialogContent className="sm:max-w-2xl">
        <DialogHeader>
          <DialogTitle>Invoice {invoice?.number}</DialogTitle>
          <DialogDescription>
            {invoice && `${invoice.customer_name} · ${formatPaise(invoice.outstanding_paise)} outstanding of ${formatPaise(invoice.amount_paise)}`}
          </DialogDescription>
        </DialogHeader>
        <Tabs defaultValue="details">
          <TabsList>
            <TabsTrigger value="details">Details</TabsTrigger>
            <TabsTrigger value="payment">Payment</TabsTrigger>
            <TabsTrigger value="fields">Fields</TabsTrigger>
            <TabsTrigger value="remarks">Remarks</TabsTrigger>
          </TabsList>
          <TabsContent value="details">
            <Form {...form}>
              <form onSubmit={form.handleSubmit((v) => save.mutate(v))} className="grid gap-4">
                <div className="grid gap-4 sm:grid-cols-2">
                  <FormField control={form.control} name="due_date" render={({ field }) => (
                    <FormItem><FormLabel>Due date</FormLabel><FormControl><Input type="date" {...field} /></FormControl></FormItem>
                  )} />
                  <FormField control={form.control} name="paused_until" render={({ field }) => (
                    <FormItem><FormLabel>Pause reminders until</FormLabel>
                      <FormControl><Input type="date" {...field} /></FormControl>
                      <FormDescription>Empty = reminders run.</FormDescription></FormItem>
                  )} />
                  <FormField control={form.control} name="status" render={({ field }) => (
                    <FormItem><FormLabel>Status</FormLabel>
                      <Select value={field.value} onValueChange={field.onChange}>
                        <FormControl><SelectTrigger className="w-full"><SelectValue /></SelectTrigger></FormControl>
                        <SelectContent>
                          <SelectItem value="keep">Keep ({invoice?.status.replace("_", " ")})</SelectItem>
                          <SelectItem value="disputed">Mark disputed</SelectItem>
                          <SelectItem value="written_off">Write off</SelectItem>
                          <SelectItem value="pending">Reopen</SelectItem>
                        </SelectContent>
                      </Select></FormItem>
                  )} />
                  <FormField control={form.control} name="assigned_to" render={({ field }) => (
                    <FormItem><FormLabel>Assigned to</FormLabel>
                      <Select value={field.value} onValueChange={field.onChange}>
                        <FormControl><SelectTrigger className="w-full"><SelectValue /></SelectTrigger></FormControl>
                        <SelectContent>
                          <SelectItem value={UNASSIGNED}>Nobody</SelectItem>
                          {members.data?.map((m) => <SelectItem key={m.user_id} value={m.user_id}>{m.email}</SelectItem>)}
                        </SelectContent>
                      </Select></FormItem>
                  )} />
                </div>
                <FormField control={form.control} name="payment_link_url" render={({ field }) => (
                  <FormItem><FormLabel>Payment link</FormLabel>
                    <FormControl><Input placeholder="https://… (Zoho invoice link, UPI link)" {...field} /></FormControl>
                    <FormDescription>Sent in reminders as {"{{payment_link}}"}.</FormDescription><FormMessage /></FormItem>
                )} />
                <DialogFooter>
                  <Button type="button" variant="outline" onClick={() => onOpenChange(false)}>Cancel</Button>
                  <Button type="submit" disabled={save.isPending}>Save</Button>
                </DialogFooter>
              </form>
            </Form>
          </TabsContent>
          <TabsContent value="payment">{invoice && <PaymentForm invoice={invoice} onDone={() => onOpenChange(false)} />}</TabsContent>
          <TabsContent value="fields">
            {invoice && fields.data && <CustomFieldsEditor key={invoice.id} fields={fields.data} values={invoice.custom ?? {}}
              onSave={(c) => saveCustom.mutate(c)} saving={saveCustom.isPending} />}
          </TabsContent>
          <TabsContent value="remarks">{invoice && <NotesPanel customerId={invoice.customer_id} invoiceId={invoice.id} />}</TabsContent>
        </Tabs>
      </DialogContent>
    </Dialog>
  )
}
