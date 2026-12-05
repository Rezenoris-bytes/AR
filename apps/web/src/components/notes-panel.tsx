"use client"

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query"
import { Trash2 } from "lucide-react"
import { useState } from "react"
import { toast } from "sonner"

import { Button } from "@/components/ui/button"
import { Textarea } from "@/components/ui/textarea"
import { api, unwrap } from "@/lib/api/client"
import { orgKey } from "@/lib/org-query"
import { formatDateTime } from "@/lib/format"

/** Remarks with author + time; replaces the single "remarks" cell of an Excel tracker. */
export function NotesPanel({ customerId, invoiceId }: { customerId?: string; invoiceId?: string }) {
  const qc = useQueryClient()
  const [body, setBody] = useState("")
  const notes = useQuery({
    queryKey: orgKey("notes", customerId, invoiceId),
    queryFn: () => unwrap(api.GET("/notes", { params: { query: { customer_id: invoiceId ? undefined : customerId, invoice_id: invoiceId } } })),
  })
  const add = useMutation({
    mutationFn: () => unwrap(api.POST("/notes", { body: { customer_id: customerId ?? null, invoice_id: invoiceId ?? null, body } })),
    onSuccess: () => { setBody(""); qc.invalidateQueries({ queryKey: ["org"] }) },
    onError: (e) => toast.error(e.message),
  })
  const del = useMutation({
    mutationFn: (id: string) => unwrap(api.DELETE("/notes/{note_id}", { params: { path: { note_id: id } } })),
    onSuccess: () => qc.invalidateQueries({ queryKey: ["org"] }),
    onError: (e) => toast.error(e.message),
  })
  return (
    <div className="space-y-3">
      <div className="flex gap-2">
        <Textarea rows={2} placeholder="Add a remark, e.g. 'Spoke to accountant, cheque on Monday'" value={body} onChange={(e) => setBody(e.target.value)} />
        <Button className="self-end" disabled={!body.trim() || add.isPending} onClick={() => add.mutate()}>Add</Button>
      </div>
      <ul className="space-y-2">
        {notes.data?.map((n) => (
          <li key={n.id} className="group rounded-lg border px-3 py-2 text-sm">
            <div className="flex items-center gap-2 text-xs text-muted-foreground">
              <span>{n.author_email ?? "—"}</span><span>·</span><span>{formatDateTime(n.created_at)}</span>
              <button className="ml-auto opacity-0 group-hover:opacity-100" onClick={() => del.mutate(n.id)} aria-label="Delete note"><Trash2 className="size-3.5" /></button>
            </div>
            <p className="mt-1 whitespace-pre-wrap">{n.body}</p>
          </li>
        ))}
        {notes.data?.length === 0 && <li className="text-sm text-muted-foreground">No remarks yet.</li>}
      </ul>
    </div>
  )
}
