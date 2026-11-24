'use client';

import { AlertCircle, ArrowLeft, Clock, Eye, EyeOff, Lock, Mail, User } from 'lucide-react';
import { AnimatePresence, motion } from 'motion/react';
import Image from 'next/image';
import type { Language } from '@/components/Types';
import { useLanguage } from '@/contexts/LanguageContext';
import { Button, DURATION, EASE_IN_OUT, EASE_OUT_EXPO, Field, IconButton, Input, SegmentedControl, cn } from '@/ui';
import { BrandStage } from './BrandStage';
import { useLoginForm, type AuthTab, type LoginForm } from './useLoginForm';

const swap = {
  initial: { opacity: 0, y: 10 },
  animate: { opacity: 1, y: 0, transition: { duration: DURATION.base, ease: EASE_OUT_EXPO } },
  exit: { opacity: 0, y: -6, transition: { duration: DURATION.fast, ease: EASE_IN_OUT } },
};

/**
 * `/mithril/login`: sign in, create an account, and the pending-approval
 * screen after registering. The brand stage on the left (desktop), the form
 * on the right. Behaviour comes unchanged from
 * `useLoginForm` (ported from the previous MithrilLoginPage).
 */
export function LoginPage({ redirectTo = '/projects' }: { redirectTo?: string }) {
  const { t, language, setLanguageOverride } = useLanguage();
  const form = useLoginForm(t, redirectTo);
  const uiLanguage = language === 'en' ? 'en' : 'ko';

  return (
    <div lang={uiLanguage} className="relative min-h-[100svh] overflow-hidden bg-canvas font-ui text-ink selection:bg-brand/40 selection:text-white">
      {/* Ambient light (visible on its own on small screens) */}
      <div aria-hidden className="pointer-events-none absolute -top-40 right-[-10%] size-[640px] rounded-full bg-[radial-gradient(closest-side,rgb(var(--m-brand)/0.22),transparent)] blur-2xl" />

      <div className="relative grid min-h-[100svh] lg:grid-cols-[minmax(0,1.05fr)_minmax(0,1fr)]">
        <BrandStage t={t} />

        <main className="relative flex min-h-[100svh] flex-col px-5 pb-8 pt-5 sm:px-10 lg:px-14 xl:px-20">
          <div className="flex items-center justify-between gap-4">
            <button
              type="button"
              onClick={form.handleGoBack}
              className="group -ml-2 inline-flex h-9 items-center gap-2 rounded-full px-2 text-small text-ink-muted outline-none transition-colors duration-200 hover:text-ink focus-visible:ring-2 focus-visible:ring-brand-strong/70"
            >
              <ArrowLeft className="size-4 transition-transform duration-200 group-hover:-translate-x-0.5" aria-hidden />
              {t('mithril_auth_back_home')}
            </button>
            <SegmentedControl
              size="sm"
              label={t('mithril_auth_language')}
              value={uiLanguage}
              onChange={(next) => setLanguageOverride(next as Language)}
              options={[
                { value: 'en', label: 'EN' },
                { value: 'ko', label: 'KO' },
              ]}
            />
          </div>

          <div className="flex flex-1 items-center justify-center py-10">
            <motion.div
              className="w-full max-w-[420px]"
              initial={{ opacity: 0, y: 16 }}
              animate={{ opacity: 1, y: 0 }}
              transition={{ duration: DURATION.slow, ease: EASE_OUT_EXPO }}
            >
              <Image src="/mithril.png" alt="Mithril" width={128} height={32} priority className="mb-10 h-5 w-auto lg:hidden" />
              <AnimatePresence mode="wait" initial={false}>
                {form.registrationPending ? (
                  <motion.div key="pending" {...swap}>
                    <PendingApproval t={t} onBack={form.backToSignIn} />
                  </motion.div>
                ) : (
                  <motion.div key="form" {...swap}>
                    <AuthForms t={t} form={form} />
                  </motion.div>
                )}
              </AnimatePresence>
            </motion.div>
          </div>
        </main>
      </div>
    </div>
  );
}

function AuthForms({ t, form }: { t: ReturnType<typeof useLanguage>['t']; form: LoginForm }) {
  const isLogin = form.tab === 'login';
  return (
    <div>
      <AnimatePresence mode="wait" initial={false}>
        <motion.div key={form.tab} {...swap}>
          <h1 className="font-display text-display-md font-medium text-ink">
            {isLogin ? t('mithril_auth_login_heading') : t('mithril_auth_register_heading')}
          </h1>
          <p className="mt-2 text-body text-ink-muted">{isLogin ? t('mithril_auth_login_subtitle') : t('mithril_home_register_subtitle')}</p>
        </motion.div>
      </AnimatePresence>

      <SegmentedControl<AuthTab>
        className="mt-8"
        fullWidth
        label={t('mithril_auth_tabs_label')}
        value={form.tab}
        onChange={form.handleTabChange}
        options={[
          { value: 'login', label: t('mithril_auth_tab_login') },
          { value: 'register', label: t('mithril_auth_tab_register') },
        ]}
      />

      <AnimatePresence mode="wait" initial={false}>
        {isLogin ? (
          <motion.form key="login" {...swap} onSubmit={form.login.submit} className="mt-7 flex flex-col gap-5">
            <Field label={t('mithril_auth_email')}>
              <Input
                type="email"
                value={form.login.email}
                onChange={(e) => form.login.setEmail(e.target.value)}
                leading={<Mail />}
                autoComplete="email"
                autoFocus
                required
              />
            </Field>
            <Field label={t('mithril_auth_password')}>
              <Input
                type={form.login.showPassword ? 'text' : 'password'}
                value={form.login.password}
                onChange={(e) => form.login.setPassword(e.target.value)}
                leading={<Lock />}
                trailing={
                  <PasswordToggle t={t} shown={form.login.showPassword} onToggle={form.login.toggleShowPassword} />
                }
                autoComplete="current-password"
                required
              />
            </Field>
            <FormError message={form.error} />
            <Button type="submit" size="lg" className="mt-1 w-full" loading={form.isSubmitting} disabled={form.isSubmitting}>
              {form.isSubmitting ? t('mithril_auth_login_submitting') : t('mithril_auth_login_submit')}
            </Button>
          </motion.form>
        ) : (
          <motion.form key="register" {...swap} onSubmit={form.register.submit} className="mt-7 flex flex-col gap-5">
            <Field label={t('mithril_auth_email')}>
              <Input
                type="email"
                value={form.register.email}
                onChange={(e) => form.register.setEmail(e.target.value)}
                leading={<Mail />}
                autoComplete="email"
                autoFocus
                required
              />
            </Field>
            <Field label={t('mithril_auth_display_name')}>
              <Input
                type="text"
                value={form.register.displayName}
                onChange={(e) => form.register.setDisplayName(e.target.value)}
                leading={<User />}
                autoComplete="name"
                required
              />
            </Field>
            <Field label={t('mithril_auth_password_min')}>
              <Input
                type={form.register.showPassword ? 'text' : 'password'}
                value={form.register.password}
                onChange={(e) => form.register.setPassword(e.target.value)}
                leading={<Lock />}
                trailing={
                  <PasswordToggle t={t} shown={form.register.showPassword} onToggle={form.register.toggleShowPassword} />
                }
                autoComplete="new-password"
                required
              />
            </Field>
            <Field label={t('mithril_auth_confirm_password')}>
              <Input
                type={form.register.showPassword ? 'text' : 'password'}
                value={form.register.confirmPassword}
                onChange={(e) => form.register.setConfirmPassword(e.target.value)}
                leading={<Lock />}
                autoComplete="new-password"
                required
              />
            </Field>
            <FormError message={form.error} />
            <Button type="submit" size="lg" className="mt-1 w-full" loading={form.isSubmitting} disabled={form.isSubmitting}>
              {form.isSubmitting ? t('mithril_auth_register_submitting') : t('mithril_auth_register_submit')}
            </Button>
          </motion.form>
        )}
      </AnimatePresence>
    </div>
  );
}

function PasswordToggle({ t, shown, onToggle }: { t: ReturnType<typeof useLanguage>['t']; shown: boolean; onToggle: () => void }) {
  return (
    <IconButton label={shown ? t('mithril_auth_hide_password') : t('mithril_auth_show_password')} size="icon" variant="ghost" onClick={onToggle} className="size-9">
      {shown ? <EyeOff /> : <Eye />}
    </IconButton>
  );
}

function FormError({ message }: { message: string }) {
  return (
    <AnimatePresence initial={false}>
      {message && (
        <motion.p
          key={message}
          role="alert"
          initial={{ opacity: 0, height: 0 }}
          animate={{ opacity: 1, height: 'auto', transition: { duration: DURATION.base, ease: EASE_OUT_EXPO } }}
          exit={{ opacity: 0, height: 0, transition: { duration: DURATION.fast, ease: EASE_IN_OUT } }}
          className="overflow-hidden"
        >
          <span className="flex items-start gap-2.5 rounded-xl border border-status-failed/30 bg-status-failed/10 px-3.5 py-3 text-small text-status-failed">
            <AlertCircle className="mt-px size-4 shrink-0" aria-hidden />
            {message}
          </span>
        </motion.p>
      )}
    </AnimatePresence>
  );
}

/** After registering: the account waits for an admin; the visitor is not signed in. */
function PendingApproval({ t, onBack }: { t: ReturnType<typeof useLanguage>['t']; onBack: () => void }) {
  return (
    <div className="text-center lg:text-left">
      <span className="relative mx-auto flex size-16 items-center justify-center lg:mx-0" aria-hidden>
        <span className="absolute inset-0 animate-ping rounded-full bg-status-draft/20 [animation-duration:2.4s] motion-reduce:animate-none" />
        <span className="relative flex size-16 items-center justify-center rounded-full border border-status-draft/30 bg-status-draft/10 text-status-draft">
          <Clock className="size-7" />
        </span>
      </span>
      <h1 className="mt-8 font-display text-display-md font-medium text-ink">{t('mithril_auth_pending_title')}</h1>
      <p className={cn('mt-3 text-body text-ink-muted')}>{t('mithril_auth_pending_body')}</p>
      <Button variant="secondary" size="lg" className="mt-9 w-full" onClick={onBack}>
        {t('mithril_auth_back_to_login')}
      </Button>
    </div>
  );
}
