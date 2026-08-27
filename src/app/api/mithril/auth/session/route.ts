import { NextResponse } from 'next/server';
import { getCurrentUser } from '@/lib/mithrilAuth';
import { getUserById } from '@/components/Mithril/services/firestore/mithrilUsers';

import * as Sentry from "@sentry/nextjs";
export async function GET() {
  try {
    const user = await getCurrentUser();

    if (!user) {
      return NextResponse.json({
        authenticated: false,
        user: null,
      });
    }

    // Best-effort: attach persisted preferences (e.g. uiMode) for cross-device hydration.
    let preferences = user.preferences;
    try {
      const fullUser = await getUserById(user.id);
      if (fullUser?.preferences) {
        preferences = fullUser.preferences;
      }
    } catch {
      // ignore — preferences are non-critical
    }

    return NextResponse.json({
      authenticated: true,
      user: { ...user, ...(preferences ? { preferences } : {}) },
    });
  } catch (error) {
    Sentry.captureException(error);
    console.error('Session check error:', error);
    return NextResponse.json(
      { error: 'An error occurred checking session' },
      { status: 500 }
    );
  }
}