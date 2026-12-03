import {redirect} from "next/navigation";

export default function LegacyBankrollHistory() {
  redirect("/bot-center?tab=history");
}
