"use client"

import { useRouter } from "next/navigation"
import { useEffect } from "react"

import { CreateOrgForm } from "@/components/create-org-form"
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card"
import { ApiError } from "@/lib/api/client"
import { useMe } from "@/lib/session"

export default function OnboardingPage() {
  const router = useRouter()
  const me = useMe()
  useEffect(() => {
    if (me.error instanceof ApiError && me.error.status === 401) router.replace("/login")
  }, [me.error, router])

  return (
    <main className="flex min-h-svh items-center justify-center bg-muted/40 p-6">
      <Card className="w-full max-w-md">
        <CardHeader>
          <CardTitle>Set up your business</CardTitle>
          <CardDescription>
            Each organisation has its own customers, invoices and settings. Data is never shared
            between organisations.
          </CardDescription>
        </CardHeader>
        <CardContent>
          <CreateOrgForm onCreated={() => router.replace("/dashboard")} />
        </CardContent>
      </Card>
    </main>
  )
}
