"use client"

import { useQuery, useQueryClient } from "@tanstack/react-query"
import {
  Building2, CalendarClock, Check, ChevronsUpDown, FileText, Inbox, IndianRupee, LayoutDashboard, LogOut, Plus,
  Settings, Table2, Upload, Users,
} from "lucide-react"
import Link from "next/link"
import { usePathname, useRouter, useSearchParams } from "next/navigation"
import { useState } from "react"

import { CreateOrgForm } from "@/components/create-org-form"
import { Dialog, DialogContent, DialogDescription, DialogHeader, DialogTitle } from "@/components/ui/dialog"
import {
  DropdownMenu, DropdownMenuContent, DropdownMenuItem, DropdownMenuLabel, DropdownMenuSeparator,
  DropdownMenuTrigger,
} from "@/components/ui/dropdown-menu"
import {
  Sidebar, SidebarContent, SidebarFooter, SidebarGroup, SidebarGroupLabel, SidebarHeader, SidebarMenu,
  SidebarMenuBadge, SidebarMenuButton, SidebarMenuItem, SidebarRail,
} from "@/components/ui/sidebar"
import { api, type Schemas, unwrap } from "@/lib/api/client"
import { orgKey } from "@/lib/org-query"
import { setActiveOrg, signOut } from "@/lib/auth"

const NAV = [
  { href: "/dashboard", label: "Dashboard", icon: LayoutDashboard },
  { href: "/customers", label: "Customers", icon: Users },
  { href: "/invoices", label: "Invoices", icon: FileText },
  { href: "/follow-ups", label: "Follow-ups", icon: CalendarClock },
  { href: "/inbox", label: "Human inbox", icon: Inbox },
  { href: "/imports", label: "Import (Excel / Zoho)", icon: Upload },
  { href: "/settings", label: "Settings", icon: Settings },
]

type Props = {
  email: string
  active: Schemas["MembershipOut"]
  memberships: Schemas["MembershipOut"][]
}

export function AppSidebar({ email, active, memberships }: Props) {
  const pathname = usePathname()
  const router = useRouter()
  const qc = useQueryClient()
  const [creating, setCreating] = useState(false)
  const search = useSearchParams()
  const views = useQuery({ queryKey: orgKey("saved-views"), queryFn: () => unwrap(api.GET("/saved-views")) })
  const fu = useQuery({
    queryKey: orgKey("follow-ups", "summary"), refetchInterval: 5 * 60_000,
    queryFn: () => unwrap(api.GET("/follow-ups/summary")),
  })
  const dueMine = (fu.data?.mine_overdue ?? 0) + (fu.data?.mine_due_today ?? 0)

  function switchOrg(id: string) {
    setActiveOrg(id)
    qc.resetQueries() // wipe cached data + refetch under the new org
    router.push("/dashboard")
  }

  return (
    <Sidebar collapsible="icon">
      <SidebarHeader>
        <SidebarMenu>
          <SidebarMenuItem>
            <DropdownMenu>
              <DropdownMenuTrigger asChild>
                <SidebarMenuButton size="lg" data-testid="org-switcher">
                  <div className="flex aspect-square size-8 items-center justify-center rounded-lg bg-sidebar-primary text-sidebar-primary-foreground">
                    <IndianRupee className="size-4" />
                  </div>
                  <div className="grid flex-1 text-left text-sm leading-tight">
                    <span className="truncate font-semibold">{active.org.name}</span>
                    <span className="truncate text-xs capitalize text-muted-foreground">{active.role}</span>
                  </div>
                  <ChevronsUpDown className="ml-auto size-4" />
                </SidebarMenuButton>
              </DropdownMenuTrigger>
              <DropdownMenuContent className="w-64" align="start">
                <DropdownMenuLabel className="text-xs text-muted-foreground">Organisations</DropdownMenuLabel>
                {memberships.map((m) => (
                  <DropdownMenuItem key={m.org.id} onSelect={() => m.org.id !== active.org.id && switchOrg(m.org.id)}>
                    <Building2 className="size-4" />
                    <span className="flex-1 truncate">{m.org.name}</span>
                    {m.org.id === active.org.id && <Check className="size-4" />}
                  </DropdownMenuItem>
                ))}
                <DropdownMenuSeparator />
                <DropdownMenuItem onSelect={() => setCreating(true)}>
                  <Plus className="size-4" /> New organisation
                </DropdownMenuItem>
              </DropdownMenuContent>
            </DropdownMenu>
          </SidebarMenuItem>
        </SidebarMenu>
      </SidebarHeader>

      <SidebarContent>
        <SidebarGroup>
          <SidebarGroupLabel>Collections</SidebarGroupLabel>
          <SidebarMenu>
            {NAV.map((n) => (
              <SidebarMenuItem key={n.href}>
                <SidebarMenuButton asChild isActive={pathname.startsWith(n.href) && !(n.href === "/invoices" && search.get("view"))} tooltip={n.label}>
                  <Link href={n.href}><n.icon /><span>{n.label}</span></Link>
                </SidebarMenuButton>
                {n.href === "/follow-ups" && dueMine > 0 && (
                  <SidebarMenuBadge className={fu.data?.mine_overdue ? "text-red-600" : undefined}
                    aria-label={`${dueMine} follow-ups due`}>{dueMine}</SidebarMenuBadge>
                )}
              </SidebarMenuItem>
            ))}
          </SidebarMenu>
        </SidebarGroup>
        {(views.data?.length ?? 0) > 0 && (
          <SidebarGroup>
            <SidebarGroupLabel>Views</SidebarGroupLabel>
            <SidebarMenu>
              {views.data!.map((v) => (
                <SidebarMenuItem key={v.id}>
                  <SidebarMenuButton asChild isActive={pathname === "/invoices" && search.get("view") === v.id} tooltip={v.name}>
                    <Link href={`/invoices?view=${v.id}`}><Table2 /><span>{v.name}</span></Link>
                  </SidebarMenuButton>
                </SidebarMenuItem>
              ))}
            </SidebarMenu>
          </SidebarGroup>
        )}
      </SidebarContent>

      <SidebarFooter>
        <SidebarMenu>
          <SidebarMenuItem>
            <SidebarMenuButton
              tooltip="Sign out"
              onClick={async () => { await signOut(); qc.clear(); router.replace("/login") }}
            >
              <LogOut />
              <span className="truncate">{email}</span>
            </SidebarMenuButton>
          </SidebarMenuItem>
        </SidebarMenu>
      </SidebarFooter>
      <SidebarRail />

      <Dialog open={creating} onOpenChange={setCreating}>
        <DialogContent>
          <DialogHeader>
            <DialogTitle>New organisation</DialogTitle>
            <DialogDescription>For another business you manage, e.g. as an accountant.</DialogDescription>
          </DialogHeader>
          <CreateOrgForm onCreated={(id) => { setCreating(false); switchOrg(id) }} />
        </DialogContent>
      </Dialog>
    </Sidebar>
  )
}
