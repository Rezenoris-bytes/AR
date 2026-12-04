"use client"

import { useQuery } from "@tanstack/react-query"
import { Check, ChevronsUpDown } from "lucide-react"
import { useState } from "react"

import { Button } from "@/components/ui/button"
import { Command, CommandEmpty, CommandGroup, CommandInput, CommandItem, CommandList } from "@/components/ui/command"
import { Popover, PopoverContent, PopoverTrigger } from "@/components/ui/popover"
import { api, unwrap } from "@/lib/api/client"
import { orgKey } from "@/lib/org-query"
import { useDebounced } from "@/lib/use-debounced"
import { cn } from "@/lib/utils"

export function CustomerPicker({ value, label, onChange }: {
  value?: string; label?: string; onChange: (id: string, name: string) => void
}) {
  const [open, setOpen] = useState(false)
  const [q, setQ] = useState("")
  const query = useDebounced(q, 200)
  const list = useQuery({
    queryKey: orgKey("customer-picker", query),
    queryFn: () => unwrap(api.GET("/customers", { params: { query: { q: query || undefined, limit: 20 } } })),
    enabled: open,
  })
  return (
    <Popover open={open} onOpenChange={setOpen}>
      <PopoverTrigger asChild>
        <Button variant="outline" role="combobox" className="w-full justify-between font-normal">
          <span className={cn("truncate", !label && "text-muted-foreground")}>{label || "Select customer"}</span>
          <ChevronsUpDown className="opacity-50" />
        </Button>
      </PopoverTrigger>
      <PopoverContent className="w-(--radix-popover-trigger-width) p-0">
        <Command shouldFilter={false}>
          <CommandInput placeholder="Search customers…" value={q} onValueChange={setQ} />
          <CommandList>
            <CommandEmpty>{list.isLoading ? "Loading…" : "No customer found."}</CommandEmpty>
            <CommandGroup>
              {list.data?.items.map((c) => (
                <CommandItem key={c.id} value={c.id} onSelect={() => { onChange(c.id, c.name); setOpen(false) }}>
                  <Check className={cn(value === c.id ? "opacity-100" : "opacity-0")} />
                  <span className="truncate">{c.name}</span>
                  {c.phone_e164 && <span className="ml-auto font-mono text-xs text-muted-foreground">{c.phone_e164}</span>}
                </CommandItem>
              ))}
            </CommandGroup>
          </CommandList>
        </Command>
      </PopoverContent>
    </Popover>
  )
}
