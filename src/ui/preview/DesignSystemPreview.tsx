'use client';

/**
 * Living reference for the Mithril design system. Dev-only (see
 * app/design-system/page.tsx). Copy here is placeholder text for reviewing
 * components, not product copy — real screens take strings from i18n.
 */
import { ArrowRight, ChevronDown, Clapperboard, EllipsisVertical, Eye, FileText, Mail, Search, Sparkles, Upload } from 'lucide-react';
import { useState, type ReactNode } from 'react';
import {
  Avatar,
  Badge,
  Button,
  Card,
  Collapse,
  Dialog,
  DialogContent,
  DialogDescription,
  DialogTitle,
  DialogTrigger,
  EmptyState,
  ErrorState,
  Field,
  FilterTabs,
  IconButton,
  Input,
  MediaCard,
  NativeSelect,
  NumberStepper,
  ProgressBar,
  Reveal,
  SectionHeader,
  SegmentedControl,
  Select,
  Skeleton,
  Stagger,
  StaggerItem,
  StatusBadge,
  StepIndicator,
  Textarea,
  type ProjectStatus,
} from '@/ui';

const IMG = {
  a: '/samples/features/draft-output/01.webp',
  b: '/samples/features/draft-output/02.webp',
  c: '/samples/features/draft-output/03.webp',
  d: '/samples/features/draft-output/04.webp',
  e: '/samples/features/draft-output/05.webp',
  f: '/samples/features/scene-script/01.webp',
};

const SWATCHES: Array<{ name: string; className: string; note: string }> = [
  { name: 'canvas', className: 'bg-canvas', note: '#0B0912' },
  { name: 'surface', className: 'bg-surface', note: '#13101C' },
  { name: 'surface-raised', className: 'bg-surface-raised', note: '#1B1727' },
  { name: 'surface-overlay', className: 'bg-surface-overlay', note: '#231E33' },
  { name: 'brand', className: 'bg-brand', note: '#7C5CFF' },
  { name: 'brand-strong', className: 'bg-brand-strong', note: '#A893FF' },
  { name: 'brand-gradient', className: 'bg-brand-gradient', note: 'primary CTA' },
  { name: 'ink', className: 'bg-ink', note: '#F4F2FA' },
  { name: 'ink-muted', className: 'bg-ink-muted', note: '#A8A2BB' },
  { name: 'ink-subtle', className: 'bg-ink-subtle', note: '#6E6884' },
  { name: 'generating', className: 'bg-status-generating', note: 'status' },
  { name: 'draft', className: 'bg-status-draft', note: 'status' },
  { name: 'completed', className: 'bg-status-completed', note: 'status' },
  { name: 'failed', className: 'bg-status-failed', note: 'status' },
];

const TYPE_SCALE: Array<{ cls: string; label: string; sample: string; display?: boolean }> = [
  { cls: 'text-display-2xl', label: 'display-2xl', sample: 'Your Stories, Reimagined', display: true },
  { cls: 'text-display-xl', label: 'display-xl', sample: 'Bring Your Story to Life', display: true },
  { cls: 'text-display-lg', label: 'display-lg', sample: '당신의 이야기를 애니메이션으로', display: true },
  { cls: 'text-display-md', label: 'display-md', sample: 'Welcome back', display: true },
  { cls: 'text-title-lg', label: 'title-lg', sample: 'My Projects' },
  { cls: 'text-title-md', label: 'title-md', sample: 'Continue Watching' },
  { cls: 'text-body-lg', label: 'body-lg', sample: 'Turn your novels into stunning animated videos with the power of AI.' },
  { cls: 'text-body', label: 'body', sample: 'Manage and track your animation projects. 프로젝트를 관리하세요.' },
  { cls: 'text-small', label: 'small', sample: 'Fantasy · 2:45 · Edited 2h ago' },
  { cls: 'text-micro uppercase', label: 'micro', sample: 'AI Animation Studio' },
];

const PROJECTS: Array<{ title: string; meta: string; img: string; status: ProjectStatus; statusLabel: string; progress?: number }> = [
  { title: 'The Lost Kingdom', meta: 'Trailer · Edited 2h ago', img: IMG.a, status: 'generating', statusLabel: 'Generating 68%', progress: 0.68 },
  { title: 'Moonlight Promise', meta: 'Novel · Edited yesterday', img: IMG.b, status: 'draft', statusLabel: 'Draft' },
  { title: 'Summer in Tokyo', meta: 'Trailer · 3 Apr', img: IMG.c, status: 'completed', statusLabel: 'Completed' },
  { title: 'Mystic Forest', meta: 'Webtoon · 1 Apr', img: IMG.d, status: 'failed', statusLabel: 'Failed' },
];

const STEPS = [
  { key: 'input', label: 'Input' },
  { key: 'analyze', label: 'Analyze' },
  { key: 'customize', label: 'Customize' },
  { key: 'generate', label: 'Generate' },
  { key: 'preview', label: 'Preview' },
];

function Block({ title, children, note }: { title: string; note?: string; children: ReactNode }) {
  return (
    <section className="flex flex-col gap-6 border-t border-line pt-10">
      <div className="flex flex-col gap-1">
        <h2 className="text-title-lg font-semibold text-ink">{title}</h2>
        {note && <p className="text-small text-ink-subtle">{note}</p>}
      </div>
      {children}
    </section>
  );
}

export default function DesignSystemPreview() {
  const [filter, setFilter] = useState<'all' | ProjectStatus>('all');
  const [step, setStep] = useState(1);
  const [progress, setProgress] = useState(0.35);
  const [loading, setLoading] = useState(false);
  const visible = filter === 'all' ? PROJECTS : PROJECTS.filter((p) => p.status === filter);

  return (
    <main className="min-h-screen bg-canvas font-ui text-ink">
      {/* Hero sample: how a cinematic header composes with tokens */}
      <header className="relative isolate overflow-hidden border-b border-line">
        <div
          className="absolute inset-0 -z-10 opacity-60"
          style={{ background: 'radial-gradient(60% 80% at 75% 20%, rgb(124 92 255 / 0.35), transparent 70%)' }}
          aria-hidden
        />
        <div className="mx-auto flex max-w-6xl flex-col gap-6 px-4 py-20 sm:px-8">
          <Badge tone="brand" className="w-fit">
            <Sparkles className="size-3.5" aria-hidden /> Design system · dev only
          </Badge>
          <Reveal>
            <h1 className="max-w-3xl font-display text-display-2xl font-medium">
              Your Stories, Reimagined as <em className="text-brand-strong">Animation.</em>
            </h1>
          </Reveal>
          <Reveal delay={0.1}>
            <p className="max-w-xl text-body-lg text-ink-muted">
              Tokens, type, primitives and motion for the new Mithril UI. Every screen is built from these pieces.
            </p>
          </Reveal>
          <Reveal delay={0.18} className="flex flex-wrap gap-3">
            <Button size="lg">
              Start creating <ArrowRight />
            </Button>
            <Button size="lg" variant="secondary">
              Explore examples
            </Button>
          </Reveal>
        </div>
      </header>

      <div className="mx-auto flex max-w-6xl flex-col gap-14 px-4 py-14 sm:px-8">
        <Block title="Color tokens" note="src/ui/styles/tokens.css → tailwind.config.js (bg-canvas, text-ink-muted, bg-brand…)">
          <div className="grid grid-cols-2 gap-3 sm:grid-cols-4 lg:grid-cols-7">
            {SWATCHES.map((s) => (
              <div key={s.name} className="flex flex-col gap-2">
                <div className={`h-16 rounded-xl border border-line ${s.className}`} />
                <div>
                  <p className="text-small font-medium">{s.name}</p>
                  <p className="text-small text-ink-subtle">{s.note}</p>
                </div>
              </div>
            ))}
          </div>
        </Block>

        <Block title="Typography" note="font-display: Playfair Display for Latin, Pretendard for Korean · Pretendard for UI">
          <div className="flex flex-col gap-5">
            {TYPE_SCALE.map((t) => (
              <div key={t.label} className="grid gap-1 sm:grid-cols-[9rem_1fr] sm:items-baseline">
                <span className="text-small text-ink-subtle">{t.label}</span>
                <span className={`${t.cls} ${t.display ? 'font-display font-medium' : ''} text-ink`}>{t.sample}</span>
              </div>
            ))}
          </div>
        </Block>

        <Block title="Buttons">
          <div className="flex flex-wrap items-center gap-3">
            <Button>Primary</Button>
            <Button variant="secondary">Secondary</Button>
            <Button variant="subtle">Subtle</Button>
            <Button variant="ghost">Ghost</Button>
            <Button variant="danger">Delete</Button>
            <Button variant="link">
              View all <ArrowRight />
            </Button>
          </div>
          <div className="flex flex-wrap items-center gap-3">
            <Button size="sm">Small</Button>
            <Button size="md">Medium</Button>
            <Button size="lg">Large</Button>
            <Button
              loading={loading}
              onClick={() => {
                setLoading(true);
                setTimeout(() => setLoading(false), 1500);
              }}
            >
              {loading ? 'Creating…' : 'Click to load'}
            </Button>
            <Button disabled>Disabled</Button>
            <IconButton label="More options">
              <EllipsisVertical />
            </IconButton>
            <IconButton label="Search" variant="subtle" size="icon-sm">
              <Search />
            </IconButton>
          </div>
        </Block>

        <Block title="Badges & status" note="Labels always come from the caller (i18n); the component only picks colors.">
          <div className="flex flex-wrap items-center gap-3">
            <Badge>Neutral</Badge>
            <Badge tone="brand">Brand</Badge>
            <Badge tone="outline">Outline</Badge>
            <StatusBadge status="generating">Generating 68%</StatusBadge>
            <StatusBadge status="draft">Draft</StatusBadge>
            <StatusBadge status="completed">Completed</StatusBadge>
            <StatusBadge status="failed">Failed</StatusBadge>
            <StatusBadge status="info" surface="plain">
              Stage 3 of 4
            </StatusBadge>
          </div>
        </Block>

        <Block title="Filter tabs + media cards" note="Active pill slides (motion layoutId). Cards lift on hover; the whole card is one link.">
          <FilterTabs
            label="Filter by status"
            value={filter}
            onChange={setFilter}
            items={[
              { value: 'all', label: 'All', count: PROJECTS.length },
              { value: 'draft', label: 'Draft', count: 1 },
              { value: 'generating', label: 'Generating', count: 1 },
              { value: 'completed', label: 'Completed', count: 1 },
              { value: 'failed', label: 'Failed', count: 1 },
            ]}
          />
          <Stagger key={filter} className="grid grid-cols-1 gap-5 sm:grid-cols-2 lg:grid-cols-4">
            {visible.map((p) => (
              <StaggerItem key={p.title}>
                <MediaCard
                  layout="below"
                  title={p.title}
                  meta={p.meta}
                  image={p.img}
                  onSelect={() => undefined}
                  badge={
                    <StatusBadge status={p.status} surface="overlay">
                      {p.statusLabel}
                    </StatusBadge>
                  }
                  progress={p.progress}
                  progressLabel="Generation progress"
                  actions={
                    <IconButton label="Project options" size="icon-sm" className="bg-canvas/60 text-ink backdrop-blur-md">
                      <EllipsisVertical />
                    </IconButton>
                  }
                />
              </StaggerItem>
            ))}
          </Stagger>
          <div className="grid grid-cols-1 gap-5 md:grid-cols-3">
            <MediaCard title="The Last Horizon" meta="2:45 / 6:20" image={IMG.e} showPlay progress={0.44} progressLabel="Watched" onSelect={() => undefined} />
            <MediaCard title="Eternal Bloom" meta="Romance · 3:26" image={IMG.f} showPlay onSelect={() => undefined} />
            <MediaCard
              title="Shadow Legacy"
              meta="Action · 2:58"
              image={IMG.c}
              aspect="video"
              showPlay
              badge={<Badge tone="overlay">Fantasy</Badge>}
              onSelect={() => undefined}
            />
          </div>
        </Block>

        <Block title="Progress & steps" note="Progress takes 0–1, the same scale as job documents. Omit value for indeterminate.">
          <div className="grid gap-6 md:grid-cols-2">
            <Card className="flex flex-col gap-4">
              <div className="flex items-center justify-between">
                <span className="text-small text-ink-muted">Generating video</span>
                <span className="text-small tabular-nums text-ink">{Math.round(progress * 100)}%</span>
              </div>
              <ProgressBar value={progress} label="Generating video" size="md" />
              <ProgressBar label="Preparing" />
              <ProgressBar value={1} tone="completed" label="Done" />
              <div className="flex gap-2">
                <Button size="sm" variant="subtle" onClick={() => setProgress((v) => Math.max(0, v - 0.2))}>
                  −20%
                </Button>
                <Button size="sm" variant="subtle" onClick={() => setProgress((v) => Math.min(1, v + 0.2))}>
                  +20%
                </Button>
              </div>
            </Card>
            <Card className="flex flex-col justify-between gap-6">
              <StepIndicator label="Creation progress" steps={STEPS} current={step} onStepClick={setStep} />
              <div className="flex justify-between">
                <Button size="sm" variant="ghost" onClick={() => setStep((s) => Math.max(0, s - 1))}>
                  Back
                </Button>
                <Button size="sm" onClick={() => setStep((s) => Math.min(STEPS.length - 1, s + 1))}>
                  Next step <ArrowRight />
                </Button>
              </div>
            </Card>
          </div>
        </Block>

        <Block title="Choices and numbers" note="Select (with a placeholder until chosen), SegmentedControl for a few fixed values, NumberStepper for counts, Collapse for anything that folds.">
          <ChoicesDemo />
        </Block>

        <Block title="Form fields" note="Field wires label, hint, error and aria-* to the control inside it.">
          <div className="grid gap-6 md:grid-cols-2">
            <Card className="flex flex-col gap-5">
              <Field label="Email address" hint="We never share it.">
                <Input type="email" placeholder="you@example.com" leading={<Mail />} />
              </Field>
              <Field label="Password" error="Password must be at least 8 characters" labelAction={<Button variant="link" size="sm">Forgot?</Button>}>
                <Input
                  type="password"
                  defaultValue="short"
                  trailing={
                    <IconButton label="Show password" size="icon-sm">
                      <Eye />
                    </IconButton>
                  }
                />
              </Field>
              <Field label="Search projects">
                <Input type="search" placeholder="Search your projects…" leading={<Search />} />
              </Field>
            </Card>
            <Card className="flex flex-col gap-5">
              <Field label="Paste your story" hint="Plain text. Uploads accept .txt.">
                <Textarea placeholder="Start typing your story here…" />
              </Field>
              <div className="grid grid-cols-3 gap-3">
                {[
                  { icon: <Upload />, label: 'Upload file' },
                  { icon: <FileText />, label: 'Paste text' },
                  { icon: <Clapperboard />, label: 'Use sample' },
                ].map((o, i) => (
                  <button
                    key={o.label}
                    type="button"
                    aria-pressed={i === 1}
                    className="flex flex-col items-center gap-2 rounded-2xl border border-line bg-surface-raised p-4 text-small text-ink-muted transition-colors hover:border-line-strong hover:text-ink aria-pressed:border-brand/60 aria-pressed:bg-brand-soft aria-pressed:text-ink [&_svg]:size-5"
                  >
                    {o.icon}
                    {o.label}
                  </button>
                ))}
              </div>
            </Card>
          </div>
        </Block>

        <Block title="Section headers">
          <SectionHeader
            variant="display"
            eyebrow="How it works"
            title="From your story to an animated masterpiece"
            description="In just a few simple steps."
            align="center"
          />
          <SectionHeader
            title="Continue watching"
            action={
              <Button variant="link" size="sm">
                See all <ArrowRight />
              </Button>
            }
          />
        </Block>

        <Block title="Empty, error & loading">
          <div className="grid gap-6 md:grid-cols-2">
            <EmptyState
              title="No projects yet"
              description="Create your first animation to see it here."
              actions={<Button size="sm">Create new animation</Button>}
            />
            <ErrorState title="Couldn't load your projects" description="Check your connection and try again." onRetry={() => undefined} retryLabel="Retry" />
          </div>
          <div className="grid grid-cols-2 gap-5 md:grid-cols-4">
            {[0, 1, 2, 3].map((i) => (
              <div key={i} className="flex flex-col gap-3">
                <Skeleton className="aspect-video rounded-2xl" />
                <Skeleton className="h-4 w-3/4" />
                <Skeleton className="h-3 w-1/2" />
              </div>
            ))}
          </div>
        </Block>

        <Block title="Dialog & avatar">
          <div className="flex flex-wrap items-center gap-4">
            <Dialog>
              <DialogTrigger asChild>
                <Button variant="secondary">Open dialog</Button>
              </DialogTrigger>
              <DialogContent closeLabel="Close">
                <DialogTitle>Rename project</DialogTitle>
                <DialogDescription>Give your animation a name you will recognize later.</DialogDescription>
                <div className="mt-6 flex flex-col gap-5">
                  <Field label="Project name">
                    <Input defaultValue="The Lost Kingdom" />
                  </Field>
                  <div className="flex justify-end gap-3">
                    <Button variant="ghost">Cancel</Button>
                    <Button>Save</Button>
                  </div>
                </div>
              </DialogContent>
            </Dialog>
            <Avatar name="Ha Narin" size="sm" />
            <Avatar name="Baek Eunho" />
            <Avatar name="하나린" size="lg" />
          </div>
        </Block>
      </div>
    </main>
  );
}

function ChoicesDemo() {
  const [genre, setGenre] = useState('');
  const [length, setLength] = useState('60s');
  const [episodes, setEpisodes] = useState(8);
  const [open, setOpen] = useState(false);
  const [light, setLight] = useState('dusk');
  return (
    <div className="grid gap-6 md:grid-cols-2">
      <Card className="flex flex-col gap-5">
        <Field label="Lighting (NativeSelect)" hint={`Chosen: ${light}`}>
          <NativeSelect data-testid="demo-native-select" value={light} onChange={(e) => setLight(e.target.value)}>
            <option value="dawn">Dawn</option>
            <option value="noon">Noon</option>
            <option value="dusk">Dusk</option>
            <option value="night">Night</option>
          </NativeSelect>
        </Field>
        <Field label="Genre">
          <Select
            label="Genre"
            value={genre}
            onValueChange={setGenre}
            placeholder="Choose"
            groups={[{ options: [
              { value: 'romance', label: 'Romance' },
              { value: 'romance_fantasy', label: 'Romance Fantasy' },
              { value: 'thriller', label: 'Thriller' },
            ] }]}
          />
        </Field>
        <Field label="Video length">
          <SegmentedControl
            label="Video length"
            value={length}
            onChange={setLength}
            options={['30s', '60s', '90s', '180s'].map((v) => ({ value: v, label: v }))}
            fullWidth
            className="h-11"
          />
        </Field>
        <Field label="Number of episodes" hint="Between 2 and 50.">
          <NumberStepper value={episodes} min={2} max={50} onValueChange={setEpisodes} decrementLabel="Fewer episodes" incrementLabel="More episodes" />
        </Field>
      </Card>
      <Card className="flex flex-col gap-3">
        <button
          type="button"
          aria-expanded={open}
          onClick={() => setOpen((v) => !v)}
          className="flex items-center justify-between rounded-xl px-3 py-2.5 text-left text-small font-semibold text-ink transition-colors hover:bg-white/[0.04]"
        >
          Episode 1 text
          <ChevronDown className={`size-4 text-ink-subtle transition-transform duration-300 ease-out-expo ${open ? 'rotate-180' : ''}`} aria-hidden />
        </button>
        <Collapse open={open}>
          <p className="px-3 pb-2 text-small leading-relaxed text-ink-muted">
            The rain had not stopped for three days. She counted the windows of the old station twice before she
            noticed the light in the last one, the one that had been boarded up since the winter.
          </p>
        </Collapse>
        <details className="rounded-xl border border-line px-3 py-2.5 text-small text-ink-muted">
          <summary className="cursor-pointer font-medium text-ink">A plain details row</summary>
          <p className="pt-2 leading-relaxed">Plain &lt;details&gt; rows get the same chevron and ease open through globals.css.</p>
        </details>
      </Card>
    </div>
  );
}
