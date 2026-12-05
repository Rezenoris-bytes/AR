"use client"

import { zodResolver } from "@hookform/resolvers/zod"
import { useQueryClient } from "@tanstack/react-query"
import { IndianRupee } from "lucide-react"
import { useRouter, useSearchParams } from "next/navigation"
import { Suspense, useState } from "react"
import { useForm } from "react-hook-form"
import { toast } from "sonner"
import { z } from "zod"

import { Button } from "@/components/ui/button"
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card"
import { Form, FormControl, FormField, FormItem, FormLabel, FormMessage } from "@/components/ui/form"
import { Input } from "@/components/ui/input"
import { authMode, safeNext, signIn, signUp } from "@/lib/auth"

const schema = z.object({
  email: z.email("Enter a valid email"),
  password: authMode !== "dev" ? z.string().min(8, "At least 8 characters") : z.string().optional(),
})

export default function LoginPage() {
  return <Suspense><LoginInner /></Suspense>
}

function LoginInner() {
  const router = useRouter()
  const params = useSearchParams()
  const next = safeNext(params.get("next"))
  const qc = useQueryClient()
  const [mode, setMode] = useState<"signin" | "signup">(params.get("mode") === "signup" ? "signup" : "signin")
  const form = useForm<z.infer<typeof schema>>({
    resolver: zodResolver(schema),
    defaultValues: { email: params.get("email") ?? "", password: "" },
  })

  async function onSubmit(v: z.infer<typeof schema>) {
    try {
      if (mode === "signup") {
        const { needsConfirm } = await signUp(v.email, v.password ?? "")
        if (needsConfirm) return toast.success("Check your email to confirm your account.")
      } else {
        await signIn(v.email, v.password)
      }
      qc.clear()
      router.replace(next)
    } catch (e) {
      toast.error((e as Error).message)
    }
  }

  return (
    <main className="flex min-h-svh items-center justify-center bg-muted/40 p-6">
      <Card className="w-full max-w-sm">
        <CardHeader className="text-center">
          <div className="mx-auto mb-2 flex size-10 items-center justify-center rounded-lg bg-primary text-primary-foreground">
            <IndianRupee className="size-5" />
          </div>
          <CardTitle>{mode === "signin" ? "Sign in to Collect" : "Create your account"}</CardTitle>
          <CardDescription>
            {authMode === "dev"
              ? "Dev mode: any email works, no password needed."
              : "Your AI agent for collecting receivables."}
          </CardDescription>
        </CardHeader>
        <CardContent>
          <Form {...form}>
            <form onSubmit={form.handleSubmit(onSubmit)} className="space-y-4">
              <FormField control={form.control} name="email" render={({ field }) => (
                <FormItem>
                  <FormLabel>Email</FormLabel>
                  <FormControl><Input type="email" placeholder="you@business.in" {...field} /></FormControl>
                  <FormMessage />
                </FormItem>
              )} />
              {authMode !== "dev" && (
                <FormField control={form.control} name="password" render={({ field }) => (
                  <FormItem>
                    <FormLabel>Password</FormLabel>
                    <FormControl><Input type="password" autoComplete={mode === "signup" ? "new-password" : "current-password"} {...field} /></FormControl>
                    <FormMessage />
                  </FormItem>
                )} />
              )}
              <Button type="submit" className="w-full" disabled={form.formState.isSubmitting}>
                {mode === "signin" ? "Sign in" : "Sign up"}
              </Button>
            </form>
          </Form>
          {authMode !== "dev" && (
            <p className="mt-4 text-center text-sm text-muted-foreground">
              {mode === "signin" ? "New here? " : "Have an account? "}
              <button className="underline" onClick={() => setMode(mode === "signin" ? "signup" : "signin")}>
                {mode === "signin" ? "Create an account" : "Sign in"}
              </button>
            </p>
          )}
          {authMode === "password" && mode === "signin" && (
            <p className="mt-2 text-center text-xs text-muted-foreground">
              Forgot your password? Ask your organisation&apos;s owner or admin for a reset link.
            </p>
          )}
        </CardContent>
      </Card>
    </main>
  )
}
