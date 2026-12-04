"use client"

import { getActiveOrg } from "@/lib/auth"

/** Every cached query is keyed by org so one org's data can never be shown under another. */
export function orgKey(...parts: unknown[]) {
  return ["org", getActiveOrg(), ...parts]
}
