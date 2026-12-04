import {Check, Clock} from "lucide-react";

export default function PrematchStatus({provisional}: {provisional: boolean}) {
  const Icon = provisional ? Clock : Check;
  const label = provisional ? "Provisional" : "Confirmada";
  return <Icon className={provisional ? "inline h-4 w-4 text-amber-400" : "inline h-4 w-4 text-emerald-400"}
    role="img" aria-label={label} data-prematch-status={label}/>;
}
