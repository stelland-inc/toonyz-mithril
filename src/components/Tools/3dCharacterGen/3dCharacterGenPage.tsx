"use client";

import dynamic from "next/dynamic";
import Image from "next/image";
import { useCallback, useRef } from "react";
import { use3dCharacterGen } from "./hooks/use3dCharacterGen";

const CharacterViewer = dynamic(() => import("./CharacterViewer"), {
  ssr: false,
  loading: () => <ViewerSkeleton />,
});

function ViewerSkeleton() {
  return (
    <div className="w-full h-full flex items-center justify-center bg-[#181818] rounded-xl">
      <div className="w-10 h-10 border-2 border-[#DB2777] border-t-transparent rounded-full animate-spin" />
    </div>
  );
}

function ProgressBar({ progress }: { progress: number }) {
  return (
    <div className="w-full bg-[#272727] rounded-full h-2">
      <div
        className="h-2 rounded-full bg-[#DB2777] transition-all duration-500"
        style={{ width: `${Math.round(progress * 100)}%` }}
      />
    </div>
  );
}

export default function ThreeDCharacterGenPage() {
  const {
    stage,
    job,
    uploadedImageUrl,
    error,
    handleImageUpload,
    handleSubmitGeneration,
    handleApprove,
    handleRegenerate,
    handleDownload,
    handleReset,
  } = use3dCharacterGen();

  const fileInputRef = useRef<HTMLInputElement>(null);

  const onFileChange = useCallback(
    async (e: React.ChangeEvent<HTMLInputElement>) => {
      const file = e.target.files?.[0];
      if (file) await handleImageUpload(file);
      e.target.value = "";
    },
    [handleImageUpload]
  );

  const onDrop = useCallback(
    async (e: React.DragEvent<HTMLDivElement>) => {
      e.preventDefault();
      const file = e.dataTransfer.files?.[0];
      if (file) await handleImageUpload(file);
    },
    [handleImageUpload]
  );

  return (
    <div className="min-h-screen bg-[#0F0F0F] text-[#E8E8E8] px-4 py-8">
      <div className="max-w-4xl mx-auto">
        {/* Header */}
        <div className="mb-8">
          <div className="flex items-center gap-3 mb-2">
            <div className="w-9 h-9 rounded-lg bg-[#DB2777]/10 flex items-center justify-center">
              <svg className="w-5 h-5 text-[#DB2777]" fill="none" viewBox="0 0 24 24" stroke="currentColor">
                <path strokeLinecap="round" strokeLinejoin="round" strokeWidth={1.5}
                  d="M21 7.5l-9-5.25L3 7.5m18 0l-9 5.25m9-5.25v9l-9 5.25M3 7.5l9 5.25M3 7.5v9l9 5.25m0-9v9" />
              </svg>
            </div>
            <h1 className="text-xl font-semibold">3D Character Generator</h1>
          </div>
          <p className="text-sm text-gray-400">
            Upload a character image to generate a rigged, animated 3D model.
          </p>
        </div>

        {/* ── idle ─────────────────────────────────────────────────── */}
        {(stage === "idle" || stage === "uploading") && (
          <div className="bg-[#211F21] border border-[#272727] rounded-xl p-6 space-y-6">
            {/* Dropzone */}
            <div
              onDrop={onDrop}
              onDragOver={(e) => e.preventDefault()}
              onClick={() => !uploadedImageUrl && fileInputRef.current?.click()}
              className={`border-2 border-dashed rounded-xl flex flex-col items-center justify-center gap-3 transition-colors ${
                uploadedImageUrl
                  ? "border-[#272727] cursor-default"
                  : "border-[#444] hover:border-[#DB2777] cursor-pointer"
              }`}
              style={{ minHeight: 220 }}
            >
              {stage === "uploading" ? (
                <div className="flex flex-col items-center gap-3 py-10">
                  <div className="w-8 h-8 border-2 border-[#DB2777] border-t-transparent rounded-full animate-spin" />
                  <span className="text-sm text-gray-400">Uploading image...</span>
                </div>
              ) : uploadedImageUrl ? (
                <div className="relative w-full h-52 rounded-lg overflow-hidden">
                  <Image
                    src={uploadedImageUrl}
                    alt="Uploaded character"
                    fill
                    className="object-contain"
                  />
                </div>
              ) : (
                <div className="flex flex-col items-center gap-2 py-10 text-center px-4">
                  <svg className="w-10 h-10 text-gray-500" fill="none" viewBox="0 0 24 24" stroke="currentColor">
                    <path strokeLinecap="round" strokeLinejoin="round" strokeWidth={1.5}
                      d="M3 16.5v2.25A2.25 2.25 0 005.25 21h13.5A2.25 2.25 0 0021 18.75V16.5m-13.5-9L12 3m0 0l4.5 4.5M12 3v13.5" />
                  </svg>
                  <p className="text-sm text-gray-400">
                    Drag & drop or <span className="text-[#DB2777]">browse</span> a PNG/JPG character image
                  </p>
                </div>
              )}
            </div>

            <input
              ref={fileInputRef}
              type="file"
              accept="image/png,image/jpeg,image/webp"
              className="hidden"
              onChange={onFileChange}
            />

            {uploadedImageUrl && (
              <div className="flex gap-3">
                <button
                  onClick={() => fileInputRef.current?.click()}
                  className="flex-1 py-2 rounded-lg border border-[#444] text-sm text-gray-300 hover:border-[#DB2777] hover:text-[#E8E8E8] transition-colors"
                >
                  Change Image
                </button>
                <button
                  onClick={handleSubmitGeneration}
                  className="flex-1 py-2 rounded-lg bg-[#DB2777] text-white text-sm font-medium hover:bg-[#BE185D] transition-colors"
                >
                  Generate 3D
                </button>
              </div>
            )}
          </div>
        )}

        {/* ── generating ───────────────────────────────────────────── */}
        {stage === "generating" && (
          <div className="bg-[#211F21] border border-[#272727] rounded-xl p-8 space-y-4 text-center">
            <div className="w-10 h-10 border-2 border-[#DB2777] border-t-transparent rounded-full animate-spin mx-auto" />
            <p className="text-sm font-medium">Generating 3D mesh...</p>
            <p className="text-xs text-gray-500">This usually takes ~1 minute</p>
            {job && (
              <div className="pt-2">
                <ProgressBar progress={job.progress} />
                <p className="text-xs text-gray-500 mt-1">{Math.round(job.progress * 100)}%</p>
              </div>
            )}
          </div>
        )}

        {/* ── quality_gate ─────────────────────────────────────────── */}
        {stage === "quality_gate" && job?.meshGlbUrl && (
          <div className="bg-[#211F21] border border-[#272727] rounded-xl p-6 space-y-4">
            <div>
              <h2 className="text-base font-semibold">Review 3D Mesh</h2>
              <p className="text-xs text-gray-400 mt-0.5">
                Inspect the mesh and approve to start rigging, or regenerate if it doesn&apos;t look right.
              </p>
            </div>

            <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
              {/* Source image */}
              {uploadedImageUrl && (
                <div className="relative h-72 rounded-lg overflow-hidden bg-[#181818]">
                  <Image
                    src={uploadedImageUrl}
                    alt="Source character"
                    fill
                    className="object-contain"
                  />
                  <span className="absolute bottom-2 left-2 text-xs text-gray-400 bg-black/50 px-2 py-0.5 rounded">
                    Source
                  </span>
                </div>
              )}

              {/* 3D viewer */}
              <div className="h-72 rounded-lg overflow-hidden bg-[#181818]">
                <CharacterViewer
                  glbUrl={job.meshGlbUrl}
                  animationIds={[]}
                />
              </div>
            </div>

            <div className="flex gap-3 pt-2">
              <button
                onClick={handleRegenerate}
                className="flex-1 py-2 rounded-lg border border-[#444] text-sm text-gray-300 hover:border-[#DB2777] hover:text-[#E8E8E8] transition-colors"
              >
                Regenerate
              </button>
              <button
                onClick={handleApprove}
                className="flex-1 py-2 rounded-lg bg-[#DB2777] text-white text-sm font-medium hover:bg-[#BE185D] transition-colors"
              >
                Approve &amp; Rig
              </button>
            </div>
          </div>
        )}

        {/* ── rigging ──────────────────────────────────────────────── */}
        {stage === "rigging" && (
          <div className="bg-[#211F21] border border-[#272727] rounded-xl p-8 space-y-4 text-center">
            <div className="w-10 h-10 border-2 border-[#DB2777] border-t-transparent rounded-full animate-spin mx-auto" />
            <p className="text-sm font-medium">Rigging &amp; animating...</p>
            <p className="text-xs text-gray-500">This usually takes ~30 seconds</p>
            {job && (
              <div className="pt-2">
                <ProgressBar progress={job.progress} />
                <p className="text-xs text-gray-500 mt-1">{Math.round(job.progress * 100)}%</p>
              </div>
            )}
          </div>
        )}

        {/* ── completed ────────────────────────────────────────────── */}
        {stage === "completed" && job?.finalGlbUrl && (
          <div className="bg-[#211F21] border border-[#272727] rounded-xl p-6 space-y-4">
            <div className="flex items-center justify-between">
              <div>
                <h2 className="text-base font-semibold">Rigged Character Ready</h2>
                <p className="text-xs text-gray-400 mt-0.5">
                  {job.animationIds.length > 0
                    ? `${job.animationIds.length} animations available`
                    : "No animations returned"}
                </p>
              </div>
              <span className="text-xs px-2 py-0.5 rounded-full bg-green-900/30 text-green-400 border border-green-800">
                Completed
              </span>
            </div>

            <div className="h-96 rounded-xl overflow-hidden bg-[#181818]">
              <CharacterViewer
                glbUrl={job.finalGlbUrl}
                animationIds={job.animationIds}
              />
            </div>

            <div className="flex gap-3 pt-2">
              <button
                onClick={handleReset}
                className="flex-1 py-2 rounded-lg border border-[#444] text-sm text-gray-300 hover:border-[#DB2777] hover:text-[#E8E8E8] transition-colors"
              >
                Generate Another
              </button>
              <button
                onClick={handleDownload}
                className="flex-1 py-2 rounded-lg bg-[#DB2777] text-white text-sm font-medium hover:bg-[#BE185D] transition-colors"
              >
                Download GLB
              </button>
            </div>
          </div>
        )}

        {/* ── error ────────────────────────────────────────────────── */}
        {stage === "error" && (
          <div className="bg-[#211F21] border border-red-900/50 rounded-xl p-6 space-y-4">
            <div className="flex items-start gap-3">
              <svg className="w-5 h-5 text-red-400 mt-0.5 shrink-0" fill="none" viewBox="0 0 24 24" stroke="currentColor">
                <path strokeLinecap="round" strokeLinejoin="round" strokeWidth={1.5}
                  d="M12 9v3.75m-9.303 3.376c-.866 1.5.217 3.374 1.948 3.374h14.71c1.73 0 2.813-1.874 1.948-3.374L13.949 3.378c-.866-1.5-3.032-1.5-3.898 0L2.697 16.126zM12 15.75h.007v.008H12v-.008z" />
              </svg>
              <div>
                <p className="text-sm font-medium text-red-400">Something went wrong</p>
                {error && <p className="text-xs text-gray-400 mt-1">{error}</p>}
              </div>
            </div>
            <button
              onClick={handleReset}
              className="w-full py-2 rounded-lg border border-[#444] text-sm text-gray-300 hover:border-[#DB2777] hover:text-[#E8E8E8] transition-colors"
            >
              Try Again
            </button>
          </div>
        )}
      </div>
    </div>
  );
}
