"use client";
import {createContext,useContext,useEffect,useState,type ReactNode} from "react";
import Link from "next/link";
import {type Bot,type Query} from "../../app/bot-center/dashboard";

const Selection=createContext<{favorites:number[]; picked:number[]; favorite:(id:number)=>void; pick:(id:number)=>void}>({
  favorites:[],picked:[],favorite:()=>{},pick:()=>{},
});

export function BotSelection({id}:{id:number}) {
  const {favorites,picked,favorite,pick}=useContext(Selection);
  return <span className="mr-2 inline-flex items-center gap-2">
    <input type="checkbox" aria-label={`Seleccionar bot ${id}`} checked={picked.includes(id)} onChange={()=>pick(id)}/>
    <button type="button" className="text-amber-300" aria-pressed={favorites.includes(id)}
      aria-label={`Favorito ${id}`} onClick={()=>favorite(id)}>{favorites.includes(id) ? "★" : "☆"}</button>
  </span>;
}

export default function Favorites({query,rows,children}:{query:Query;rows:Bot[];children:ReactNode}) {
  const [favorites,setFavorites]=useState<number[]>([]);
  const [picked,setPicked]=useState<number[]>([]);
  useEffect(()=>{
    try {
      setFavorites(JSON.parse(localStorage.getItem("bot-center-favorites") ?? "[]"));
      setPicked(JSON.parse(sessionStorage.getItem("bot-center-selection") ?? "[]"));
    } catch {setFavorites([]);setPicked([]);}
  },[]);
  const toggle=(values:number[],id:number)=>values.includes(id)?values.filter(v=>v!==id):[...values,id];
  const favorite=(id:number)=>{
    const next=toggle(favorites,id);
    setFavorites(next); localStorage.setItem("bot-center-favorites",JSON.stringify(next));
  };
  const submit=(next:number[])=>{
    setPicked(next); sessionStorage.setItem("bot-center-selection",JSON.stringify(next));
  };
  const href=(ids:number[])=>{
    const params=new URLSearchParams(Object.entries(query).filter(([k,v])=>v&&!["page","ids"].includes(k)) as [string,string][]);
    if(ids.length) params.set("ids", ids.join(","));
    return "/bot-center?"+params;
  };
  return <Selection.Provider value={{favorites,picked,favorite,pick:id=>submit(toggle(picked,id))}}>
    <div className="flex flex-wrap gap-3 text-sm text-purple-200">
      {query.ids ? <Link href={href([])}>Ver todos los bots</Link> : <>
        {!!favorites.length && <Link href={href(favorites)}>Ver favoritos ({favorites.length})</Link>}
        {!!picked.length && <Link href={href(picked)}>Ver selección ({picked.length})</Link>}
      </>}
      {!!rows.length && <button type="button" onClick={()=>submit([...new Set([...picked,...rows.map(r=>r.id)])])}>Seleccionar página</button>}
      {!!picked.length && <button type="button" onClick={()=>submit([])}>Limpiar selección</button>}
    </div>
    {children}
  </Selection.Provider>;
}
