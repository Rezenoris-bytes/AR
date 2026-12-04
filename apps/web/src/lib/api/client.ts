"use client"

import createClient, { type Middleware } from "openapi-fetch"

import { API_URL, getAccessToken, getActiveOrg } from "@/lib/auth"
import type { components, paths } from "./schema"

export type Schemas = components["schemas"]

const authMiddleware: Middleware = {
  async onRequest({ request }) {
    const token = await getAccessToken()
    if (token) request.headers.set("Authorization", `Bearer ${token}`)
    const org = getActiveOrg()
    if (org) request.headers.set("X-Org-Id", org)
    return request
  },
}

export const api = createClient<paths>({ baseUrl: API_URL })
api.use(authMiddleware)

export class ApiError extends Error {
  constructor(public status: number, message: string) {
    super(message)
  }
}

/** Unwrap an openapi-fetch result, throwing ApiError on failure (for TanStack Query). */
export async function unwrap<T>(
  p: Promise<{ data?: T; error?: unknown; response: Response }>,
): Promise<T> {
  const { data, error, response } = await p
  if (error !== undefined || !response.ok) {
    const detail = (error as { detail?: unknown })?.detail
    const msg = typeof detail === "string" ? detail : `Request failed (${response.status})`
    throw new ApiError(response.status, msg)
  }
  return data as T
}
