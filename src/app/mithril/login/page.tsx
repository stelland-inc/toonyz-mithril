"use client";

import { LoginPage } from '@/features/auth/LoginPage';

export default function MithrilLoginRoute() {
  return <LoginPage redirectTo="/projects" />;
}
