import { NextResponse } from 'next/server';
import { getCurrentUser } from '@/lib/mithrilAuth';
import { updateUserPreferences } from '@/components/Mithril/services/firestore/mithrilUsers';
import type { UiMode } from '@/components/Mithril/config/projectTypes';

import * as Sentry from "@sentry/nextjs";
function isUiMode(value: unknown): value is UiMode {
  return value === 'simple' || value === 'expert';
}

export async function POST(request: Request) {
  try {
    const user = await getCurrentUser();

    if (!user) {
      return NextResponse.json(
        { error: 'Not authenticated' },
        { status: 401 }
      );
    }

    const body = await request.json().catch(() => ({}));
    const uiMode = body?.uiMode;

    if (!isUiMode(uiMode)) {
      return NextResponse.json(
        { error: 'Invalid uiMode' },
        { status: 400 }
      );
    }

    await updateUserPreferences(user.id, { uiMode });

    return NextResponse.json({ success: true });
  } catch (error) {
    Sentry.captureException(error);
    console.error('Update user preferences error:', error);
    return NextResponse.json(
      { error: 'An error occurred updating preferences' },
      { status: 500 }
    );
  }
}
