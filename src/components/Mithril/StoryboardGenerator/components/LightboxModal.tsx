"use client";

import React from "react";
import Image from "next/image";
import { useLanguage } from "@/contexts/LanguageContext";
import { phrase } from "@/utils/phrases";
import { isUrl } from "../utils/imageUtils";
import { Dialog, DialogContent, DialogHeader, DialogTitle } from "@/components/shadcnUI/Dialog";

interface LightboxModalProps {
  image: { base64: string; clipName: string };
  aspectRatio: "16:9" | "9:16";
  onClose: () => void;
}

export default function LightboxModal({ image, aspectRatio, onClose }: LightboxModalProps) {
  const { language, dictionary } = useLanguage();

  // Handle both S3 URLs and base64 strings
  const imageSrc = isUrl(image.base64)
    ? image.base64
    : `data:image/jpeg;base64,${image.base64}`;

  return (
    <Dialog open onOpenChange={(open) => { if (!open) onClose(); }}>
      <DialogContent
        closeOnOutsideClick
        showCloseButton
        className="max-w-[90vw] w-auto max-h-[90vh] p-0 gap-0 overflow-hidden bg-white dark:bg-gray-900 rounded-lg"
      >
        {/* Header with clip name */}
        <DialogHeader className="px-4 py-3 bg-gray-100 dark:bg-gray-800 border-b border-gray-200 dark:border-gray-700 text-left space-y-0">
          <DialogTitle className="text-sm font-medium text-gray-700 dark:text-gray-300">
            {phrase(dictionary, "table_clip", language)} {image.clipName}
          </DialogTitle>
        </DialogHeader>

        {/* Image container */}
        <div className="p-4">
          <div
            className={`relative ${aspectRatio === "9:16" ? "w-[50vh] max-w-[80vw]" : "w-[80vw] max-w-[1200px]"}`}
            style={{ aspectRatio: aspectRatio.replace(":", "/") }}
          >
            <Image
              src={imageSrc}
              alt={`Clip ${image.clipName}`}
              fill
              className="object-contain"
              unoptimized
            />
          </div>
        </div>
      </DialogContent>
    </Dialog>
  );
}
