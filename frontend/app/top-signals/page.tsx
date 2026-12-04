import {OpportunityDiagnosticsPanel} from "@/components/OfficialOpportunityPanel";
export default function TopSignalsPage({searchParams}: {searchParams: Parameters<typeof OpportunityDiagnosticsPanel>[0]["searchParams"]}) {
  return <OpportunityDiagnosticsPanel searchParams={searchParams}/>;
}
