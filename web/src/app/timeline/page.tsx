import { redirect } from "next/navigation";

// Jobs now live in My clips; keep old links working.
export default function TimelinePage() {
  redirect("/clips");
}
