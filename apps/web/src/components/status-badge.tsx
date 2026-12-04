import { Badge } from "@/components/ui/badge"
import { cn } from "@/lib/utils"

const STYLES: Record<string, string> = {
  pending: "bg-amber-100 text-amber-900 dark:bg-amber-900/30 dark:text-amber-200",
  partially_paid: "bg-sky-100 text-sky-900 dark:bg-sky-900/30 dark:text-sky-200",
  paid: "bg-emerald-100 text-emerald-900 dark:bg-emerald-900/30 dark:text-emerald-200",
  disputed: "bg-red-100 text-red-900 dark:bg-red-900/30 dark:text-red-200",
  written_off: "bg-muted text-muted-foreground",
  done: "bg-emerald-100 text-emerald-900",
  failed: "bg-red-100 text-red-900",
  running: "bg-sky-100 text-sky-900",
  queued: "bg-muted text-muted-foreground",
  mapping: "bg-amber-100 text-amber-900",
}

export function StatusBadge({ status, className }: { status: string; className?: string }) {
  return (
    <Badge variant="outline" className={cn("border-transparent capitalize", STYLES[status], className)}>
      {status.replace("_", " ")}
    </Badge>
  )
}
