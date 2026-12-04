import { ComingSoon, PageHeader } from "@/components/page-header"

export default function Page() {
  return (
    <>
      <PageHeader title="Customers" />
      <ComingSoon phase={3} what="Customer list and editing" />
    </>
  )
}
