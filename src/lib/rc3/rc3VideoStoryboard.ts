'use client';

import { useEffect, useState } from 'react';

import { loadRc3Config, type Rc3ServerConfig } from './useRc3Config';

/** #1186 D1: the service switch and the project's own, both on. */
export function isVideoStoryboardProject(
  project: { videoStoryboard?: boolean } | null | undefined,
  config: Rc3ServerConfig | null
): boolean {
  return config?.videoStoryboard === true && project?.videoStoryboard === true;
}

/** The same for the project on screen. The server is asked only for a project that turned it on (R1). */
export function useVideoStoryboardProject(project: { videoStoryboard?: boolean } | null | undefined): boolean {
  const on = project?.videoStoryboard === true;
  const [config, setConfig] = useState<Rc3ServerConfig | null>(null);
  useEffect(() => {
    if (!on) return;
    let live = true;
    loadRc3Config().then((value) => {
      if (live) setConfig(value);
    });
    return () => {
      live = false;
    };
  }, [on]);
  return isVideoStoryboardProject(project, config);
}
