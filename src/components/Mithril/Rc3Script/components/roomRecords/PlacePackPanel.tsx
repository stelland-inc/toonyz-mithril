"use client";

import { Button } from "@/features/studio/StudioButton";
import { useLanguage } from "@/contexts/LanguageContext";
import { interpolate, type TranslationKey } from "@/lib/i18n";
import type { RoomPack, RoomPackKind, RoomPackView } from "@/lib/rc4/roomRecords";
import { TechnicalDetails } from "../DirectionReviewRail";
import { ORIGIN_KEY } from "./roomWords";

/**
 * Slice 2: the place pack of a room record: the room's layout in metres, the doorways to the places it connects to,
 * the story's spots placed in it, its pictures (each with the camera it was taken from) and the furniture tied to its
 * design. Every entry is either your design or a suggestion; the room can be approved only when nothing is left a
 * suggestion. Accepting makes a suggestion your design; nothing here approves the room (the decision bar does).
 */

const ROLE_KEY: Record<RoomPackView["role"], TranslationKey> = {
  master: "rc4_pack_role_master",
  view: "rc4_pack_role_view",
  plate: "rc4_pack_role_plate",
};

interface PlacePackPanelProps {
  pack: RoomPack;
  pending: boolean;
  busy: boolean;
  onDecide: (action: "accept" | "remove" | "accept_all", kind?: RoomPackKind, entryId?: string) => void;
}

function size(polygon: number[][]): { w: string; d: string } {
  const xs = polygon.map((p) => p[0]);
  const ys = polygon.map((p) => p[1]);
  return { w: (Math.max(...xs) - Math.min(...xs)).toFixed(1), d: (Math.max(...ys) - Math.min(...ys)).toFixed(1) };
}

export function PlacePackPanel({ pack, pending, busy, onDecide }: PlacePackPanelProps) {
  const { t } = useLanguage();
  const decide = pending && !busy;
  const chip = (origin: "design" | "suggested") => (
    <span className={`rounded px-1.5 py-0.5 text-xs ${origin === "suggested" ? "border border-status-draft/40 text-status-draft" : "border border-line text-ink-muted"}`}>
      {t(ORIGIN_KEY[origin])}
    </span>
  );
  const actions = (kind: RoomPackKind, id: string, origin: "design" | "suggested") =>
    decide ? (
      <span className="flex gap-1">
        {origin === "suggested" && (
          <Button size="sm" variant="secondary" onClick={() => onDecide("accept", kind, id)}>{t("rc4_pack_accept")}</Button>
        )}
        <Button size="sm" variant="ghost" onClick={() => onDecide("remove", kind, id)}>{t("rc4_pack_remove")}</Button>
      </span>
    ) : null;
  const room = pack.room;
  return (
    <section className="space-y-3" data-testid="place-pack">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <h4 className="font-bold text-ink">{t("rc4_pack_title")}</h4>
        {pack.suggested > 0 && decide && (
          <Button size="sm" onClick={() => onDecide("accept_all")}>{t("rc4_pack_accept_all")}</Button>
        )}
      </div>
      <p className="text-sm text-ink-muted">
        {pack.suggested > 0 ? interpolate(t("rc4_pack_left"), { n: String(pack.suggested) }) : t("rc4_pack_done")}
      </p>
      <div className="space-y-1" data-testid="place-pack-layout">
        <h5 className="font-semibold text-ink">{t("rc4_pack_layout")}</h5>
        {room ? (
          <p className="flex items-center gap-2 text-sm text-ink">
            {interpolate(t("rc4_pack_size"), { ...size(room.polygon), h: room.height.toFixed(1) })} {chip(room.origin)}
            {actions("room", "", room.origin)}
          </p>
        ) : (
          <p className="text-sm text-ink-muted">{t("rc4_pack_no_layout")}</p>
        )}
      </div>
      {pack.openings.length > 0 && (
        <div className="space-y-1" data-testid="place-pack-doorways">
          <h5 className="font-semibold text-ink">{t("rc4_pack_doorways")}</h5>
          <ul className="space-y-1 text-sm text-ink">
            {pack.openings.map((o) => (
              <li key={o.openingId} className="flex flex-wrap items-center gap-2">
                <span className="font-medium">{o.label}</span>
                <span className="text-ink-muted">{t(o.leadsTo === "outside" ? "rc4_pack_door_outside" : "rc4_pack_door_to_place")}</span>
                {o.swingInto ? <span className="text-ink-muted">{t(o.swingInto === "here" ? "rc4_pack_opens_here" : "rc4_pack_opens_there")}</span> : null}
                {chip(o.origin)} {actions("openings", o.openingId, o.origin)}
              </li>
            ))}
          </ul>
        </div>
      )}
      <div className="space-y-1" data-testid="place-pack-pictures">
        <h5 className="font-semibold text-ink">{t("rc4_pack_pictures")}</h5>
        {pack.views.length === 0 ? (
          <p className="text-sm text-ink-muted">{t("rc4_pack_no_pictures")}</p>
        ) : (
          <ul className="grid grid-cols-2 gap-2 md:grid-cols-3">
            {pack.views.map((view) => (
              <li key={view.viewId} className="space-y-1 rounded border border-line p-1.5" data-testid="place-pack-view">
                {/* eslint-disable-next-line @next/next/no-img-element */}
                <img src={view.imageRef} alt={t(ROLE_KEY[view.role])} className="aspect-video w-full rounded object-cover" />
                <div className="flex flex-wrap items-center gap-1 text-xs text-ink">
                  <span>{t(ROLE_KEY[view.role])}</span> {chip(view.origin)}
                </div>
                {view.peopleCheck === "fail" && <p className="text-xs text-status-failed">{t("rc4_pack_people_fail")}</p>}
                {actions("views", view.viewId, view.origin)}
              </li>
            ))}
          </ul>
        )}
      </div>
      <ul className="space-y-1 text-sm text-ink" data-testid="place-pack-counts">
        <li>{interpolate(t("rc4_pack_spots"), { n: String(pack.zones.length) })}</li>
        <li>{interpolate(t("rc4_pack_furniture"), { n: String(pack.objects.length) })}</li>
        <li>{interpolate(t("rc4_pack_items"), { n: String(pack.items.length) })}</li>
        <li>{interpolate(t("rc4_pack_bindings"), { n: String(pack.bindings.length) })}</li>
      </ul>
      <TechnicalDetails label={t("rc4_pack_technical")}>
        {[
          `frame ${pack.frameId}`,
          ...pack.zones.map((z) => `${z.zoneId} → ${z.leadsTo ?? "here"} (${z.origin})`),
          ...pack.openings.map((o) => `${o.openingId} → ${o.leadsTo} (${o.origin})`),
          ...pack.bindings.map((b) => `${b.assetId} (${b.origin})`),
          ...pack.items.map((i) => `${i.objectId} = ${i.itemId} (${i.origin})`),
        ].join("\n")}
      </TechnicalDetails>
    </section>
  );
}
