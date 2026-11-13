'use client';

import { useEffect, useState } from 'react';
import { AuthDialog } from './components/AuthDialog';
import { CastSection } from './components/CastSection';
import { EndCredits, SiteFooter } from './components/EndCredits';
import { Hero } from './components/Hero';
import { IntroDialog } from './components/IntroDialog';
import { PipelineSection } from './components/PipelineSection';
import { QuickstartDialog, TRAILER_LAYOUT } from './components/QuickstartDialog';
import { RateCardSection } from './components/RateCardSection';
import { StudioHeader } from './components/StudioHeader';
import { ToolkitSection } from './components/ToolkitSection';
import { useLandingFlows } from './hooks/useLandingFlows';
import { usePageLanguage } from './hooks/usePageLanguage';
import { Grain } from './motion/Kit';
import { PageTransitionProvider, usePageTransition } from './motion/PageTransition';

/**
 * Guest-facing homepage (`/`): hero, what it does, the process (with the
 * walkthrough video), who it's for, pricing, then the closing call to action
 * and contact.
 */
export default function LandingPage() {
  return (
    <PageTransitionProvider>
      <Landing />
    </PageTransitionProvider>
  );
}

function Landing() {
  const { language, switchLanguage, t } = usePageLanguage();
  const { navigate, entranceDuration } = usePageTransition();
  // The Trailer/Series intro still opens on every load — once the opening
  // transition has revealed the page.
  const flows = useLandingFlows(t, { navigate, introDelayMs: entranceDuration > 0 ? 1200 : 0 });
  // Which trailer card opened the quick-start: from the hero card the dialog grows
  // out of that card (shared layout); from the intro dialog it opens as usual.
  const [trailerFromHero, setTrailerFromHero] = useState(false);
  const chooseTrailerFromHero = () => {
    setTrailerFromHero(true);
    flows.intro.chooseTrailer();
  };
  const intro = {
    ...flows.intro,
    chooseTrailer: () => {
      setTrailerFromHero(false);
      flows.intro.chooseTrailer();
    },
  };

  // In-page anchor links glide unless reduced motion is on.
  useEffect(() => {
    if (window.matchMedia('(prefers-reduced-motion: reduce)').matches) return;
    const root = document.documentElement;
    const previous = root.style.scrollBehavior;
    root.style.scrollBehavior = 'smooth';
    return () => {
      root.style.scrollBehavior = previous;
    };
  }, []);

  return (
    <div lang={language} className="min-h-screen overflow-x-clip bg-canvas font-ui text-ink selection:bg-brand/40 selection:text-white">
      <StudioHeader t={t} language={language} onLanguageChange={switchLanguage} />
      <main>
        <Hero t={t} onTrailer={chooseTrailerFromHero} onSeries={flows.intro.chooseSeries} entranceDelay={entranceDuration * 0.5} />
        <ToolkitSection t={t} />
        <PipelineSection t={t} />
        <CastSection t={t} />
        <RateCardSection t={t} />
        <EndCredits t={t} />
      </main>
      <SiteFooter t={t} />
      <Grain />

      <IntroDialog t={t} intro={intro} />
      <QuickstartDialog t={t} q={flows.quickstart} layoutId={trailerFromHero ? TRAILER_LAYOUT.card : undefined} />
      <AuthDialog t={t} auth={flows.auth} />
    </div>
  );
}
