import { ComingSoon, PageHeader } from "@/components/page-header"

export default function Page() {
  return (
    <>
      <PageHeader title="Human inbox" />
      <ComingSoon phase={6} what="AI reply triage (human inbox)" />
    </>
  )
}
