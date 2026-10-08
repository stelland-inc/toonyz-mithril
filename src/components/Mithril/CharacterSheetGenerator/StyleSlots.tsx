"use client";

import React, { useRef } from "react";
import { Upload, X, Check } from "lucide-react";
import { useLanguage } from "@/contexts/LanguageContext";
import { StyleSlot } from "./types";

interface StyleSlotsProps {
  slots: StyleSlot[];
  activeIndex: number | null;
  onUpload: (index: number, file: File) => void;
  onSelect: (index: number) => void;
  onDelete: (index: number) => void;
  disabled?: boolean;
}

/**
 * StyleSlots Component
 *
 * Displays 4 uploadable style reference slots for character generation.
 * Users can:
 * - Upload an image to any slot
 * - Select one slot as the active style reference
 * - Delete images from slots
 *
 * The active style is used as a reference for all character image generations.
 */
export const StyleSlots: React.FC<StyleSlotsProps> = ({
  slots,
  activeIndex,
  onUpload,
  onSelect,
  onDelete,
  disabled = false,
}) => {
  const { t } = useLanguage();
  const fileInputRefs = useRef<(HTMLInputElement | null)[]>([]);

  const handleFileChange = (index: number, e: React.ChangeEvent<HTMLInputElement>) => {
    const file = e.target.files?.[0];
    if (file) {
      onUpload(index, file);
    }
    // Reset input so the same file can be selected again
    e.target.value = "";
  };

  const handleSlotClick = (index: number) => {
    const slot = slots[index];
    if (slot.imageBase64 || slot.imageUrl) {
      // If slot has an image, select it
      onSelect(index);
    } else {
      // If slot is empty, trigger file upload
      fileInputRefs.current[index]?.click();
    }
  };

  const getImageSrc = (slot: StyleSlot): string | null => {
    if (slot.imageUrl) {
      return slot.imageUrl;
    }
    if (slot.imageBase64) {
      return slot.imageBase64.startsWith("data:")
        ? slot.imageBase64
        : `data:image/webp;base64,${slot.imageBase64}`;
    }
    return null;
  };

  return (
    <div className="space-y-2">
      <label className="block text-sm font-medium text-gray-700 dark:text-gray-300">
        {t("charsheet_style_slots_label")}
      </label>
      <p className="text-xs text-gray-500 dark:text-gray-400 mb-2">
        {t("charsheet_style_slots_hint")}
      </p>
      <div className="flex flex-wrap gap-2">
        {slots.map((slot, index) => {
          const imageSrc = getImageSrc(slot);
          const isActive = activeIndex === index;
          const hasImage = !!imageSrc;
          const slotLabel = slot.name || `${t("charsheet_style_slot_prefix")} ${index + 1}`;

          return (
            <div key={slot.id} className="relative group" title={slotLabel}>
              {/* Hidden file input */}
              <input
                ref={(el) => {
                  fileInputRefs.current[index] = el;
                }}
                type="file"
                accept="image/*"
                onChange={(e) => handleFileChange(index, e)}
                className="hidden"
                disabled={disabled}
              />

              {/* Slot container — compact fixed size instead of a full-width grid tile */}
              <div
                onClick={() => !disabled && handleSlotClick(index)}
                className={`
                  relative w-14 h-14 rounded-lg overflow-hidden cursor-pointer transition-all
                  ${
                    isActive
                      ? "ring-2 ring-[#619CD1] ring-offset-2 dark:ring-offset-gray-800"
                      : "border-2 border-dashed border-gray-300 dark:border-gray-600 hover:border-gray-400 dark:hover:border-gray-500"
                  }
                  ${disabled ? "opacity-50 cursor-not-allowed" : ""}
                `}
              >
                {hasImage ? (
                  <>
                    {/* Image */}
                    <img
                      src={imageSrc}
                      alt={slot.name}
                      className="w-full h-full object-cover"
                    />

                    {/* Active indicator */}
                    {isActive && (
                      <div className="absolute top-0.5 left-0.5 bg-[#619CD1] rounded-full p-0.5">
                        <Check className="w-2.5 h-2.5 text-white" />
                      </div>
                    )}

                    {/* Delete button (appears on hover) */}
                    {!disabled && (
                      <button
                        onClick={(e) => {
                          e.stopPropagation();
                          onDelete(index);
                        }}
                        className="absolute top-0.5 right-0.5 bg-red-500 hover:bg-red-600 rounded-full p-0.5 opacity-0 group-hover:opacity-100 transition-opacity"
                      >
                        <X className="w-2.5 h-2.5 text-white" />
                      </button>
                    )}

                    {/* Click to select overlay */}
                    {!isActive && !disabled && (
                      <div className="absolute inset-0 bg-black/0 hover:bg-black/20 transition-colors" />
                    )}
                  </>
                ) : (
                  // Empty slot — click to upload
                  <div className="w-full h-full flex items-center justify-center bg-gray-50 dark:bg-gray-800">
                    <Upload className="w-4 h-4 text-gray-400" />
                  </div>
                )}
              </div>
            </div>
          );
        })}
      </div>

      {/* No active style message */}
      {activeIndex === null && slots.some((s) => s.imageBase64 || s.imageUrl) && (
        <p className="text-xs text-yellow-600 dark:text-yellow-400 mt-2">
          {t("charsheet_style_select_hint")}
        </p>
      )}
    </div>
  );
};

/**
 * Helper to create empty style slots
 */
export const createEmptyStyleSlots = (): StyleSlot[] => {
  return Array.from({ length: 4 }, (_, index) => ({
    id: `style-slot-${index}`,
    name: `Style ${index + 1}`,
    imageBase64: "",
    imageUrl: undefined,
  }));
};

export default StyleSlots;