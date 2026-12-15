"use client";

import {useEffect, useId, useRef, useState, type ComponentPropsWithoutRef} from "react";
import {ChevronsLeftRight, ChevronDown} from "lucide-react";

type TableProps = ComponentPropsWithoutRef<"table"> & {
  mode?: "scroll" | "matrix" | "cards";
  primary?: string;
  scrollLabel?: string;
};

function mobileHeaderLabel(header: HTMLTableCellElement) {
  if (header.dataset.mobileHeader !== undefined) return header.dataset.mobileHeader;
  const label = header.cloneNode(true) as HTMLTableCellElement;
  label.querySelectorAll("select, option, input, textarea, [aria-hidden='true']").forEach(node => node.remove());
  return label.textContent?.replace(/\s+/g, " ").trim() ?? "";
}

export function ResponsiveTable({
  mode = "scroll", primary = "0,1,2", scrollLabel = "Tabla de datos", children, ...tableProps
}: TableProps) {
  const scroller = useRef<HTMLDivElement>(null);
  const table = useRef<HTMLTableElement>(null);
  const [overflow, setOverflow] = useState(false);
  const hint = useId();

  useEffect(() => {
    const viewport = scroller.current;
    const element = table.current;
    if (!viewport || !element) return;
    const mobile = window.matchMedia("(max-width: 1023px)");
    const priorities = primary.split(",").map(Number);
    let frame = 0;
    let resize: ResizeObserver | undefined;
    let changes: MutationObserver | undefined;
    function update() {
      if (!viewport || !element || !mobile.matches) return;
      if (mode === "cards") {
        const headers = Array.from(element.tHead?.rows[0]?.cells ?? [], mobileHeaderLabel);
        for (const body of element.tBodies) {
          for (const row of body.rows) {
            for (const [index, cell] of Array.from(row.cells).entries()) {
              if (cell.classList.contains("responsive-row-toggle")) continue;
              cell.dataset.mobileLabel = cell.dataset.label ?? headers[index] ?? "";
              cell.toggleAttribute("data-mobile-priority", priorities.includes(index));
            }
          }
        }
        viewport.dataset.mobileCards = "true";
      }
      setOverflow(viewport.scrollWidth > viewport.clientWidth + 2);
    }
    function schedule() {
      if (frame) return;
      frame = requestAnimationFrame(() => { frame = 0; update(); });
    }
    function setup() {
      resize?.disconnect();
      changes?.disconnect();
      if (!viewport || !element) return;
      if (!mobile.matches) {setOverflow(false); return;}
      resize = new ResizeObserver(schedule);
      resize.observe(viewport);
      resize.observe(element);
      changes = new MutationObserver(schedule);
      changes.observe(element, {childList: true, subtree: true, characterData: true});
      update();
    }
    setup();
    mobile.addEventListener("change", setup);
    element.addEventListener("load",schedule,true);
    return () => {
      mobile.removeEventListener("change", setup);
      resize?.disconnect();
      changes?.disconnect();
      element.removeEventListener("load",schedule,true);
      cancelAnimationFrame(frame);
    };
  }, [mode, primary]);

  return <div className="responsive-table" data-table-mode={mode}>
    {overflow && <p className="responsive-table-hint" id={hint}><ChevronsLeftRight aria-hidden/>
      Desliza para ver todas las columnas
    </p>}
    <div ref={scroller} className="responsive-table-viewport" tabIndex={overflow ? 0 : undefined}
      role={overflow ? "region" : undefined} aria-label={overflow ? scrollLabel : undefined}
      aria-describedby={overflow ? hint : undefined}>
      <table {...tableProps} ref={table} role={mode === "cards" ? "table" : tableProps.role}>{children}</table>
    </div>
  </div>;
}

export function ResponsiveRow({children, ...props}: ComponentPropsWithoutRef<"tr">) {
  const [expanded, setExpanded] = useState(false);
  return <tr {...props} role="row" data-mobile-expanded={expanded}>
    {children}
    <td className="responsive-row-toggle">
      <button type="button" aria-expanded={expanded} onClick={() => setExpanded(value => !value)}>
        {expanded ? "Cerrar detalles" : "Ver todos los datos"}<ChevronDown aria-hidden/>
      </button>
    </td>
  </tr>;
}
