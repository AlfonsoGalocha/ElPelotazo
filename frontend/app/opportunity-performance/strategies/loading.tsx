export default function Loading() {
  return <main className="space-y-4" aria-busy="true">
    <h1 className="text-2xl font-bold">Laboratorio de estrategias</h1>
    <p role="status" className="rounded-xl border border-surface-border bg-card p-5 text-sm text-slate-400">Cargando datos del Laboratorio…</p>
  </main>;
}
