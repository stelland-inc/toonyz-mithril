"use client";

import React, { useState, useEffect } from 'react';
import { Loader2, Download, ImageIcon, Sparkles } from 'lucide-react';
import { AssetManager } from './AssetManager';
import { uploadI2VStoryboardFrameImage, uploadI2VStoryboardAssetImage } from '../../services/s3/images';
import type { Scene, Continuity, Asset, AspectRatio } from './types';
import { Button } from '@/components/shadcnUI/Button';
import { Input } from '@/components/shadcnUI/Input';
import { Textarea } from '@/components/shadcnUI/Textarea';

// Helper to check if a string is a URL (not base64)
function isUrl(str: string): boolean {
  return str.startsWith('http://') || str.startsWith('https://');
}

// Helper to strip data URI prefix from base64
function getBase64(data: string): string {
  if (data.startsWith('data:')) {
    return data.split(',')[1] || data;
  }
  return data;
}

// Shot group color utility for alternating group colors (matching ImageGenerator)
const getSequenceColor = (index: number) => {
  const colors = [
    "border-l-cyan-500/50 bg-cyan-500/5",
    "border-l-purple-500/50 bg-purple-500/5",
    "border-l-amber-500/50 bg-amber-500/5",
    "border-l-emerald-500/50 bg-emerald-500/5",
    "border-l-rose-500/50 bg-rose-500/5",
    "border-l-blue-500/50 bg-blue-500/5",
  ];
  return colors[index % colors.length];
};

interface SubmitGenerateParams {
  sceneIndex: number;
  clipIndex: number;
  frameType: 'start' | 'end';
  prompt: string;
  referenceImageUrl?: string;
  assetImageUrls?: string[];
  aspectRatio?: '1:1' | '16:9' | '9:16';
}

interface SubmitRemixParams {
  sceneIndex: number;
  clipIndex: number;
  frameType: 'start' | 'end';
  prompt: string;
  originalImageUrl: string;
  originalContext: string;
  remixPrompt: string;
  assetImageUrls?: string[];
  aspectRatio?: '1:1' | '16:9' | '9:16';
}

interface GeneratorViewProps {
  scenes: Scene[];
  assets: Asset[];
  aspectRatio: AspectRatio;
  projectId: string;
  generatingFrames: Record<string, string>;
  onUpdateClip: (sIdx: number, cIdx: number, updatedClip: Continuity) => void;
  onAddAssets: (type: 'character' | 'background', files: FileList) => void;
  onUpdateAssetTags: (id: string, tags: string) => void;
  onDeleteAsset: (id: string) => void;
  onSubmitGenerate: (params: SubmitGenerateParams) => Promise<{ success: boolean; error?: string }>;
  onSubmitRemix: (params: SubmitRemixParams) => Promise<{ success: boolean; error?: string }>;
}

export const GeneratorView: React.FC<GeneratorViewProps> = ({
  scenes,
  assets,
  aspectRatio,
  projectId,
  generatingFrames,
  onUpdateClip,
  onAddAssets,
  onUpdateAssetTags,
  onDeleteAsset,
  onSubmitGenerate,
  onSubmitRemix,
}) => {

  return (
    <div className="flex flex-col lg:flex-row gap-6 w-full bg-gray-950 min-h-[600px]">
      {/* Left Sidebar: Asset Manager */}
      <div className="w-full lg:w-80 flex-shrink-0 h-auto lg:h-[calc(100vh-12rem)] overflow-y-auto no-scrollbar">
        <AssetManager
          assets={assets}
          onAddAssets={onAddAssets}
          onUpdateAssetTags={onUpdateAssetTags}
          onDeleteAsset={onDeleteAsset}
        />
      </div>

      {/* Right Content: Frame List */}
      <div className="flex-1 overflow-y-auto lg:h-[calc(100vh-12rem)] p-4 lg:p-6">
        {scenes.length === 0 ? (
          <div className="flex items-center justify-center h-full min-h-[400px]">
            <div className="text-center text-gray-500">
              <ImageIcon className="mx-auto h-16 w-16 opacity-30" />
              <p className="mt-4 text-sm font-bold">No scenes loaded</p>
              <p className="text-xs text-gray-600">
                Import a project or load from the previous stage
              </p>
            </div>
          </div>
        ) : (
          <div className="space-y-10 pt-4">
            {scenes.map((scene, sIdx) => (
              <SequenceGroup
                key={sIdx}
                sIdx={sIdx}
                scene={scene}
                assets={assets}
                aspectRatio={aspectRatio}
                projectId={projectId}
                generatingFrames={generatingFrames}
                onUpdateClip={onUpdateClip}
                onSubmitGenerate={onSubmitGenerate}
                onSubmitRemix={onSubmitRemix}
              />
            ))}
          </div>
        )}
      </div>
    </div>
  );
};

// Sequence group component (following ImageGenerator layout pattern)
const SequenceGroup: React.FC<{
  sIdx: number;
  scene: Scene;
  assets: Asset[];
  aspectRatio: AspectRatio;
  projectId: string;
  generatingFrames: Record<string, string>;
  onUpdateClip: (sIdx: number, cIdx: number, updatedClip: Continuity) => void;
  onSubmitGenerate: (params: SubmitGenerateParams) => Promise<{ success: boolean; error?: string }>;
  onSubmitRemix: (params: SubmitRemixParams) => Promise<{ success: boolean; error?: string }>;
}> = ({ sIdx, scene, assets, aspectRatio, projectId, generatingFrames, onUpdateClip, onSubmitGenerate, onSubmitRemix }) => {
  return (
    <div
      className={`p-5 rounded-2xl border-l-4 ${getSequenceColor(sIdx)} shadow-xl relative`}
    >
      {/* Sequence Badge */}
      <div className="absolute -top-3 left-6 px-3 py-1 bg-slate-800 text-slate-400 text-[10px] font-black rounded-full border border-slate-700 shadow-xl tracking-widest uppercase">
        Sequence {sIdx + 1}
      </div>

      {/* Scene Title */}
      {scene.sceneTitle && (
        <div className="mt-2 mb-4">
          <h2 className="text-lg font-bold text-gray-200 tracking-tight">
            {scene.sceneTitle}
          </h2>
        </div>
      )}

      {/* Frames List */}
      <div className="flex flex-col gap-6 mt-4">
        {scene.clips.map((clip, cIdx) => (
          <FrameCard
            key={cIdx}
            sIdx={sIdx}
            cIdx={cIdx}
            clip={clip}
            assets={assets}
            aspectRatio={aspectRatio}
            projectId={projectId}
            generatingFrames={generatingFrames}
            onUpdateClip={onUpdateClip}
            onSubmitGenerate={onSubmitGenerate}
            onSubmitRemix={onSubmitRemix}
          />
        ))}
      </div>
    </div>
  );
};

// Frame card component
const FrameCard: React.FC<{
  sIdx: number;
  cIdx: number;
  clip: Continuity;
  assets: Asset[];
  aspectRatio: AspectRatio;
  projectId: string;
  generatingFrames: Record<string, string>;
  onUpdateClip: (sIdx: number, cIdx: number, updatedClip: Continuity) => void;
  onSubmitGenerate: (params: SubmitGenerateParams) => Promise<{ success: boolean; error?: string }>;
  onSubmitRemix: (params: SubmitRemixParams) => Promise<{ success: boolean; error?: string }>;
}> = ({ sIdx, cIdx, clip, assets, aspectRatio, projectId, generatingFrames, onUpdateClip, onSubmitGenerate, onSubmitRemix }) => {
  const [loadingA, setLoadingA] = useState(false);
  const [loadingB, setLoadingB] = useState(false);
  const [remixOpenA, setRemixOpenA] = useState(false);
  const [remixOpenB, setRemixOpenB] = useState(false);
  const [remixPromptA, setRemixPromptA] = useState('');
  const [remixPromptB, setRemixPromptB] = useState('');
  const [remixLoadingA, setRemixLoadingA] = useState(false);
  const [remixLoadingB, setRemixLoadingB] = useState(false);
  const [imgErrorA, setImgErrorA] = useState(false);
  const [imgErrorB, setImgErrorB] = useState(false);

  // Clear local loading states when Firestore job status updates or completes
  useEffect(() => {
    const frameKeyA = `${sIdx}-${cIdx}-start`;
    const frameKeyB = `${sIdx}-${cIdx}-end`;
    const jobStatusA = generatingFrames[frameKeyA];
    const jobStatusB = generatingFrames[frameKeyB];

    // If frame A has a job status, ensure local loading is cleared (job is tracked by Firestore)
    if (jobStatusA && loadingA) {
      setLoadingA(false);
    }
    // If frame B has a job status, ensure local loading is cleared
    if (jobStatusB && loadingB) {
      setLoadingB(false);
    }
  }, [generatingFrames, sIdx, cIdx, loadingA, loadingB]);

  // Find all relevant assets by tags matching prompt content
  const findReferenceAssets = (prompt: string) => {
    if (!prompt) return [];
    const promptLower = prompt.toLowerCase();
    return assets.filter((asset) => {
      const tags = asset.tags.split(',').map((t) => t.trim().toLowerCase());
      return tags.some((tag) => tag && promptLower.includes(tag));
    });
  };

  const shouldUseMangaRef = (isEnd: boolean) => {
    if (!clip.referenceImage) return false;
    if (!clip.imagePromptEnd) return !isEnd;
    return !isEnd;
  };

  const handleGenerate = async (isEnd: boolean) => {
    isEnd ? setLoadingB(true) : setLoadingA(true);
    isEnd ? setImgErrorB(false) : setImgErrorA(false);
    try {
      const currentPrompt = isEnd ? (clip.imagePromptEnd || clip.imagePrompt) : clip.imagePrompt;
      const refAssets = findReferenceAssets(currentPrompt);
      const mangaRef = shouldUseMangaRef(isEnd) ? clip.referenceImage : undefined;

      // Upload asset images to S3 if they're base64
      const assetImageUrls: string[] = [];
      for (const asset of refAssets) {
        if (isUrl(asset.image)) {
          assetImageUrls.push(asset.image);
        } else {
          const url = await uploadI2VStoryboardAssetImage(
            projectId, asset.id, asset.tags.includes('bg') ? 'background' : 'character',
            getBase64(asset.image)
          );
          assetImageUrls.push(url);
        }
      }

      // Upload manga reference to S3 if it's base64
      let referenceImageUrl: string | undefined;
      if (mangaRef) {
        if (isUrl(mangaRef)) {
          referenceImageUrl = mangaRef;
        } else {
          referenceImageUrl = await uploadI2VStoryboardFrameImage(
            projectId, sIdx, cIdx, getBase64(mangaRef)
          );
        }
      }

      const result = await onSubmitGenerate({
        sceneIndex: sIdx,
        clipIndex: cIdx,
        frameType: isEnd ? 'end' : 'start',
        prompt: currentPrompt,
        referenceImageUrl,
        assetImageUrls,
        aspectRatio,
      });

      if (!result.success) {
        alert('Generation failed: ' + (result.error || 'Unknown error'));
        // Only reset loading on failure; on success, let Firestore subscription handle it
        isEnd ? setLoadingB(false) : setLoadingA(false);
      }
      // Note: On success, loading state will be controlled by generatingFrames (Firestore subscription)
    } catch (err) {
      alert('Generation failed: ' + (err instanceof Error ? err.message : 'Unknown error'));
      isEnd ? setLoadingB(false) : setLoadingA(false);
    }
  };

  const handleRunRemix = async (isEnd: boolean) => {
    const originalImg = isEnd ? clip.generatedImageEnd : clip.generatedImage;
    if (!originalImg) return;

    isEnd ? setRemixLoadingB(true) : setRemixLoadingA(true);
    isEnd ? setImgErrorB(false) : setImgErrorA(false);
    try {
      const remixPromptText = isEnd ? remixPromptB : remixPromptA;
      const currentContext = isEnd ? (clip.imagePromptEnd || clip.imagePrompt) : clip.imagePrompt;
      const refAssets = findReferenceAssets(currentContext);

      // Upload asset images to S3 if they're base64
      const assetImageUrls: string[] = [];
      for (const asset of refAssets) {
        if (isUrl(asset.image)) {
          assetImageUrls.push(asset.image);
        } else {
          const url = await uploadI2VStoryboardAssetImage(
            projectId, asset.id, asset.tags.includes('bg') ? 'background' : 'character',
            getBase64(asset.image)
          );
          assetImageUrls.push(url);
        }
      }

      // Upload original image to S3 if it's base64
      let originalImageUrl: string;
      if (isUrl(originalImg)) {
        originalImageUrl = originalImg;
      } else {
        originalImageUrl = await uploadI2VStoryboardFrameImage(
          projectId, sIdx, cIdx, getBase64(originalImg)
        );
      }

      const result = await onSubmitRemix({
        sceneIndex: sIdx,
        clipIndex: cIdx,
        frameType: isEnd ? 'end' : 'start',
        prompt: currentContext,
        originalImageUrl,
        originalContext: currentContext,
        remixPrompt: remixPromptText,
        assetImageUrls,
        aspectRatio,
      });

      if (!result.success) {
        alert('Remix failed: ' + (result.error || 'Unknown error'));
        // Only reset loading on failure; on success, let Firestore subscription handle it
        isEnd ? setRemixLoadingB(false) : setRemixLoadingA(false);
      }
      // Note: On success, loading state will be controlled by generatingFrames (Firestore subscription)
    } catch (err) {
      alert('Remix failed: ' + (err instanceof Error ? err.message : 'Unknown error'));
      isEnd ? setRemixLoadingB(false) : setRemixLoadingA(false);
    }
  };

  // Frame label format: Scene-Clip (e.g., "1-1A", "1-2B", "2-1")
  const clipLabel = `${sIdx + 1}-${cIdx + 1}`;
  const frameLabelA = clip.imagePromptEnd ? `${clipLabel}A` : clipLabel;
  const frameLabelB = clip.imagePromptEnd ? `${clipLabel}B` : null;

  const handlePromptChange = (val: string, isEnd: boolean) => {
    const updated = { ...clip };
    if (isEnd) updated.imagePromptEnd = val;
    else updated.imagePrompt = val;
    onUpdateClip(sIdx, cIdx, updated);
  };

  // Helper to determine aspect ratio style
  const getContainerAspectStyle = () => {
    if (aspectRatio === '16:9') return { aspectRatio: '16/9' };
    if (aspectRatio === '9:16') return { aspectRatio: '9/16' };
    if (aspectRatio === '1:1') return { aspectRatio: '1/1' };
    return { aspectRatio: '16/9' };
  };

  const renderFrameSection = (isEnd: boolean) => {
    const prompt = isEnd ? clip.imagePromptEnd : clip.imagePrompt;
    const generated = isEnd ? clip.generatedImageEnd : clip.generatedImage;
    const localLoading = isEnd ? loadingB : loadingA;
    const frameKey = `${sIdx}-${cIdx}-${isEnd ? 'end' : 'start'}`;
    const jobStatus = generatingFrames[frameKey];
    const loading = localLoading || !!jobStatus;
    const remixOpen = isEnd ? remixOpenB : remixOpenA;
    const setRemixOpen = isEnd ? setRemixOpenB : setRemixOpenA;
    const remixPrompt = isEnd ? remixPromptB : remixPromptA;
    const setRemixPrompt = isEnd ? setRemixPromptB : setRemixPromptA;
    const label = isEnd ? frameLabelB : frameLabelA;
    const subLabel = `#${sIdx + 1}-${String(cIdx + 1).padStart(2, '0')}${isEnd ? 'B' : frameLabelB ? 'A' : ''}`;

    const refAssets = findReferenceAssets(prompt || '');
    const colorRef = refAssets[0]?.image;
    const mangaRefToShow = shouldUseMangaRef(isEnd)
      ? clip.referenceImage
      : undefined;
    const referenceToShow = mangaRefToShow || colorRef;

    return (
      <div className="space-y-4 flex flex-col">

        {/* Image preview area */}
        <div
          style={getContainerAspectStyle()}
          className="w-full bg-gray-950 rounded-xl overflow-hidden border border-gray-800 flex items-center justify-center relative shadow-inner"
        >
          {loading && (
            <div className="absolute inset-0 bg-black/60 z-10 flex flex-col items-center justify-center gap-2">
              <Loader2 className="w-8 h-8 animate-spin text-cyan-400" />
              {jobStatus && (
                <span className="text-[10px] text-cyan-300/70 uppercase font-bold tracking-widest">
                  {jobStatus === 'pending' ? 'Queued' : jobStatus === 'preparing' ? 'Preparing' : jobStatus === 'generating' ? 'Generating' : jobStatus === 'uploading' ? 'Uploading' : jobStatus}
                </span>
              )}
            </div>
          )}
          {generated && !(isEnd ? imgErrorB : imgErrorA) ? (
            <img
              src={
                generated.startsWith('data:') || generated.startsWith('http')
                  ? generated
                  : `data:image/jpeg;base64,${generated}`
              }
              className="w-full h-full object-cover"
              alt="Generated"
              onError={() => isEnd ? setImgErrorB(true) : setImgErrorA(true)}
            />
          ) : referenceToShow && !(isEnd ? imgErrorB : imgErrorA) ? (
            <img
              src={
                referenceToShow.startsWith('data:') || referenceToShow.startsWith('http')
                  ? referenceToShow
                  : `data:image/jpeg;base64,${referenceToShow}`
              }
              className="w-full h-full object-cover opacity-30 blur-[1px]"
              alt="Reference"
              onError={() => isEnd ? setImgErrorB(true) : setImgErrorA(true)}
            />
          ) : (
            <div className="text-gray-700 flex flex-col items-center space-y-2">
              <ImageIcon className="w-8 h-8 opacity-20" />
              <span className="text-[10px] uppercase font-bold tracking-widest opacity-30">
                {(isEnd ? imgErrorB : imgErrorA) ? 'Failed to load' : 'Waiting'}
              </span>
            </div>
          )}
        </div>

        {/* Controls row */}
        <div className="flex justify-between items-center">
          <div className="flex items-center space-x-3">
            <span className="bg-cyan-900/40 text-cyan-400 font-black text-[10px] px-2 py-1 rounded border border-cyan-800/50 uppercase">
              {label}
            </span>
            <span className="text-yellow-500/80 font-mono text-[10px] font-bold">
              {subLabel}
            </span>
            {refAssets.length > 0 && (
              <span className="text-[8px] bg-indigo-900/30 text-indigo-300 px-1.5 py-0.5 rounded border border-indigo-800/40 uppercase font-black">
                {refAssets.length} Assets Found
              </span>
            )}
          </div>
          <div className="flex items-center space-x-2">
            <Button variant="ghost" className="h-auto w-auto p-1.5 hover:bg-gray-800 rounded-lg text-gray-600 transition-colors">
              <Download className="w-4 h-4" />
            </Button>
            <Button
              onClick={() => handleGenerate(isEnd)}
              disabled={loading}
              className="h-auto px-6 py-1.5 bg-[#619CD1] hover:bg-[#4A84BA] disabled:opacity-50 disabled:cursor-not-allowed text-white text-[10px] font-black rounded-lg transition-all shadow-lg active:scale-95 uppercase tracking-tighter"
            >
              {loading ? 'Processing...' : 'Generate'}
            </Button>
          </div>
        </div>

        {/* Image prompt textarea */}
        <div className="space-y-1">
          <span className="text-[9px] font-black text-gray-600 uppercase tracking-widest">
            Image Prompt
          </span>
          <Textarea
            value={prompt || ''}
            onChange={(e) => handlePromptChange(e.target.value, isEnd)}
            className="w-full p-3 bg-gray-950/50 border-gray-800 !text-[11px] text-gray-400 min-h-[60px] leading-relaxed focus-visible:ring-1 focus-visible:ring-cyan-500/50 resize-none"
          />
        </div>

        {/* Remix panel toggle */}
        {!remixOpen ? (
          <Button
            variant="ghost"
            onClick={() => setRemixOpen(true)}
            className="h-auto w-full py-2.5 bg-purple-900/20 hover:bg-purple-900/40 text-purple-400 text-[10px] font-black border border-purple-800/40 rounded-xl transition-all uppercase"
          >
            <Sparkles className="w-3 h-3 inline mr-1" />
            Open Remix / In-Between
          </Button>
        ) : (
          <div className="space-y-3 p-4 bg-purple-900/10 border border-purple-800/30 rounded-2xl">
            <Button
              onClick={() => setRemixOpen(false)}
              className="h-auto w-full py-2 bg-[#619CD1] hover:bg-[#4A84BA] text-white text-[10px] font-black rounded-lg transition-colors uppercase tracking-tight"
            >
              CLOSE REMIX PANEL
            </Button>
            <div className="space-y-2">
              <span className="text-[9px] font-black text-purple-400 uppercase tracking-widest">
                Remix Prompt
              </span>
              <Textarea
                value={remixPrompt}
                onChange={(e) => setRemixPrompt(e.target.value)}
                placeholder="Enter changes or in-between action..."
                className="w-full p-3 bg-gray-950 border-purple-800/40 rounded-xl !text-[11px] text-gray-200 focus-visible:ring-2 focus-visible:ring-purple-500 h-24 resize-none transition-all shadow-inner"
              />
              <Button
                onClick={() => handleRunRemix(isEnd)}
                disabled={!generated || loading}
                className="h-auto w-full py-2.5 bg-[#619CD1] hover:bg-[#4A84BA] text-white text-[10px] font-black rounded-lg transition-all disabled:opacity-30 justify-center gap-2 shadow-xl shadow-purple-900/20 uppercase tracking-tighter"
              >
                <span>{loading ? 'Processing...' : 'RUN REMIX'}</span>
              </Button>
            </div>
          </div>
        )}

        {/* Background info row */}
        <div className="flex gap-2 mt-auto">
          <div className="flex-1 flex items-center bg-gray-950/80 border border-gray-800 rounded-lg px-3 py-2 space-x-2">
            <span className="text-[9px] text-gray-600 font-black uppercase">
              BG
            </span>
            <Input
              type="text"
              value={clip.backgroundId}
              readOnly
              className="h-auto bg-transparent border-none !text-[11px] text-cyan-600/70 font-mono focus-visible:ring-0 w-full"
            />
          </div>
          <div className="flex items-center space-x-2 bg-gray-950/80 border border-gray-800 rounded-lg px-3">
            <span className="text-[10px] text-gray-700 font-black">Ref#</span>
          </div>
        </div>
      </div>
    );
  };

  return (
    <div className="bg-gray-900/40 border border-gray-800 rounded-3xl overflow-hidden shadow-2xl flex flex-col p-6 backdrop-blur-sm">
      {frameLabelB ? (
        // Dual frame layout (Start A + End B)
        <div className="flex flex-col lg:flex-row gap-6">
          <div className="flex-1 min-w-0">
            {renderFrameSection(false)}
          </div>
          <div className="flex-1 min-w-0 lg:border-l lg:border-gray-800/50 lg:pl-6">
            {renderFrameSection(true)}
          </div>
        </div>
      ) : (
        // Single frame layout
        <div className="max-w-2xl">
          {renderFrameSection(false)}
        </div>
      )}
    </div>
  );
};
