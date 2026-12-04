"use client"

/**
 * Auth abstraction. Production: Supabase Auth (email + password / magic link).
 * Local dev without Supabase: the API's /auth/dev-token (AUTH_DEV_MODE=true).
 * FastAPI verifies the JWT either way; the web app only holds the access token.
 */
import { createClient, type SupabaseClient } from "@supabase/supabase-js"

export const API_URL = process.env.NEXT_PUBLIC_API_URL ?? "http://localhost:8000"
const SUPABASE_URL = process.env.NEXT_PUBLIC_SUPABASE_URL
const SUPABASE_ANON_KEY = process.env.NEXT_PUBLIC_SUPABASE_ANON_KEY
const DEV_TOKEN_KEY = "collect.devToken"

export const authMode: "supabase" | "dev" = SUPABASE_URL && SUPABASE_ANON_KEY ? "supabase" : "dev"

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
  return window.localStorage.getItem(DEV_TOKEN_KEY)
}

export async function signIn(email: string, password?: string): Promise<void> {
  if (authMode === "supabase") {
    const { error } = await sb().auth.signInWithPassword({ email, password: password ?? "" })
    if (error) throw new Error(error.message)
    return
  }
  const res = await fetch(`${API_URL}/auth/dev-token`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ email }),
  })
  if (!res.ok) throw new Error("Dev login failed. Is the API running with AUTH_DEV_MODE=true?")
  const { access_token } = await res.json()
  window.localStorage.setItem(DEV_TOKEN_KEY, access_token)
}

export async function signUp(email: string, password: string): Promise<{ needsConfirm: boolean }> {
  if (authMode !== "supabase") {
    await signIn(email)
    return { needsConfirm: false }
  }
  const { data, error } = await sb().auth.signUp({ email, password })
  if (error) throw new Error(error.message)
  return { needsConfirm: !data.session }
}

export async function signOut(): Promise<void> {
  if (authMode === "supabase") await sb().auth.signOut()
  window.localStorage.removeItem(DEV_TOKEN_KEY)
  window.localStorage.removeItem(ORG_KEY)
}

// Which of *my* orgs is active. The API re-checks membership on every request.
export const ORG_KEY = "collect.orgId"
export const getActiveOrg = () =>
  typeof window === "undefined" ? null : window.localStorage.getItem(ORG_KEY)
export const setActiveOrg = (id: string) => window.localStorage.setItem(ORG_KEY, id)
