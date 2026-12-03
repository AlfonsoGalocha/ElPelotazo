"use client";

import {useId, useState, type ReactNode} from "react";
import {ChevronDown, SlidersHorizontal} from "lucide-react";

export default function MobileFilters({children, label = "Filtros"}: {children: ReactNode; label?: string}) {
  const [expanded, setExpanded] = useState(false);
  const content = useId();
  return <div className="mobile-filter-shell" data-expanded={expanded}>
    <button className="mobile-filter-toggle" type="button" aria-expanded={expanded}
      aria-controls={content} onClick={() => setExpanded(value => !value)}>
      <SlidersHorizontal aria-hidden/> {label} <ChevronDown aria-hidden/>
    </button>
    <div className="mobile-filter-body" id={content}>{children}</div>
  </div>;
}
