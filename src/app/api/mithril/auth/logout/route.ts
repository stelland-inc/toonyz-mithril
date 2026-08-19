import { NextResponse } from 'next/server';
import { logout } from '@/lib/mithrilAuth';

import * as Sentry from "@sentry/nextjs";
export async function POST() {
  try {
    await logout();

    return NextResponse.json({
      success: true,
    });
  } catch (error) {
    Sentry.captureException(error);
    console.error('Logout error:', error);
    return NextResponse.json(
      { error: 'An error occurred during logout' },
      { status: 500 }
    );
  }
}