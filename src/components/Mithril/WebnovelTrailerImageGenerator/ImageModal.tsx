"use client";

import { Download } from "lucide-react";
import { useLanguage } from "@/contexts/LanguageContext";
import type { ImageModalProps } from "./types";
import { Dialog, DialogContent, DialogTitle } from "@/components/shadcnUI/Dialog";

export default function ImageModal({ isOpen, imageUrl, onClose }: ImageModalProps) {
  const { t } = useLanguage();

  const handleDownload = async () => {
    const response = await fetch(`/api/image-proxy?url=${encodeURIComponent(imageUrl)}`);
    const { base64, contentType } = await response.json();
    const byteArray = Uint8Array.from(atob(base64), (c) => c.charCodeAt(0));
    const blob = new Blob([byteArray], { type: contentType });
    const objectUrl = URL.createObjectURL(blob);
    const a = document.createElement("a");
    a.href = objectUrl;
    a.download = `image_${Date.now()}.png`;
    document.body.appendChild(a);
    a.click();
    document.body.removeChild(a);
    URL.revokeObjectURL(objectUrl);
  };

  return (
    <Dialog open={isOpen} onOpenChange={(open) => { if (!open) onClose(); }}>
      <DialogContent
        showCloseButton
        closeOnOutsideClick
        className="left-0 top-0 max-w-none w-screen h-screen translate-x-0 translate-y-0 p-0 gap-0 border-none bg-transparent shadow-none flex items-center justify-center"
      >
        <DialogTitle className="sr-only">{t("imagegen_modal_alt")}</DialogTitle>

        {/* Download Button */}
        <button
          onClick={handleDownload}
          className="absolute top-4 right-16 p-2 bg-white/10 hover:bg-white/20 rounded-full text-white transition-colors"
        >
          <Download className="w-6 h-6" />
        </button>

        {/* Image */}
        <img
          src={imageUrl}
          alt={t("imagegen_modal_alt")}
          className="max-w-[90vw] max-h-[90vh] object-contain rounded-lg shadow-2xl"
        />
      </DialogContent>
    </Dialog>
  );
}
