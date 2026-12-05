"use client"

import { Suspense } from "react"

import { AppSidebar } from "@/components/app-sidebar"
import { Separator } from "@/components/ui/separator"
import { SidebarInset, SidebarProvider, SidebarTrigger } from "@/components/ui/sidebar"
import { Skeleton } from "@/components/ui/skeleton"
import { useRequireOrg } from "@/lib/session"

export default function AppLayout({ children }: { children: React.ReactNode }) {
  const { me, active, memberships, ready } = useRequireOrg()

  if (!ready || !active || !me.data) {
    return (
      <div className="flex min-h-svh">
        <Skeleton className="h-svh w-64 rounded-none" />
        <div className="flex-1 space-y-4 p-8">
          <Skeleton className="h-8 w-48" />
          <Skeleton className="h-32 w-full" />
        </div>
      </div>
    )
  }

  return (
    <SidebarProvider>
      <Suspense><AppSidebar email={me.data.email} active={active} memberships={memberships} /></Suspense>
      <SidebarInset className="min-w-0">
        <header className="flex h-14 shrink-0 items-center gap-2 border-b px-4">
          <SidebarTrigger className="-ml-1" />
          <Separator orientation="vertical" className="mr-2 h-4" />
          <span className="text-sm text-muted-foreground">{active.org.name}</span>
        </header>
        <div className="min-w-0 flex-1 p-4 md:p-8">{children}</div>
      </SidebarInset>
    </SidebarProvider>
  )
}
