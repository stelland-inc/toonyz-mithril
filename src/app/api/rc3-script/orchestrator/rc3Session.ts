import { NextResponse } from "next/server";
import { getCurrentSession } from "@/lib/mithrilAuth";
import { isRc3Enabled } from "@/lib/rc3/rc3Enabled";

type Session = NonNullable<Awaited<ReturnType<typeof getCurrentSession>>>;

/**
 * RC3 proxies (#980, #991 D8): kill-switch off 404s first, then 401 without a session. Any role
 * passes: the kill-switch is the environment gate (prod leaves it unset). The backend only sees
 * `X-Internal-Secret` plus the user id.
 */
export async function requireRc3Session(): Promise<
  { session: Session } | { response: NextResponse }
> {
  if (!isRc3Enabled()) {
    return { response: NextResponse.json({ error: "Not Found" }, { status: 404 }) };
  }
  const session = await getCurrentSession();
  if (!session) {
    return {
      response: NextResponse.json({ error: "Authentication required" }, { status: 401 }),
    };
  }
  return { session };
}
