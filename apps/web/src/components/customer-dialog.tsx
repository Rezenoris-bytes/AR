"use client"

import { zodResolver } from "@hookform/resolvers/zod"
import { useMutation, useQueryClient } from "@tanstack/react-query"
import { useEffect } from "react"
import { useForm } from "react-hook-form"
import { toast } from "sonner"
import { z } from "zod"

import { Button } from "@/components/ui/button"
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle } from "@/components/ui/dialog"
import { Form, FormControl, FormDescription, FormField, FormItem, FormLabel, FormMessage } from "@/components/ui/form"
import { Input } from "@/components/ui/input"
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/components/ui/select"
import { Switch } from "@/components/ui/switch"
import { api, type Schemas, unwrap } from "@/lib/api/client"

export const LANGUAGES = [
  ["en", "English"], ["hi", "Hindi"], ["mr", "Marathi"], ["gu", "Gujarati"], ["ta", "Tamil"],
  ["te", "Telugu"], ["kn", "Kannada"], ["bn", "Bengali"], ["ml", "Malayalam"],
] as const

const schema = z.object({
  name: z.string().trim().min(1, "Required").max(300),
  phone_e164: z.string().trim().refine(
    (v) => v === "" || /^(\+?91[\s-]?)?0?[6-9]\d{4}[\s-]?\d{5}$/.test(v) || /^\+\d{8,15}$/.test(v.replace(/[\s-]/g, "")),
    "Enter a valid Indian mobile, e.g. 98765 43210"),
  email: z.union([z.literal(""), z.email("Invalid email")]),
  gstin: z.string().trim().toUpperCase().refine((v) => v === "" || v.length === 15, "GSTIN has 15 characters"),
  language: z.string(),
  whatsapp_opt_in: z.boolean(),
  call_opt_in: z.boolean(),
})
type Values = z.infer<typeof schema>

const empty: Values = { name: "", phone_e164: "", email: "", gstin: "", language: "en", whatsapp_opt_in: false, call_opt_in: false }

export function CustomerDialog({ open, onOpenChange, customer }: {
  open: boolean; onOpenChange: (o: boolean) => void; customer?: Schemas["CustomerOut"] | null
}) {
  const qc = useQueryClient()
  const form = useForm<Values>({ resolver: zodResolver(schema), defaultValues: empty })

  useEffect(() => {
    if (open) form.reset(customer ? {
      name: customer.name, phone_e164: customer.phone_e164 ?? "", email: customer.email ?? "",
      gstin: customer.gstin ?? "", language: customer.language, whatsapp_opt_in: customer.whatsapp_opt_in,
      call_opt_in: customer.call_opt_in,
    } : empty)
  }, [open, customer, form])

  const save = useMutation({
    mutationFn: (v: Values) => {
      const body = { ...v, phone_e164: v.phone_e164 || null, email: v.email || null, gstin: v.gstin || null }
      return customer
        ? unwrap(api.PATCH("/customers/{customer_id}", { params: { path: { customer_id: customer.id } }, body }))
        : unwrap(api.POST("/customers", { body: { ...body, opt_in_source: v.whatsapp_opt_in ? "manual" : null } }))
    },
    onSuccess: (c) => {
      toast.success(customer ? "Customer updated" : `${c.name} added`)
      qc.invalidateQueries({ queryKey: ["org"] })
      onOpenChange(false)
    },
    onError: (e) => toast.error(e.message),
  })

  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent className="sm:max-w-lg">
        <DialogHeader>
          <DialogTitle>{customer ? "Edit customer" : "Add customer"}</DialogTitle>
          <DialogDescription>Who owes you money. WhatsApp reminders are sent only after they opt in.</DialogDescription>
        </DialogHeader>
        <Form {...form}>
          <form onSubmit={form.handleSubmit((v) => save.mutate(v))} className="grid gap-4">
            <FormField control={form.control} name="name" render={({ field }) => (
              <FormItem><FormLabel>Business / party name</FormLabel>
                <FormControl><Input placeholder="Gupta Traders" {...field} /></FormControl><FormMessage /></FormItem>
            )} />
            <div className="grid gap-4 sm:grid-cols-2">
              <FormField control={form.control} name="phone_e164" render={({ field }) => (
                <FormItem><FormLabel>WhatsApp mobile</FormLabel>
                  <FormControl><Input placeholder="98765 43210" inputMode="tel" {...field} /></FormControl><FormMessage /></FormItem>
              )} />
              <FormField control={form.control} name="email" render={({ field }) => (
                <FormItem><FormLabel>Email</FormLabel>
                  <FormControl><Input type="email" placeholder="accounts@gupta.in" {...field} /></FormControl><FormMessage /></FormItem>
              )} />
              <FormField control={form.control} name="gstin" render={({ field }) => (
                <FormItem><FormLabel>GSTIN</FormLabel>
                  <FormControl><Input placeholder="27AAAPL1234C1ZV" {...field} /></FormControl><FormMessage /></FormItem>
              )} />
              <FormField control={form.control} name="language" render={({ field }) => (
                <FormItem><FormLabel>Reminder language</FormLabel>
                  <Select value={field.value} onValueChange={field.onChange}>
                    <FormControl><SelectTrigger className="w-full"><SelectValue /></SelectTrigger></FormControl>
                    <SelectContent>{LANGUAGES.map(([v, l]) => <SelectItem key={v} value={v}>{l}</SelectItem>)}</SelectContent>
                  </Select><FormMessage /></FormItem>
              )} />
            </div>
            <FormField control={form.control} name="whatsapp_opt_in" render={({ field }) => (
              <FormItem className="flex items-center justify-between rounded-lg border p-3">
                <div><FormLabel>WhatsApp opt-in</FormLabel>
                  <FormDescription>Customer agreed to receive payment reminders on WhatsApp.</FormDescription></div>
                <FormControl><Switch checked={field.value} onCheckedChange={field.onChange} /></FormControl>
              </FormItem>
            )} />
            <DialogFooter>
              <Button type="button" variant="outline" onClick={() => onOpenChange(false)}>Cancel</Button>
              <Button type="submit" disabled={save.isPending}>{customer ? "Save" : "Add customer"}</Button>
            </DialogFooter>
          </form>
        </Form>
      </DialogContent>
    </Dialog>
  )
}
