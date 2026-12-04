import { ComingSoon, PageHeader } from "@/components/page-header"

export default function Page() {
  return (
    <>
      <PageHeader title="Import" />
      <ComingSoon phase={3} what="Excel/CSV upload and Zoho Books sync" />
    </>
  )
}
