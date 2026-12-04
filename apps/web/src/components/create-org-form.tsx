"use client"

import { zodResolver } from "@hookform/resolvers/zod"
import { useQueryClient } from "@tanstack/react-query"
import { useForm } from "react-hook-form"
import { toast } from "sonner"
import { z } from "zod"

import { Button } from "@/components/ui/button"
import { Form, FormControl, FormDescription, FormField, FormItem, FormLabel, FormMessage } from "@/components/ui/form"
import { Input } from "@/components/ui/input"
import { api, unwrap } from "@/lib/api/client"
import { setActiveOrg } from "@/lib/auth"

const schema = z.object({ name: z.string().trim().min(2, "At least 2 characters").max(200) })

export function CreateOrgForm({ onCreated }: { onCreated?: (id: string) => void }) {
  const qc = useQueryClient()
  const form = useForm<z.infer<typeof schema>>({ resolver: zodResolver(schema), defaultValues: { name: "" } })

  async function onSubmit(v: z.infer<typeof schema>) {
    try {
      const org = await unwrap(api.POST("/orgs", { body: v }))
      setActiveOrg(org.id)
      await qc.invalidateQueries()
      toast.success(`${org.name} created`)
      onCreated?.(org.id)
    } catch (e) {
      toast.error((e as Error).message)
    }
  }

  return (
    <Form {...form}>
      <form onSubmit={form.handleSubmit(onSubmit)} className="space-y-4">
        <FormField control={form.control} name="name" render={({ field }) => (
          <FormItem>
            <FormLabel>Business name</FormLabel>
            <FormControl><Input placeholder="Sharma Distributors" autoFocus {...field} /></FormControl>
            <FormDescription>The name your customers see in reminders.</FormDescription>
            <FormMessage />
          </FormItem>
        )} />
        <Button type="submit" className="w-full" disabled={form.formState.isSubmitting}>
          Create organisation
        </Button>
      </form>
    </Form>
  )
}
