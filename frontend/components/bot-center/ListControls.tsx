"use client";

import MobileFilters from "@/components/MobileFilters";

import Link from "next/link";
import {useState, type ReactNode} from "react";
import {METHOD_LABELS as CONFIG_LABELS} from "../../app/capital-lab/dashboard";
import {METHOD_LABELS, type Catalog, type Query} from "../../app/bot-center/dashboard";

export const field = "min-h-9 rounded-md border border-surface-border bg-surface-raised px-2 text-sm text-slate-100";
export const action = "min-h-9 rounded-md border border-accent/70 bg-accent/20 px-3 text-sm text-white hover:bg-accent/30";

export function SelectField({name,title,options,value}:{
  name:string; title:string; options:Record<string,string>; value?:string;
}) {
  return <label>{title}<select className={field} name={name} defaultValue={value ?? ""}>
    {Object.entries(options).map(([k,v])=><option key={k} value={k}>{v}</option>)}
  </select></label>;
}

export function CapitalFields({catalog, filters}:{catalog:Catalog; filters:Query}) {
  const [family,setFamily]=useState(filters.capital_family ?? "");
  const [method,setMethod]=useState(filters.capital_method ?? "");
  const families = [...catalog.capital_methods, ...catalog.capital_methods_restricted];
  return <>
    <label>Familia de capital<select className={field} name="capital_family" value={family} onChange={event=>{
      setFamily(event.target.value); setMethod("");
    }}>
      <option value="">Todas</option>{families.map(f=><option value={f} key={f}>{METHOD_LABELS[f] ?? "Optimización matemática"}</option>)}
    </select></label>
    <label>Método de capital<select className={field} name="capital_method" value={method} onChange={event=>setMethod(event.target.value)}>
      <option value="">{family ? "Todos de la familia" : "Elige una familia"}</option>
      {family && (catalog.capital_configurations ?? []).filter(c=>c.method===family).map(c=>
        <option key={c.name} value={"config:"+c.name}>{CONFIG_LABELS[c.name] ?? c.name}</option>)}
    </select></label>
  </>;
}

export function Filters({path="/bot-center", tab, query, children, placeholder="Nombre o ID"}:{
  path?:string; tab:string; query:Query; children?:ReactNode; placeholder?:string;
}) {
  return <MobileFilters><form key={JSON.stringify(query)} action={path} method="get" className="bot-filter">
    <input type="hidden" name="tab" value={tab}/>
    <input type="hidden" name="page_size" value={query.page_size ?? "25"}/>
    {query.ids && <input type="hidden" name="ids" value={query.ids}/>}
    <label>Buscar<input className={field} name="q" placeholder={placeholder} defaultValue={query.q} maxLength={120}/></label>
    {children}
    <button className={action} type="submit">Filtrar</button>
  </form></MobileFilters>;
}

export function Pager({data, query, path="/bot-center", label="resultados", pageKey="page", sizeKey="page_size"}:{
  data:{total:number; page:number; page_size:number}; query:Query; path?:string; label?:string; pageKey?:string; sizeKey?:string;
}) {
  const pages=Math.max(1,Math.ceil(data.total/data.page_size));
  const params=Object.entries(query).filter(([k,v])=>v && ![pageKey,sizeKey].includes(k)) as [string,string][];
  const href=(page:number)=>path+"?"+new URLSearchParams([...params,[pageKey,String(page)],[sizeKey,String(data.page_size)]]);
  const links:[string,number,boolean][]=[["Primera",1,data.page>1],["Anterior",data.page-1,data.page>1],
    ["Siguiente",data.page+1,data.page<pages],["Última",pages,data.page<pages]];
  return <nav className="flex flex-wrap items-center gap-x-4 gap-y-2 py-2 text-sm text-slate-400" aria-label="Paginación">
    <span>Página {data.page} de {pages} · {data.total} {label}</span>
    {links.map(([name,target,enabled])=>enabled
      ? <Link key={name} href={href(target)} prefetch={false} scroll={false} className="text-purple-300 hover:underline">{name}</Link>
      : <span aria-disabled="true" key={name}>{name}</span>)}
    <form action={path} className="flex flex-wrap items-center gap-2">
      {params.map(([k,v])=><input key={k} type="hidden" name={k} value={v}/>)}
      <label className="flex items-center gap-2">Por página
        <select className={field} name={sizeKey} defaultValue={data.page_size} onChange={e=>e.currentTarget.form?.requestSubmit()}>
          {[10,25,50,100].map(n=><option key={n}>{n}</option>)}
        </select>
      </label>
    </form>
  </nav>;
}
