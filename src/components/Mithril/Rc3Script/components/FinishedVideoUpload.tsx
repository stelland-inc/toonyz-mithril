'use client';

import { useEffect, useRef, useState } from 'react';
import { Upload } from 'lucide-react';
import { Badge, Button, ConfirmDialog, ProgressBar } from '@/ui';
import { useLanguage } from '@/contexts/LanguageContext';
import { subscribeToRc3FinishedVideoJobs } from '../../services/firestore/jobQueue';
import type { Rc3FinishedVideo } from '../../services/firestore/types';

const MAX_BYTES = 512 * 1024 * 1024; // #1186 D4, checked again by the worker

type Job = Parameters<Parameters<typeof subscribeToRc3FinishedVideoJobs>[2]>[0][number];

/** As the backend's running guard: a job a crashed or absent worker left behind must not block the next upload. */
function isRunning(job: Job | undefined, now: number): boolean {
  if (!job || ['completed', 'failed', 'cancelled'].includes(job.status)) return false;
  const age = (at: string) => now - Date.parse(at);
  if (age(job.updated_at || job.created_at) > 2 * 60 * 60 * 1000) return false;
  return !(job.status === 'pending' && age(job.created_at) > 30 * 60 * 1000);
}

async function post(url: string, body: unknown) {
  const response = await fetch(url, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(body),
  });
  const data = await response.json();
  if (!response.ok) throw new Error(data.error);
  return data;
}

/** #1186 R19: upload the finished video, watch it whole, and replace it after a question. */
export default function FinishedVideoUpload({
  projectId,
  runId,
  directionId,
  video,
}: {
  projectId: string;
  runId: string;
  directionId: string;
  video: Rc3FinishedVideo | null;
}) {
  const { t } = useLanguage();
  const input = useRef<HTMLInputElement>(null);
  // Null until the jobs are read, so a running one is never offered a second upload.
  const [jobs, setJobs] = useState<Job[] | null>(null);
  const [picked, setPicked] = useState<File | null>(null);
  const [uploading, setUploading] = useState(false);
  const [error, setError] = useState<string | null>(null);

  useEffect(
    () => subscribeToRc3FinishedVideoJobs(projectId, directionId, setJobs),
    [projectId, directionId]
  );

  const job = [...(jobs ?? [])].sort((a, b) => Date.parse(b.created_at) - Date.parse(a.created_at))[0];
  const running = isRunning(job, Date.now());
  const busy = jobs === null || uploading || running;
  const failure = error ?? (!busy && job?.status === 'failed' ? job.error_message || t('rc3_demo_upload_failed') : null);

  async function upload(file: File) {
    setUploading(true);
    try {
      const target = await post('/api/video-splitter/orchestrator/presign', { projectId, contentType: 'video/mp4' });
      const put = await fetch(target.presignedUrl, {
        method: 'PUT',
        headers: { 'Content-Type': 'video/mp4' },
        body: file,
      });
      if (!put.ok) throw new Error();
      await post('/api/rc3-finished-video/orchestrator/submit', {
        projectId,
        runId,
        directionId,
        s3VideoUrl: target.s3VideoUrl,
      });
    } catch (err) {
      setError((err instanceof Error && err.message) || t('rc3_demo_upload_failed'));
    } finally {
      setUploading(false);
    }
  }

  function pick(file: File) {
    setError(null);
    if (file.type !== 'video/mp4' && !file.name.toLowerCase().endsWith('.mp4')) {
      setError(t('rc3_demo_wrong_type'));
    } else if (file.size > MAX_BYTES) {
      setError(t('rc3_demo_too_large'));
    } else if (video) {
      setPicked(file);
    } else {
      void upload(file);
    }
  }

  return (
    <div data-fix-id="demo-upload" className="space-y-4">
      {video && (
        <div className="space-y-2">
          <Badge>{t('rc3_demo_uploaded_label')}</Badge>
          <video key={video.videoUrl} src={video.videoUrl} controls preload="metadata" className="w-full rounded-2xl bg-black" />
        </div>
      )}
      {(uploading || running) && (
        <div role="status" className="space-y-2">
          <p className="text-small text-ink-muted">{t(uploading ? 'rc3_demo_uploading' : 'rc3_demo_processing')}</p>
          <ProgressBar label={t('rc3_demo_processing')} value={uploading ? undefined : job?.progress} />
        </div>
      )}
      {failure && (
        <p role="alert" className="text-small text-status-failed">
          {failure}
        </p>
      )}
      <input
        ref={input}
        type="file"
        accept="video/mp4,.mp4"
        className="hidden"
        data-testid="rc3-demo-file"
        onChange={(event) => {
          const file = event.target.files?.[0];
          event.target.value = '';
          if (file) pick(file);
        }}
      />
      <Button variant={video ? 'secondary' : 'primary'} onClick={() => input.current?.click()} disabled={busy}>
        <Upload aria-hidden />
        {t(video ? 'rc3_demo_replace' : 'rc3_demo_upload')}
      </Button>
      <p className="text-small text-ink-subtle">{t('rc3_demo_upload_hint')}</p>
      <ConfirmDialog
        open={picked !== null}
        onOpenChange={(open) => !open && setPicked(null)}
        title={t('rc3_demo_replace_title')}
        description={t('rc3_demo_replace_body')}
        confirmLabel={t('rc3_demo_replace')}
        cancelLabel={t('mithril_projects_cancel')}
        onConfirm={() => {
          if (picked) void upload(picked);
          setPicked(null);
        }}
      />
    </div>
  );
}
