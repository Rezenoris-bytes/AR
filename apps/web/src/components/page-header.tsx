export function PageHeader({ title, description, children }: {
  title: string; description?: string; children?: React.ReactNode
}) {
  return (
    <div className="mb-6 flex flex-wrap items-end justify-between gap-4">
      <div>
        <h1 className="text-2xl font-semibold tracking-tight">{title}</h1>
        {description && <p className="text-sm text-muted-foreground">{description}</p>}
      </div>
      {children}
    </div>
  )
}

export function ComingSoon({ phase, what }: { phase: number; what: string }) {
  return (
    <div className="rounded-xl border border-dashed p-12 text-center text-sm text-muted-foreground">
      {what}: coming in Phase {phase}.
    </div>
  )
}
