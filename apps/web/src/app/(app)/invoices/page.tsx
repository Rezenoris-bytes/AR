import { ComingSoon, PageHeader } from "@/components/page-header"

export default function Page() {
  return (
    <>
      <PageHeader title="Invoices" />
      <ComingSoon phase={3} what="Invoice list and editing" />
    </>
  )
}
