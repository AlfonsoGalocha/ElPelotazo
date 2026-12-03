"use client";

import dynamic from "next/dynamic";

export type CapitalSeriesInput = {
  name: string;
  points: {at: string; equity: number; reliability: number | null}[];
};

const CapitalSeries = dynamic(() => import("./CapitalSeries"), {
  ssr: false,
  loading: () => <p role="status" className="h-64 text-sm text-slate-400">Cargando gráfica de capital…</p>,
});

export default function LazyCapitalSeries({sets}: {sets: CapitalSeriesInput[]}) {
  if (!sets.some(set => set.points.length)) {
    return <p className="text-sm text-slate-400">Aún no hay liquidaciones para dibujar la evolución.</p>;
  }
  return <CapitalSeries sets={sets}/>;
}
