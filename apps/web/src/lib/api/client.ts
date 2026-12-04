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

/** Raw fetch with auth + org headers, for multipart uploads and file downloads. */
export async function authedFetch(path: string, init: RequestInit = {}): Promise<Response> {
  const { API_URL, getAccessToken, getActiveOrg } = await import("@/lib/auth")
  const headers = new Headers(init.headers)
  const token = await getAccessToken()
  if (token) headers.set("Authorization", `Bearer ${token}`)
  const org = getActiveOrg()
  if (org) headers.set("X-Org-Id", org)
  const res = await fetch(`${API_URL}${path}`, { ...init, headers })
  if (!res.ok) {
    let msg = `Request failed (${res.status})`
    try { const j = await res.json(); if (typeof j.detail === "string") msg = j.detail } catch {}
    throw new ApiError(res.status, msg)
  }
  return res
}

export async function downloadFile(path: string, filename: string) {
  const blob = await (await authedFetch(path)).blob()
  const url = URL.createObjectURL(blob)
  const a = document.createElement("a")
  a.href = url
  a.download = filename
  a.click()
  URL.revokeObjectURL(url)
}
