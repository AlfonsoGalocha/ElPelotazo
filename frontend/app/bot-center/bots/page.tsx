import {redirect} from "next/navigation";
import {url, type Query} from "../dashboard";

export default function BotDirectory({searchParams}: {searchParams:Query}) {
  redirect(url("bots", {...searchParams, tab:"bots"}));
}
