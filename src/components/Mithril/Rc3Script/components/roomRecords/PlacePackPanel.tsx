"use client";

import type { ReactNode } from "react";

import { Button } from "@/features/studio/StudioButton";
import { useLanguage } from "@/contexts/LanguageContext";
import { interpolate, type TranslationKey } from "@/lib/i18n";
import type { RoomPack, RoomPackKind, RoomPackView, RoomPage, RoomRecordSummary } from "@/lib/rc4/roomRecords";
import { TechnicalDetails } from "../DirectionReviewRail";
import { ORIGIN_KEY, objectName, objectsById, roomTitle } from "./roomWords";

/**
 * Slice 2: the place pack of a room record: the room's layout in metres, the doorways to the places it connects to,
 * the furniture placed in it, the story's spots, the items tied to Characters & Places, the backgrounds it is, and its
 * pictures (each with the camera it was taken from). Every entry is either your design or a suggestion, and each is
 * shown on its own to accept or remove (review H5). "Accept all" never accepts a picture: you look at each one and accept
 * it alone, which is your word that it shows the place, empty of people (review M1). Nothing here approves the room (the
 * decision bar does).
 */

const ROLE_KEY: Record<RoomPackView["role"], TranslationKey> = {
  master: "rc4_pack_role_master",
  view: "rc4_pack_role_view",
  plate: "rc4_pack_role_plate",
};

type Origin = "design" | "suggested";

interface PlacePackPanelProps {
  page: RoomPage;
  pack: RoomPack;
  records: RoomRecordSummary[];
  pending: boolean;
  busy: boolean;
  onDecide: (action: "accept" | "remove" | "accept_all", kind?: RoomPackKind, entryId?: string) => void;
  onSet: (kind: RoomPackKind, value: Record<string, unknown>) => void;
}

function size(polygon: number[][]): { w: string; d: string } {
  const xs = polygon.map((p) => p[0]);
  const ys = polygon.map((p) => p[1]);
  return { w: (Math.max(...xs) - Math.min(...xs)).toFixed(1), d: (Math.max(...ys) - Math.min(...ys)).toFixed(1) };
}

export function PlacePackPanel({ page, pack, records, pending, busy, onDecide, onSet }: PlacePackPanelProps) {
  const { t, language } = useLanguage();
  const decide = pending && !busy;
  const objects = objectsById(page);
  const placeName = (key: string) => {
    const found = records.find((r) => r.roomKey === key);
    return found ? roomTitle(found, t, language) : t("rc4_pack_place_unknown");
  };
  const chip = (origin: Origin) => (
    <span
      className={`rounded px-1.5 py-0.5 text-xs ${origin === "suggested" ? "border border-status-draft/40 text-status-draft" : "border border-line text-ink-muted"}`}
    >
      {t(ORIGIN_KEY[origin])}
    </span>
  );
  const actions = (kind: RoomPackKind, id: string, origin: Origin, acceptKey: TranslationKey = "rc4_pack_accept") =>
    decide ? (
      <span className="flex gap-1">
        {origin === "suggested" && (
          <Button size="sm" variant="secondary" onClick={() => onDecide("accept", kind, id)}>
            {t(acceptKey)}
          </Button>
        )}
        <Button size="sm" variant="ghost" onClick={() => onDecide("remove", kind, id)}>
          {t("rc4_pack_remove")}
        </Button>
      </span>
    ) : null;
  const row = (key: string, children: ReactNode, kind: RoomPackKind, id: string, origin: Origin) => (
    <li key={key} className="flex flex-wrap items-center gap-2" data-testid={`place-pack-${kind}`}>
      {children} {chip(origin)} {actions(kind, id, origin)}
    </li>
  );
  const room = pack.room;
  const picturesLeft = pack.views.filter((v) => v.origin === "suggested").length;
  return (
    <section className="space-y-3" data-testid="place-pack">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <h4 className="font-bold text-ink">{t("rc4_pack_title")}</h4>
        {pack.suggested > picturesLeft && decide && (
          <Button size="sm" onClick={() => onDecide("accept_all")}>
            {t("rc4_pack_accept_all")}
          </Button>
        )}
      </div>
      <p className="text-sm text-ink-muted">
        {pack.suggested > 0 ? interpolate(t("rc4_pack_left"), { n: String(pack.suggested) }) : t("rc4_pack_done")}
      </p>
      <div className="space-y-1" data-testid="place-pack-layout">
        <h5 className="font-semibold text-ink">{t("rc4_pack_layout")}</h5>
        {room ? (
          <ul className="text-sm text-ink">
            {row("room", interpolate(t("rc4_pack_size"), { ...size(room.polygon), h: room.height.toFixed(1) }), "room", "", room.origin)}
          </ul>
        ) : (
          <p className="text-sm text-ink-muted">{t("rc4_pack_no_layout")}</p>
        )}
      </div>
      {pack.openings.length > 0 && (
        <div className="space-y-1" data-testid="place-pack-doorways">
          <h5 className="font-semibold text-ink">{t("rc4_pack_doorways")}</h5>
          <ul className="space-y-1 text-sm text-ink">
            {pack.openings.map((o) =>
              row(
                o.openingId,
                <>
                  <span className="font-medium">{o.label}</span>
                  <span className="text-ink-muted">
                    {o.leadsTo === "outside"
                      ? t("rc4_pack_door_outside")
                      : interpolate(t("rc4_pack_door_to"), { place: placeName(o.leadsTo) })}
                  </span>
                  {o.kind === "door" && (
                    <span className="text-ink-muted">
                      {t(o.swingInto == null ? "rc4_pack_opens_unknown" : o.swingInto === "here" ? "rc4_pack_opens_here" : "rc4_pack_opens_there")}
                    </span>
                  )}
                  {o.kind === "door" && decide && (
                    <Button
                      size="sm"
                      variant="ghost"
                      onClick={() => {
                        const { origin: _origin, at: _at, ...value } = o;
                        onSet("openings", { ...value, swingInto: o.swingInto === "here" ? o.leadsTo : "here" });
                      }}
                    >
                      {t("rc4_pack_swing_flip")}
                    </Button>
                  )}
                </>,
                "openings",
                o.openingId,
                o.origin
              )
            )}
          </ul>
        </div>
      )}
      {pack.objects.length > 0 && (
        <div className="space-y-1" data-testid="place-pack-furniture">
          <h5 className="font-semibold text-ink">{t("rc4_pack_furniture_title")}</h5>
          <ul className="space-y-1 text-sm text-ink">
            {pack.objects.map((o) =>
              row(
                o.objectId,
                <>
                  <span className="font-medium">{objectName(objects.get(o.objectId), language) || t("rc4_room_not_stated")}</span>
                  <span className="text-ink-muted">
                    {interpolate(t("rc4_pack_box"), {
                      w: (o.box[2] - o.box[0]).toFixed(1),
                      d: (o.box[3] - o.box[1]).toFixed(1),
                      h: (o.z[1] - o.z[0]).toFixed(1),
                    })}
                  </span>
                </>,
                "objects",
                o.objectId,
                o.origin
              )
            )}
          </ul>
        </div>
      )}
      {pack.zones.length > 0 && (
        <div className="space-y-1" data-testid="place-pack-spots">
          <h5 className="font-semibold text-ink">{t("rc4_pack_spots_title")}</h5>
          <ul className="space-y-1 text-sm text-ink">
            {pack.zones.map((z) =>
              row(
                z.zoneId,
                <span>
                  {z.label || t("rc4_pack_spot_unnamed")}
                  {z.leadsTo ? <span className="text-ink-muted"> · {interpolate(t("rc4_pack_spot_in"), { place: placeName(z.leadsTo) })}</span> : null}
                </span>,
                "zones",
                z.zoneId,
                z.origin
              )
            )}
          </ul>
        </div>
      )}
      {(pack.items.length > 0 || pack.bindings.length > 0) && (
        <div className="space-y-1" data-testid="place-pack-links">
          <h5 className="font-semibold text-ink">{t("rc4_pack_links_title")}</h5>
          <ul className="space-y-1 text-sm text-ink">
            {pack.items.map((i) =>
              row(
                `item:${i.objectId}`,
                interpolate(t("rc4_pack_item_link"), { name: objectName(objects.get(i.objectId), language) || t("rc4_room_not_stated") }),
                "items",
                i.objectId,
                i.origin
              )
            )}
            {pack.bindings.map((b) => row(`bg:${b.assetId}`, t("rc4_pack_binding_row"), "bindings", b.assetId, b.origin))}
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
                {actions("views", view.viewId, view.origin, "rc4_pack_accept_picture")}
              </li>
            ))}
          </ul>
        )}
      </div>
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
