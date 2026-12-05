const inr = new Intl.NumberFormat("en-IN", { style: "currency", currency: "INR" })

/** Money is stored as integer paise; format only at display time. */
export function formatPaise(paise: number): string {
  return inr.format(paise / 100)
}

/** Exact rupee string -> integer paise ("1,18,000.50" -> 11800050). Never uses floats. */
export function rupeesToPaise(input: string): number | null {
  const s = input.replace(/[₹,\s]/g, "")
  const m = /^(\d+)(?:\.(\d{1,2}))?$/.exec(s)
  if (!m) return null
  return Number(m[1]) * 100 + Number((m[2] ?? "").padEnd(2, "0"))
}

export function paiseToRupeesInput(paise: number): string {
  return `${Math.floor(paise / 100)}.${String(paise % 100).padStart(2, "0")}`
}

const dateFmt = new Intl.DateTimeFormat("en-IN", { day: "2-digit", month: "short", year: "numeric" })
export function formatDate(iso: string | null | undefined): string {
  if (!iso) return "—"
  const [y, m, d] = iso.slice(0, 10).split("-").map(Number)
  return dateFmt.format(new Date(y, m - 1, d))
}

export function daysOverdue(dueIso: string): number {
  const [y, m, d] = dueIso.split("-").map(Number)
  const due = new Date(y, m - 1, d)
  const today = new Date()
  today.setHours(0, 0, 0, 0)
  return Math.round((today.getTime() - due.getTime()) / 86_400_000)
}

/** "5 Dec 2026, 10:32 am": unambiguous (not 5/12 vs 12/5). */
export function formatDateTime(iso: string | null | undefined): string {
  if (!iso) return "—"
  return new Date(iso).toLocaleString("en-IN", {
    day: "numeric", month: "short", year: "numeric", hour: "numeric", minute: "2-digit",
  })
}
