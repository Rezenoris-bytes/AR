const inr = new Intl.NumberFormat("en-IN", { style: "currency", currency: "INR" })

/** Money is stored as integer paise; format only at display time. */
export function formatPaise(paise: number): string {
  return inr.format(paise / 100)
}
