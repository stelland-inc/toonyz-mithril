"use client";

import React, { useState } from "react";
import {
  ArrowLeft,
  Crown,
  Image,
  Loader2,
  Download,
  Pencil,
} from "lucide-react";
import { Character, Mode } from "./types";
import type { MasterCharacterDocument } from "../services/firestore/types";
import { ModeManager } from "./ModeManager";
import { ProfileEditModal } from "./ProfileEditModal";

interface CharacterDetailProps {
  character: Character;
  onBack: () => void;
  onUpdateField: (field: keyof Character, value: string | boolean) => void;
  onGenerateProfile: () => void;
  onGenerateMasterSheet: (force?: boolean) => void;
  onGenerateAnimationSheet: () => void;
  onEditProfile: (editedImageBase64: string) => void;
  onAddMode: (mode: Omit<Mode, "id" | "imageBase64" | "imageUrl" | "isGenerating">) => void;
  onDeleteMode: (modeId: string) => void;
  onGenerateMode: (modeId: string) => void;
  onDetectModes: () => void;
  isDetectingModes?: boolean;
  disabled?: boolean;
  styleReferenceBase64?: string;
  customApiKey?: string;
  // Series linking (#551)
  seriesId?: string;
  masterCharacters?: MasterCharacterDocument[];
  onLinkMasterCharacter?: (masterCharacterId: string) => void;
  onPromoteToSeriesMaster?: () => void;
  isPromoting?: boolean;
}

/**
 * EditableField Component
 */
const EditableField: React.FC<{
  label: string;
  value: string;
  onChange: (value: string) => void;
  rows?: number;
  disabled?: boolean;
}> = ({ label, value, onChange, rows = 2, disabled }) => (
  <div>
    <label className="block text-xs font-medium text-gray-500 dark:text-gray-400 mb-1">
      {label}
    </label>
    <textarea
      value={value}
      onChange={(e) => onChange(e.target.value)}
      rows={rows}
      disabled={disabled}
      className="w-full px-2 py-1 text-sm bg-white dark:bg-gray-700 border border-gray-300 dark:border-gray-600 rounded focus:ring-[#619CD1] focus:border-[#619CD1] disabled:opacity-50"
    />
  </div>
);

/**
 * CharacterDetail Component
 *
 * Full detail view for a single character with:
 * - Profile image section (1:1)
 * - Master sheet section (16:9)
 * - All editable fields
 * - Modes section
 */
export const CharacterDetail: React.FC<CharacterDetailProps> = ({
  character,
  onBack,
  onUpdateField,
  onGenerateProfile,
  onGenerateMasterSheet,
  onGenerateAnimationSheet,
  onEditProfile,
  onAddMode,
  onDeleteMode,
  onGenerateMode,
  onDetectModes,
  isDetectingModes = false,
  disabled = false,
  styleReferenceBase64,
  customApiKey,
  seriesId,
  masterCharacters,
  onLinkMasterCharacter,
  onPromoteToSeriesMaster,
  isPromoting = false,
}) => {
  const [isEditModalOpen, setIsEditModalOpen] = useState(false);

  const getImageSrc = (
    base64?: string,
    url?: string
  ): string | null => {
    if (url) return url;
    if (base64) {
      return base64.startsWith("data:")
        ? base64
        : `data:image/webp;base64,${base64}`;
    }
    return null;
  };

  const profileSrc = getImageSrc(
    character.profileImageBase64,
    character.profileImageUrl
  );
  const masterSheetSrc = getImageSrc(
    character.masterSheetImageBase64 || character.imageBase64,
    character.masterSheetImageUrl || character.imageUrl
  );
  const animationSheetSrc = getImageSrc(
    character.animationSheetImageBase64,
    character.animationSheetImageUrl
  );

  const handleDownload = (imageSrc: string, filename: string) => {
    const link = document.createElement("a");
    link.href = imageSrc;
    link.download = filename;
    link.click();
  };

  return (
    <div className="space-y-6">
      {/* Header */}
      <div className="flex items-center gap-4">
        <button
          onClick={onBack}
          className="p-2 hover:bg-gray-100 dark:hover:bg-gray-800 rounded-lg transition-colors"
        >
          <ArrowLeft className="w-5 h-5" />
        </button>
        <div className="flex items-center gap-3 flex-1">
          {character.isProtagonist && (
            <Crown className="w-5 h-5 text-yellow-500 flex-shrink-0" />
          )}
          <input
            type="text"
            value={character.name}
            onChange={(e) => onUpdateField("name", e.target.value)}
            disabled={disabled}
            placeholder="Character name"
            className="text-xl font-bold text-gray-800 dark:text-gray-200 bg-transparent border-b-2 border-transparent hover:border-gray-300 focus:border-[#619CD1] focus:outline-none transition-colors px-1 py-0.5 min-w-0 flex-1 max-w-xs"
          />
          <select
            value={character.role}
            onChange={(e) => onUpdateField("role", e.target.value)}
            disabled={disabled}
            className="px-2 py-1 text-xs bg-gray-200 dark:bg-gray-700 border-0 rounded capitalize focus:ring-[#619CD1] focus:outline-none cursor-pointer"
          >
            <option value="unknown">Unknown</option>
            <option value="protagonist">Protagonist</option>
            <option value="antagonist">Antagonist</option>
            <option value="supporting">Supporting</option>
            <option value="minor">Minor</option>
          </select>
        </div>
      </div>

      <div className="grid grid-cols-1 lg:grid-cols-2 gap-6">
        {/* Left Column - Profile & Fields */}
        <div className="space-y-4">
          {/* Profile Image Section */}
          <div className="bg-gray-100 dark:bg-gray-800 rounded-lg p-4">
            <h3 className="text-sm font-medium text-gray-700 dark:text-gray-300 mb-3">
              Profile Image (1:1)
            </h3>
            <div className="relative aspect-square bg-gray-200 dark:bg-gray-700 rounded-lg overflow-hidden max-w-xs">
              {character.profileIsGenerating ? (
                <div className="absolute inset-0 flex items-center justify-center">
                  <Loader2 className="w-8 h-8 text-[#619CD1] animate-spin" />
                </div>
              ) : profileSrc ? (
                <>
                  <img
                    src={profileSrc}
                    alt={`${character.name} profile`}
                    className="w-full h-full object-cover"
                  />
                  {/* Overlay button */}
                  <div className="absolute bottom-2 right-2">
                    <button
                      onClick={() => handleDownload(profileSrc, `${character.name}-profile.png`)}
                      className="p-1.5 bg-black/50 hover:bg-black/70 rounded text-white"
                      title="Download"
                    >
                      <Download className="w-4 h-4" />
                    </button>
                  </div>
                </>
              ) : (
                <div className="absolute inset-0 flex flex-col items-center justify-center text-gray-400">
                  <Image className="w-8 h-8 mb-2" />
                  <span className="text-sm">No profile image</span>
                </div>
              )}
            </div>
            <div className="mt-3 flex gap-2 flex-wrap">
              <button
                onClick={onGenerateProfile}
                disabled={disabled || character.profileIsGenerating}
                className="flex items-center gap-2 px-4 py-2 bg-[#619CD1] text-white rounded-lg hover:bg-[#4A84BA] disabled:opacity-50 disabled:cursor-not-allowed"
              >
                <Image className="w-4 h-4" />
                {character.profileIsGenerating ? "Generating..." : profileSrc ? "Regenerate" : "Generate Profile"}
              </button>
              {profileSrc && (
                <button
                  onClick={() => setIsEditModalOpen(true)}
                  disabled={disabled || character.profileIsGenerating}
                  className="flex items-center gap-2 px-4 py-2 bg-gray-600 text-white rounded-lg hover:bg-gray-700 disabled:opacity-50 disabled:cursor-not-allowed"
                  title="Edit profile image with mask-based inpainting"
                >
                  <Pencil className="w-4 h-4" />
                  Edit
                </button>
              )}
            </div>
          </div>

          {/* Editable Fields */}
          <div className="space-y-3">
            <div className="grid grid-cols-3 gap-3">
              <div>
                <label className="block text-xs font-medium text-gray-500 dark:text-gray-400 mb-1">
                  Age
                </label>
                <input
                  type="text"
                  value={character.age}
                  onChange={(e) => onUpdateField("age", e.target.value)}
                  disabled={disabled}
                  className="w-full px-2 py-1 text-sm bg-white dark:bg-gray-700 border border-gray-300 dark:border-gray-600 rounded focus:ring-[#619CD1] focus:border-[#619CD1] disabled:opacity-50"
                />
              </div>
              <div>
                <label className="block text-xs font-medium text-gray-500 dark:text-gray-400 mb-1">
                  Gender
                </label>
                <input
                  type="text"
                  value={character.gender}
                  onChange={(e) => onUpdateField("gender", e.target.value)}
                  disabled={disabled}
                  className="w-full px-2 py-1 text-sm bg-white dark:bg-gray-700 border border-gray-300 dark:border-gray-600 rounded focus:ring-[#619CD1] focus:border-[#619CD1] disabled:opacity-50"
                />
              </div>
              <div>
                <label className="block text-xs font-medium text-gray-500 dark:text-gray-400 mb-1">
                  Protagonist
                </label>
                <label className="flex items-center gap-2 mt-1">
                  <input
                    type="checkbox"
                    checked={character.isProtagonist}
                    onChange={(e) => onUpdateField("isProtagonist", e.target.checked)}
                    disabled={disabled}
                    className="w-4 h-4 text-[#619CD1] rounded focus:ring-[#619CD1]"
                  />
                  <span className="text-sm text-gray-600 dark:text-gray-400">Yes</span>
                </label>
              </div>
            </div>

            <EditableField
              label="Traits (hair, eyes, features)"
              value={character.traits}
              onChange={(v) => onUpdateField("traits", v)}
              rows={2}
              disabled={disabled}
            />
            <EditableField
              label="Appearance"
              value={character.appearance}
              onChange={(v) => onUpdateField("appearance", v)}
              rows={3}
              disabled={disabled}
            />
            <EditableField
              label="Clothing"
              value={character.clothing}
              onChange={(v) => onUpdateField("clothing", v)}
              rows={2}
              disabled={disabled}
            />
            <EditableField
              label="Personality"
              value={character.personality}
              onChange={(v) => onUpdateField("personality", v)}
              rows={2}
              disabled={disabled}
            />
            <EditableField
              label="Background Story"
              value={character.backgroundStory}
              onChange={(v) => onUpdateField("backgroundStory", v)}
              rows={3}
              disabled={disabled}
            />
          </div>
        </div>

        {/* Right Column - Master Sheet & Modes */}
        <div className="space-y-4">
          {/* Master Sheet Section */}
          <div className="bg-gray-100 dark:bg-gray-800 rounded-lg p-4">
            <h3 className="text-sm font-medium text-gray-700 dark:text-gray-300 mb-3">
              Master Sheet (16:9)
            </h3>

            {/* Link to Character Master (series linking, #551) */}
            {seriesId && (
              <div className="mb-3">
                <label className="block text-xs font-medium text-gray-500 dark:text-gray-400 mb-1">
                  Link to Character Master
                </label>
                <select
                  value={character.masterCharacterId || ""}
                  onChange={(e) => onLinkMasterCharacter?.(e.target.value)}
                  disabled={disabled || !onLinkMasterCharacter}
                  className="w-full px-2 py-1 text-sm bg-white dark:bg-gray-700 border border-gray-300 dark:border-gray-600 rounded focus:ring-[#619CD1] focus:border-[#619CD1] disabled:opacity-50"
                >
                  <option value="">Not linked</option>
                  {(masterCharacters || []).map((master) => (
                    <option key={master.id} value={master.id}>
                      {master.name} ({master.id})
                    </option>
                  ))}
                </select>
                {character.identitySheetSource === "series" && (
                  <p className="text-xs text-green-600 dark:text-green-400 mt-1">
                    Using series identity sheet — shared across every project linked to this character.
                  </p>
                )}
                {character.masterCharacterId && character.identitySheetSource === "local" && masterSheetSrc && (
                  <p className="text-xs text-gray-500 dark:text-gray-400 mt-1">
                    Local sheet — not yet shared with the series. Promote it below so other episodes pick it up.
                  </p>
                )}
              </div>
            )}

            <div className="relative aspect-video bg-gray-200 dark:bg-gray-700 rounded-lg overflow-hidden">
              {character.masterSheetIsGenerating || character.isGenerating ? (
                <div className="absolute inset-0 flex items-center justify-center">
                  <Loader2 className="w-8 h-8 text-[#619CD1] animate-spin" />
                </div>
              ) : masterSheetSrc ? (
                <>
                  <img
                    src={masterSheetSrc}
                    alt={`${character.name} master sheet`}
                    className="w-full h-full object-cover"
                  />
                  {/* Series vs. local source indicator */}
                  {character.masterCharacterId && (
                    <div className="absolute top-2 left-2">
                      <span
                        className={`px-2 py-0.5 text-[10px] font-medium rounded ${
                          character.identitySheetSource === "series"
                            ? "bg-green-600/90 text-white"
                            : "bg-gray-600/90 text-white"
                        }`}
                      >
                        {character.identitySheetSource === "series" ? "Series" : "Local"}
                      </span>
                    </div>
                  )}
                  {/* Overlay button */}
                  <div className="absolute bottom-2 right-2">
                    <button
                      onClick={() => handleDownload(masterSheetSrc, `${character.name}-mastersheet.png`)}
                      className="p-1.5 bg-black/50 hover:bg-black/70 rounded text-white"
                      title="Download"
                    >
                      <Download className="w-4 h-4" />
                    </button>
                  </div>
                </>
              ) : (
                <div className="absolute inset-0 flex flex-col items-center justify-center text-gray-400">
                  <Image className="w-8 h-8 mb-2" />
                  <span className="text-sm">No master sheet</span>
                  {!profileSrc && (
                    <span className="text-xs mt-1 text-yellow-500">
                      Generate profile first
                    </span>
                  )}
                </div>
              )}
            </div>
            <div className="mt-3 flex gap-2 flex-wrap">
              <button
                onClick={() => onGenerateMasterSheet(character.identitySheetSource === "series")}
                disabled={
                  disabled ||
                  character.masterSheetIsGenerating ||
                  character.isGenerating ||
                  !profileSrc
                }
                className="flex items-center gap-2 px-4 py-2 bg-[#619CD1] text-white rounded-lg hover:bg-[#4A84BA] disabled:opacity-50 disabled:cursor-not-allowed"
                title={!profileSrc ? "Generate profile first" : ""}
              >
                <Image className="w-4 h-4" />
                {character.masterSheetIsGenerating || character.isGenerating
                  ? "Generating..."
                  : character.identitySheetSource === "series"
                  ? "Regenerate Anyway"
                  : masterSheetSrc
                  ? "Regenerate Master Sheet"
                  : "Generate Master Sheet"}
              </button>
              {character.masterCharacterId && seriesId && masterSheetSrc && character.identitySheetSource !== "series" && (
                <button
                  onClick={onPromoteToSeriesMaster}
                  disabled={disabled || isPromoting || character.masterSheetIsGenerating}
                  className="flex items-center gap-2 px-4 py-2 bg-green-600 text-white rounded-lg hover:bg-green-700 disabled:opacity-50 disabled:cursor-not-allowed"
                  title="Make this the shared identity sheet for the series"
                >
                  {isPromoting ? "Promoting..." : "Promote to Series Master"}
                </button>
              )}
            </div>
            {!profileSrc && (
              <p className="text-xs text-yellow-600 dark:text-yellow-400 mt-2">
                Profile image required for master sheet generation.
              </p>
            )}
          </div>

          {/* Animation Sheet Section (#552) — anchored on the resolved identity sheet */}
          <div className="bg-gray-100 dark:bg-gray-800 rounded-lg p-4">
            <h3 className="text-sm font-medium text-gray-700 dark:text-gray-300 mb-3">
              Animation Sheet (16:9)
            </h3>
            <div className="relative aspect-video bg-gray-200 dark:bg-gray-700 rounded-lg overflow-hidden">
              {character.animationSheetIsGenerating ? (
                <div className="absolute inset-0 flex items-center justify-center">
                  <Loader2 className="w-8 h-8 text-[#619CD1] animate-spin" />
                </div>
              ) : animationSheetSrc ? (
                <>
                  <img
                    src={animationSheetSrc}
                    alt={`${character.name} animation sheet`}
                    className="w-full h-full object-cover"
                  />
                  <div className="absolute bottom-2 right-2">
                    <button
                      onClick={() => handleDownload(animationSheetSrc, `${character.name}-animationsheet.png`)}
                      className="p-1.5 bg-black/50 hover:bg-black/70 rounded text-white"
                      title="Download"
                    >
                      <Download className="w-4 h-4" />
                    </button>
                  </div>
                </>
              ) : (
                <div className="absolute inset-0 flex flex-col items-center justify-center text-gray-400">
                  <Image className="w-8 h-8 mb-2" />
                  <span className="text-sm">No animation sheet</span>
                  {!masterSheetSrc && (
                    <span className="text-xs mt-1 text-yellow-500">
                      Generate master sheet first
                    </span>
                  )}
                </div>
              )}
            </div>
            <button
              onClick={onGenerateAnimationSheet}
              disabled={
                disabled ||
                character.animationSheetIsGenerating ||
                !masterSheetSrc
              }
              className="mt-3 flex items-center gap-2 px-4 py-2 bg-[#619CD1] text-white rounded-lg hover:bg-[#4A84BA] disabled:opacity-50 disabled:cursor-not-allowed"
              title={!masterSheetSrc ? "Generate master sheet first" : ""}
            >
              <Image className="w-4 h-4" />
              {character.animationSheetIsGenerating
                ? "Generating..."
                : animationSheetSrc
                ? "Regenerate Animation Sheet"
                : "Generate Animation Sheet"}
            </button>
            {!masterSheetSrc && (
              <p className="text-xs text-yellow-600 dark:text-yellow-400 mt-2">
                Master/identity sheet required for animation sheet generation.
              </p>
            )}
          </div>

          {/* Modes Section */}
          <div className="bg-gray-100 dark:bg-gray-800 rounded-lg p-4">
            <ModeManager
              characterId={character.id}
              characterName={character.name}
              modes={character.modes}
              masterSheetImage={masterSheetSrc}
              onAddMode={onAddMode}
              onDeleteMode={onDeleteMode}
              onGenerateMode={onGenerateMode}
              onDetectModes={onDetectModes}
              isDetecting={isDetectingModes}
              disabled={disabled}
            />
          </div>
        </div>
      </div>

      {/* Profile Edit Modal */}
      {profileSrc && (
        <ProfileEditModal
          isOpen={isEditModalOpen}
          onClose={() => setIsEditModalOpen(false)}
          originalImage={profileSrc}
          characterName={character.name}
          onSave={(editedImageBase64) => {
            onEditProfile(editedImageBase64);
            setIsEditModalOpen(false);
          }}
          styleReferenceBase64={styleReferenceBase64}
          customApiKey={customApiKey}
        />
      )}
    </div>
  );
};

export default CharacterDetail;