"use client"

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query"
import { toast } from "sonner"

import { api, type Schemas, unwrap } from "@/lib/api/client"
import { orgKey } from "@/lib/org-query"

export function useOrgSettings() {
  const qc = useQueryClient()
  const q = useQuery({ queryKey: orgKey("settings"), queryFn: () => unwrap(api.GET("/settings")) })
  const save = useMutation({
    mutationFn: (body: Schemas["OrgSettingsUpdate"]) => unwrap(api.PATCH("/settings", { body })),
    onSuccess: () => { toast.success("Settings saved"); qc.invalidateQueries({ queryKey: ["org"] }) },
    onError: (e) => toast.error(e.message),
  })
  return { settings: q.data, save }
}
