'use client';

import { CircleCheck } from 'lucide-react';
import { Button, Dialog, DialogContent, DialogDescription, DialogTitle, Field, Input } from '@/ui';
import type { LandingFlows } from '../hooks/useLandingFlows';
import type { PageT } from '../hooks/usePageLanguage';

/**
 * Inline sign-in / sign-up shown when a signed-out visitor submits the
 * quick-start. Sign-up always ends in "pending approval".
 */
export function AuthDialog({ t, auth }: { t: PageT; auth: LandingFlows['auth'] }) {
  const isLogin = auth.mode === 'login';

  return (
    <Dialog open={auth.open} onOpenChange={(open) => !open && auth.close()}>
      <DialogContent size="sm" closeLabel={t('close')} className="overflow-hidden">
        <div aria-hidden className="pointer-events-none absolute inset-0 bg-[radial-gradient(ellipse_at_50%_0%,rgb(var(--m-brand)/0.18),transparent_60%)]" />

        {auth.registerSubmitted ? (
          <div className="relative flex flex-col items-center text-center">
            <span className="flex size-12 items-center justify-center rounded-full bg-brand-soft text-brand-strong" aria-hidden>
              <CircleCheck className="size-6" />
            </span>
            <DialogTitle className="mt-5 pr-0 text-title-lg">{t('mithril_home_register_pending_title')}</DialogTitle>
            <DialogDescription>{t('mithril_home_register_pending_body')}</DialogDescription>
            <Button className="mt-8 w-full" onClick={() => auth.switchMode('login')}>
              {t('mithril_home_login_submit')}
            </Button>
          </div>
        ) : (
          <div className="relative">
            <DialogTitle>{isLogin ? t('mithril_home_login_title') : t('mithril_home_register_title')}</DialogTitle>
            <DialogDescription>{isLogin ? t('mithril_home_login_subtitle') : t('mithril_home_register_subtitle')}</DialogDescription>

            <div className="mt-7 flex flex-col gap-4">
              {!isLogin && (
                <Field label={t('mithril_home_register_name_placeholder')}>
                  <Input
                    type="text"
                    autoComplete="name"
                    value={auth.displayName}
                    onChange={(e) => auth.setDisplayName(e.target.value)}
                    placeholder={t('mithril_home_register_name_placeholder')}
                  />
                </Field>
              )}
              <Field label={t('mithril_home_login_email_placeholder')}>
                <Input
                  type="email"
                  autoComplete="email"
                  value={auth.email}
                  onChange={(e) => auth.setEmail(e.target.value)}
                  placeholder={t('mithril_home_login_email_placeholder')}
                />
              </Field>
              <Field label={t('mithril_home_login_password_placeholder')}>
                <Input
                  type="password"
                  autoComplete={isLogin ? 'current-password' : 'new-password'}
                  value={auth.password}
                  onChange={(e) => auth.setPassword(e.target.value)}
                  onKeyDown={(e) => {
                    if (e.key === 'Enter' && !auth.submitting) auth.submit();
                  }}
                  placeholder={t('mithril_home_login_password_placeholder')}
                />
              </Field>

              {auth.error && (
                <p role="alert" className="text-small text-status-failed">
                  {auth.error}
                </p>
              )}

              <p className="text-small text-ink-subtle">
                {isLogin ? t('mithril_home_register_prompt') : t('mithril_home_login_prompt')}{' '}
                <Button variant="link" size="sm" className="h-auto text-small" onClick={() => auth.switchMode(isLogin ? 'register' : 'login')}>
                  {isLogin ? t('mithril_home_register_cta') : t('mithril_home_login_cta')}
                </Button>
              </p>
            </div>

            <div className="mt-7 flex items-center gap-3">
              <Button variant="ghost" onClick={auth.close} disabled={auth.submitting}>
                {t('mithril_home_cancel')}
              </Button>
              <Button className="flex-1" onClick={auth.submit} loading={auth.submitting}>
                {auth.submitting
                  ? t('mithril_home_login_submitting')
                  : isLogin
                    ? t('mithril_home_login_submit')
                    : t('mithril_home_register_submit')}
              </Button>
            </div>
          </div>
        )}
      </DialogContent>
    </Dialog>
  );
}
