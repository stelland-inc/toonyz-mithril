import { NextResponse } from "next/server";
import { getCurrentSession } from "@/lib/mithrilAuth";
import { isRc3Enabled } from "@/lib/rc3/rc3Enabled";

type Session = NonNullable<Awaited<ReturnType<typeof getCurrentSession>>>;

/**
 * RC3 test lane (#980) is admin-only: 401 without a session, 403 for any other role.
 * The backend only sees `X-Internal-Secret` plus the user id, so this is the one place
 * the role is enforced. With the RC3 kill-switch off (#991) every route 404s first.
 */
export async function requireAdminSession(): Promise<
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
  if (session.role !== "admin") {
    return {
      response: NextResponse.json({ error: "Admin access required" }, { status: 403 }),
    };
  }
  return { session };
}
