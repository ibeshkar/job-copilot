// "/" has no content of its own: signed-in visitors go to the board, everyone else to sign-in.
// (src/proxy.ts already does this; this page is the fallback if the proxy did not run.)

import { cookies } from "next/headers";
import { redirect } from "next/navigation";

import { HOME_PATH, LOGIN_PATH, SESSION_COOKIE } from "@/lib/routes";

export default async function RootPage() {
  const hasSession = Boolean((await cookies()).get(SESSION_COOKIE)?.value);
  redirect(hasSession ? HOME_PATH : LOGIN_PATH);
}
