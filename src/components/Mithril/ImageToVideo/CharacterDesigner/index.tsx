"use client";

import { Check, AlertTriangle, ArrowLeft, RefreshCw } from 'lucide-react';
import { useMithril } from '../../MithrilContext';
import { useToast } from '@/hooks/use-toast';
import { getStageIdByKey } from '../../config/projectTypes';
import { useCharacterDesigner } from './useCharacterDesigner';
import CharacterRosterPanel from './CharacterRosterPanel';

const SpinnerIcon = ({ className }: { className?: string }) => (
  <svg className={`animate-spin ${className}`} xmlns="http://www.w3.org/2000/svg" fill="none" viewBox="0 0 24 24">
    <circle className="opacity-25" cx="12" cy="12" r="10" stroke="currentColor" strokeWidth="4" />
    <path className="opacity-75" fill="currentColor" d="M4 12a8 8 0 018-8V0C5.373 0 0 5.373 0 12h4zm2 5.291A7.962 7.962 0 014 12H0c0 3.042 1.135 5.824 3 7.938l3-2.647z" />
  </svg>
);

export default function CharacterDesigner() {
  const { currentProjectId, customApiKey, projectType, setCurrentStage } = useMithril();
  const { toast } = useToast();

  const {
    pages,
    isLoadingPages,
    hasCompletedPanels,
    needsTranscription,
    isExtractingCharacters,
    extractProgress,
    extractCharactersAll,
    hasOrphans,
    displayRoster,
    isMutating,
    isSuggestingPalette,
    artDirection,
    setArtDirection,
    renameCharacter,
    deleteCharacter,
    mergeCharacters,
    rePickReference,
    generateSheet,
    suggestPalette,
    updateColor,
  } = useCharacterDesigner({
    projectId: currentProjectId,
    customApiKey: customApiKey ?? undefined,
    toast,
  });

  const goToImageSplitter = () => {
    const stageId = getStageIdByKey(projectType, 'image-splitter');
    if (stageId !== undefined) void setCurrentStage(stageId);
  };

  if (isLoadingPages) {
    return (
      <div className="flex items-center justify-center h-64 text-gray-400">
        <SpinnerIcon className="w-6 h-6 mr-2" />
        Loading panels…
      </div>
    );
  }

  if (!hasCompletedPanels) {
    return (
      <div className="flex flex-col items-center justify-center h-64 text-center text-gray-500 gap-3">
        <p>No split panels found yet.</p>
        <button
          onClick={goToImageSplitter}
          className="inline-flex items-center gap-2 px-4 py-2 rounded bg-[#619CD1] hover:bg-[#4A84BA] text-white text-sm font-medium"
        >
          <ArrowLeft className="w-4 h-4" />
          Split panels first
        </button>
      </div>
    );
  }

  if (needsTranscription) {
    return (
      <div className="flex flex-col items-center justify-center h-64 text-center gap-3">
        <div className="flex items-center gap-2 text-amber-400">
          <AlertTriangle className="w-5 h-5" />
          <span className="font-semibold">Transcription required</span>
        </div>
        <p className="text-sm text-gray-400 max-w-md">
          Some panels have not been transcribed yet. Run Analyze &amp; Transcribe in the
          previous step before extracting characters.
        </p>
        <button
          onClick={goToImageSplitter}
          className="inline-flex items-center gap-2 px-4 py-2 rounded bg-[#619CD1] hover:bg-[#4A84BA] text-white text-sm font-medium"
        >
          <ArrowLeft className="w-4 h-4" />
          Go to Panel Splitter
        </button>
      </div>
    );
  }

  return (
    <div className="flex flex-col gap-4">
      <div className="flex items-center gap-3">
        <button
          onClick={() => void extractCharactersAll({ artDirection })}
          disabled={isExtractingCharacters}
          className="inline-flex items-center gap-2 px-4 py-2 rounded bg-blue-600 hover:bg-blue-700 disabled:bg-gray-700 disabled:text-gray-500 text-white text-sm font-bold shadow transition-colors"
        >
          {isExtractingCharacters ? (
            <>
              <SpinnerIcon className="w-4 h-4" />
              Extracting Characters{extractProgress ? ` (${extractProgress})` : ''}…
            </>
          ) : (
            <>
              <Check className="w-4 h-4" />
              {displayRoster.length > 0 ? 'Re-extract Characters' : 'Extract Characters'}
            </>
          )}
        </button>
      </div>

      {hasOrphans && (
        <div className="flex items-center gap-2 px-3 py-2 rounded bg-amber-500/10 border border-amber-500/30 text-amber-400 text-xs">
          <RefreshCw className="w-3.5 h-3.5 flex-shrink-0" />
          <span>Panels have changed since the last extraction. Re-extract characters to refresh the roster.</span>
        </div>
      )}

      <CharacterRosterPanel
        roster={displayRoster}
        isMutating={isMutating}
        pages={pages}
        artDirection={artDirection}
        onArtDirectionChange={setArtDirection}
        isSuggestingPalette={isSuggestingPalette}
        onSuggestCast={() => void suggestPalette()}
        onRerollCharacter={(id) => void suggestPalette({ characterId: id })}
        onUpdateColor={updateColor}
        onRename={renameCharacter}
        onDelete={deleteCharacter}
        onMerge={mergeCharacters}
        onRePickReference={rePickReference}
        onGenerateSheet={generateSheet}
      />
    </div>
  );
}
