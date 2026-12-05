"use client"

/**
 * Auth abstraction.
 * Default ("password"): the API's own /auth/signup and /auth/login (email + password).
 * NEXT_PUBLIC_AUTH_MODE=dev: the API's /auth/dev-token, any email, no password (AUTH_DEV_MODE=true).
 * Optional legacy: Supabase Auth when NEXT_PUBLIC_SUPABASE_URL and _ANON_KEY are set.
 * FastAPI verifies the JWT in every case; the web app only holds the access token.
 */
import { createClient, type SupabaseClient } from "@supabase/supabase-js"

export const API_URL = process.env.NEXT_PUBLIC_API_URL ?? "http://localhost:8000"
const SUPABASE_URL = process.env.NEXT_PUBLIC_SUPABASE_URL
const SUPABASE_ANON_KEY = process.env.NEXT_PUBLIC_SUPABASE_ANON_KEY
const TOKEN_KEY = "collect.token"

export const authMode: "supabase" | "password" | "dev" =
  SUPABASE_URL && SUPABASE_ANON_KEY ? "supabase" : process.env.NEXT_PUBLIC_AUTH_MODE === "dev" ? "dev" : "password"

async function tokenFrom(path: string, body: object): Promise<void> {
  let res: Response
  try {
    res = await fetch(`${API_URL}${path}`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(body),
    })
  } catch {
    throw new Error("Can't reach the server. Check your connection and try again.")
  }
  if (!res.ok) {
    let msg = `Request failed (${res.status})`
    try {
      const j = await res.json()
      if (typeof j.detail === "string") msg = j.detail
      else if (Array.isArray(j.detail) && j.detail[0]?.msg) msg = String(j.detail[0].msg)
    } catch {}
    throw new Error(msg)
  }
  const { access_token } = await res.json()
  window.localStorage.setItem(TOKEN_KEY, access_token)
}

let _sb: SupabaseClient | null = null
function sb(): SupabaseClient {
  if (!_sb) _sb = createClient(SUPABASE_URL!, SUPABASE_ANON_KEY!)
  return _sb
}

export async function getAccessToken(): Promise<string | null> {
  if (typeof window === "undefined") return null
  if (authMode === "supabase") {
    const { data } = await sb().auth.getSession()
    return data.session?.access_token ?? null
  }
  return window.localStorage.getItem(TOKEN_KEY)
}

export async function signIn(email: string, password?: string): Promise<void> {
  if (authMode === "supabase") {
    const { error } = await sb().auth.signInWithPassword({ email, password: password ?? "" })
    if (error) throw new Error(error.message)
    return
  }
  if (authMode === "password") return tokenFrom("/auth/login", { email, password: password ?? "" })
  try {
    await tokenFrom("/auth/dev-token", { email })
  } catch {
    throw new Error("Dev login failed. Is the API running with AUTH_DEV_MODE=true?")
  }
}

export async function signUp(email: string, password: string): Promise<{ needsConfirm: boolean }> {
  if (authMode === "password") {
    await tokenFrom("/auth/signup", { email, password })
    return { needsConfirm: false }
  }
  if (authMode === "dev") {
    await signIn(email)
    return { needsConfirm: false }
  }
  const { data, error } = await sb().auth.signUp({ email, password })
  if (error) throw new Error(error.message)
  return { needsConfirm: !data.session }
}

/** Use a one-time reset link's token to set a new password; signs in on success. */
export async function resetPassword(token: string, password: string): Promise<void> {
  if (authMode === "supabase") throw new Error("Password reset links need the built-in login")
  return tokenFrom("/auth/reset-password", { token, password })
}

export async function signOut(): Promise<void> {
  if (authMode === "supabase") await sb().auth.signOut()
  window.localStorage.removeItem(TOKEN_KEY)
  window.localStorage.removeItem(ORG_KEY)
}

// Which of *my* orgs is active. The API re-checks membership on every request.
export const ORG_KEY = "collect.orgId"
export const getActiveOrg = () =>
  typeof window === "undefined" ? null : window.localStorage.getItem(ORG_KEY)
export const setActiveOrg = (id: string) => window.localStorage.setItem(ORG_KEY, id)

/** Only same-site paths, so a crafted link can't send people elsewhere after login. */
export function safeNext(v: string | null): string {
  return v && v.startsWith("/") && !v.startsWith("//") && !v.startsWith("/\\") ? v : "/dashboard"
}
