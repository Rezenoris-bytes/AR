"use client"

import { useQuery } from "@tanstack/react-query"
import { useRouter } from "next/navigation"
import { useEffect } from "react"

import { api, ApiError, unwrap } from "@/lib/api/client"
import { getActiveOrg, setActiveOrg } from "@/lib/auth"

export function useMe() {
  return useQuery({
    queryKey: ["me"],
    queryFn: () => unwrap(api.GET("/me")),
    retry: (n, e) => !(e instanceof ApiError && e.status === 401) && n < 2,
  })
}

/** Guards app pages: login if no session, onboarding if no org, fixes stale org selection. */
export function useRequireOrg() {
  const router = useRouter()
  const me = useMe()
  const memberships = me.data?.memberships ?? []
  const stored = getActiveOrg()
  const active = memberships.find((m) => m.org.id === stored) ?? memberships[0]

  useEffect(() => {
    if (me.error instanceof ApiError && me.error.status === 401) router.replace("/login")
    else if (me.error && !(me.error instanceof ApiError)) router.replace("/login")
    else if (me.data && memberships.length === 0) router.replace("/onboarding")
    else if (active && active.org.id !== stored) setActiveOrg(active.org.id)
  }, [me.data, me.error, memberships.length, active, stored, router])

  return { me, active, memberships, ready: !!active && active.org.id === getActiveOrg() }
}

/** My role in the active organisation ("viewer" until known). Members and above can change data. */
export function useMyRole() {
  const me = useMe()
  const role = me.data?.memberships.find((m) => m.org.id === getActiveOrg())?.role ?? "viewer"
  return { role, canEdit: role !== "viewer" }
}
