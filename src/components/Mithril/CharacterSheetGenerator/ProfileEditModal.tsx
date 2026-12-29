"use client";

import { isAdultProject } from "../config/projectTypes";
import { withAdultHeader } from "@/lib/ai/adultRequest";
import React, { useState, useRef } from "react";
import { X, Loader2, Sparkles } from "lucide-react";
import { useLanguage } from "@/contexts/LanguageContext";

import { useProject } from "@/contexts/ProjectContext";
import { recordPromptProvenance } from "../services/firestore";
import { Dialog, DialogContent, DialogHeader, DialogTitle } from "@/components/shadcnUI/Dialog";

interface ProfileEditModalProps {
  isOpen: boolean;
  onClose: () => void;
  originalImage: string; // base64 or URL
  characterName: string;
  onSave: (editedImageBase64: string) => void;
  styleReferenceBase64?: string;
  customApiKey?: string;
}

/**
 * ProfileEditModal Component
 *
 * A modal for editing profile images with AI:
 * - View the original image
 * - Enter a prompt describing the desired change
 * - AI generates the edited image while preserving the character
 */
export const ProfileEditModal: React.FC<ProfileEditModalProps> = ({
  isOpen,
  onClose,
  originalImage,
  characterName,
  onSave,
  styleReferenceBase64,
  customApiKey,
}) => {
  const { t } = useLanguage();
  const { currentProjectId, currentProject } = useProject();
  const isAdult = isAdultProject(currentProject);
  const [editPrompt, setEditPrompt] = useState("");
  const [isProcessing, setIsProcessing] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const imgRef = useRef<HTMLImageElement>(null);

  // Reset state when modal opens/closes
  React.useEffect(() => {
    if (isOpen) {
      setEditPrompt("");
      setError(null);
    }
  }, [isOpen]);

  // Convert image to base64 for API submission
  const getImageAsBase64 = async (): Promise<string> => {
    // If already base64, extract and return
    if (originalImage.startsWith("data:")) {
      return originalImage.split(",")[1];
    }
    if (!originalImage.startsWith("http://") && !originalImage.startsWith("https://")) {
      // Raw base64 string
      return originalImage;
    }

    // For URLs, use the image proxy
    const response = await fetch(`/api/image-proxy?url=${encodeURIComponent(originalImage)}`);
    if (!response.ok) {
      throw new Error(t("charsheet_edit_error_load"));
    }
    const data = await response.json();
    if (!data.base64) {
      throw new Error(t("charsheet_edit_error_convert"));
    }
    return data.base64;
  };

  // Handle edit submission
  const handleSubmit = async () => {
    if (!editPrompt.trim()) {
      setError(t("charsheet_edit_prompt_required"));
      return;
    }

    setIsProcessing(true);
    setError(null);

    try {
      const imageBase64 = await getImageAsBase64();

      const response = await fetch("/api/generate_character_sheet/edit-profile", {
        method: "POST",
        headers: withAdultHeader({ "Content-Type": "application/json" }, isAdult),
        body: JSON.stringify({
          originalImageBase64: imageBase64,
          editPrompt: editPrompt.trim(),
          styleReferenceBase64,
          customApiKey,
        }),
      });

      const data = await response.json();

      if (!response.ok) {
        throw new Error(data.error || t("charsheet_edit_error_failed"));
      }

      // #712 — direct routes are the pipeline's only unversioned edge
      // (logAICall is a prod no-op). Best-effort inside the helper.
      if (currentProjectId) {
        await recordPromptProvenance(currentProjectId, data.promptProvenance);
      }

      if (data.imageBase64) {
        onSave(data.imageBase64);
        onClose();
      } else {
        throw new Error(t("charsheet_edit_error_no_image"));
      }
    } catch (err) {
      console.error("Edit profile error:", err);
      setError(err instanceof Error ? err.message : t("charsheet_edit_error_unexpected"));
    } finally {
      setIsProcessing(false);
    }
  };

  return (
    <Dialog open={isOpen} onOpenChange={(open) => { if (!open && !isProcessing) onClose(); }}>
      <DialogContent
        onEscapeKeyDown={(e) => { if (isProcessing) e.preventDefault(); }}
        className="max-w-2xl w-full max-h-[90vh] p-0 gap-0 flex flex-col overflow-hidden bg-gray-900 border-gray-700"
      >
        {/* Header */}
        <DialogHeader className="flex-row items-center justify-between space-y-0 px-4 py-3 border-b border-gray-700 text-left">
          <div>
            <DialogTitle className="text-lg font-bold text-white">{t("charsheet_edit_profile_title")}</DialogTitle>
            <p className="text-xs text-gray-400">{characterName}</p>
          </div>
          <button
            onClick={onClose}
            disabled={isProcessing}
            className="p-2 hover:bg-gray-800 rounded-lg transition-colors text-gray-400 hover:text-white disabled:opacity-50"
          >
            <X className="w-5 h-5" />
          </button>
        </DialogHeader>

        {/* Content */}
        <div className="flex-1 flex flex-col overflow-hidden p-4 gap-4">
          {/* Image Preview - using same approach as CharacterDetail */}
          <div className="flex-1 flex items-center justify-center bg-gray-950 rounded-lg overflow-hidden min-h-[300px]">
            <img
              ref={imgRef}
              src={originalImage}
              alt={`${characterName} ${t("charsheet_profile_alt")}`}
              className="max-w-full max-h-[50vh] object-contain rounded-lg"
            />
          </div>

          {/* Edit Prompt */}
          <div>
            <label className="block text-sm font-medium text-gray-300 mb-2">
              {t("charsheet_edit_prompt_label")}
            </label>
            <textarea
              value={editPrompt}
              onChange={(e) => setEditPrompt(e.target.value)}
              disabled={isProcessing}
              placeholder={t("charsheet_edit_prompt_placeholder")}
              className="w-full h-24 px-3 py-2 bg-gray-800 border border-gray-600 rounded-lg text-sm text-white placeholder-gray-500 focus:ring-[#619CD1] focus:border-[#619CD1] focus:outline-none resize-none disabled:opacity-50"
            />
            <p className="mt-1 text-xs text-gray-500">
              {t("charsheet_edit_prompt_hint")}
            </p>
          </div>

          {/* Error Display */}
          {error && (
            <div className="bg-red-900/30 border border-red-800 text-red-300 text-sm px-3 py-2 rounded-lg">
              {error}
            </div>
          )}

          {/* Submit Button */}
          <button
            onClick={handleSubmit}
            disabled={isProcessing || !editPrompt.trim()}
            className="w-full flex items-center justify-center gap-2 py-3 bg-[#619CD1] hover:bg-[#4A84BA] text-white font-bold rounded-lg transition-colors disabled:opacity-50 disabled:cursor-not-allowed"
          >
            {isProcessing ? (
              <>
                <Loader2 className="w-5 h-5 animate-spin" />
                {t("charsheet_processing")}
              </>
            ) : (
              <>
                <Sparkles className="w-5 h-5" />
                {t("charsheet_apply_edit")}
              </>
            )}
          </button>
        </div>
      </DialogContent>
    </Dialog>
  );
};

export default ProfileEditModal;