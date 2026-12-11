"use client";

import { useEffect, useMemo, useState, type ReactNode } from "react";

import { Button } from "@/features/studio/StudioButton";
import { useLanguage } from "@/contexts/LanguageContext";
import { interpolate, type TranslationKey } from "@/lib/i18n";
import {
  fetchPackStaging,
  type RoomPack,
  type RoomPackDesign,
  type RoomPackEntry,
  type RoomPackKind,
  type RoomPackSetEntry,
  type RoomPackStaging,
  type RoomPackView,
  type RoomPage,
  type RoomRecordSummary,
} from "@/lib/rc4/roomRecords";
import { TechnicalDetails } from "../DirectionReviewRail";
import { PlanEditor, strip, type PlanSelection } from "./PlanEditor";
import { area, boxAt, bounds, centreOf, compass, footprint, nearestWall, renumberedWalls, round, sizeOf, touchesWall, walls, type Pt } from "./planGeometry";
import { ORIGIN_KEY, objectName, objectsById, roomTitle } from "./roomWords";

/**
 * World builder (owner brief 2026-12-10, section 7): the place pack as five views of one approved world: Overview (the
 * room in numbers and what is still missing), Layout (the metric plan and the selected thing's details), Objects (each
 * object's design: size, material, look, reference picture), Placement (where each instance stands, how it is turned
 * and mounted) and Background Views (each picture's camera and status). Facts are marked as your design, a suggestion,
 * missing, in conflict or stale; nothing here approves the room (the decision bar does).
 */

type Tab = "overview" | "layout" | "objects" | "placement" | "views";
const TABS: Tab[] = ["overview", "layout", "objects", "placement", "views"];
const CATEGORIES: RoomPackDesign["category"][] = ["furniture", "fixture", "structural", "prop", "decor"];
const KEY_CATEGORIES = new Set(["furniture", "fixture", "structural"]);

interface WorldBuilderProps {
  projectId: string;
  runId: string | null;
  page: RoomPage;
  pack: RoomPack;
  records: RoomRecordSummary[];
  editable: boolean;
  onSet: (kind: RoomPackKind, value: Record<string, unknown>, also?: RoomPackSetEntry[]) => void;
  onDecide: (action: "accept" | "remove", kind: RoomPackKind, entryId: string) => void;
  onConfirmView: (viewId: string) => void;
  review: ReactNode;
}

export function WorldBuilder({ projectId, runId, page, pack, records, editable, onSet, onDecide, onConfirmView, review }: WorldBuilderProps) {
  const { t, language } = useLanguage();
  const [tab, setTab] = useState<Tab>("overview");
  const [selected, setSelected] = useState<PlanSelection | null>(null);
  const [staging, setStaging] = useState<RoomPackStaging | null>(null);
  useEffect(() => {
    if (!runId) return;
    let live = true;
    fetchPackStaging(projectId, page.roomKey, runId).then((s) => live && setStaging(s)).catch(() => live && setStaging(null));
    return () => {
      live = false;
    };
  }, [projectId, page.roomKey, runId, page.decisions]);
  const objects = objectsById(page);
  const names = useMemo(() => Object.fromEntries([...objects.entries()].map(([id, o]) => [id, objectName(o, language)])), [objects, language]);
  const designs = pack.designs ?? [];
  const gaps = missingFacts(pack, names, t);

  return (
    <section className="space-y-3 rounded-xl border border-line p-3" data-testid="world-builder">
      <div role="tablist" aria-label={t("rc4_wb_title")} className="flex flex-wrap gap-1">
        {TABS.map((id) => (
          <button key={id} role="tab" type="button" aria-selected={tab === id} onClick={() => setTab(id)}
            className={`rounded-md px-3 py-1.5 text-sm ${tab === id ? "bg-brand/20 text-ink" : "text-ink-muted hover:text-ink"}`}
            data-testid={`wb-tab-${id}`}>
            {t(`rc4_wb_tab_${id}` as TranslationKey)}
          </button>
        ))}
      </div>
      {tab === "overview" && <Overview page={page} pack={pack} records={records} gaps={gaps} review={review} />}
      {tab === "layout" && (
        <div className="grid gap-3 lg:grid-cols-[minmax(0,2fr)_minmax(0,1fr)]">
          <PlanEditor pack={pack} roomKey={page.roomKey} names={names} records={records} staging={staging} editable={editable}
            selected={selected} onSelect={setSelected} onSet={onSet} />
          <Inspector pack={pack} selected={selected} names={names} records={records} staging={staging} editable={editable}
            onSet={onSet} onConfirmView={onConfirmView} />
        </div>
      )}
      {tab === "objects" && (
        <DesignsPanel pack={pack} designs={designs} names={names} editable={editable} onSet={onSet} onDecide={onDecide} />
      )}
      {tab === "placement" && (
        <div className="grid gap-3 lg:grid-cols-[minmax(0,2fr)_minmax(0,1fr)]">
          <PlanEditor pack={pack} roomKey={page.roomKey} names={names} records={records} staging={staging} editable={editable}
            selected={selected} onSelect={setSelected} onSet={onSet} />
          <div className="space-y-2">
            <PlacementList pack={pack} names={names} selected={selected} onSelect={setSelected} />
            <Inspector pack={pack} selected={selected} names={names} records={records} staging={staging} editable={editable}
              onSet={onSet} onConfirmView={onConfirmView} />
          </div>
        </div>
      )}
      {tab === "views" && <ViewsPanel pack={pack} editable={editable} onDecide={onDecide} onConfirmView={onConfirmView} />}
    </section>
  );
}

// --- what is missing -------------------------------------------------------------------------------------------------------

interface Gap {
  level: "missing" | "conflict" | "stale" | "suggested";
  text: string;
}

function missingFacts(pack: RoomPack, names: Record<string, string>, t: (k: TranslationKey) => string): Gap[] {
  const out: Gap[] = [];
  const designs = Object.fromEntries((pack.designs ?? []).map((d) => [d.designId, d]));
  if (!pack.room) out.push({ level: "missing", text: t("rc4_wb_gap_layout") });
  if (!pack.views.some((v) => v.role === "master")) out.push({ level: "missing", text: t("rc4_wb_gap_master") });
  for (const o of pack.objects) {
    const name = names[o.objectId] ?? t("rc4_room_not_stated");
    const design = o.designId ? designs[o.designId] : undefined;
    if (!design) out.push({ level: "missing", text: interpolate(t("rc4_wb_gap_design"), { name }) });
    else {
      if (!design.size) out.push({ level: "missing", text: interpolate(t("rc4_wb_gap_size"), { name }) });
      if (!design.reference && KEY_CATEGORIES.has(design.category)) out.push({ level: "missing", text: interpolate(t("rc4_wb_gap_reference"), { name }) });
      if (design.size) {
        const { w, d } = sizeOf(o.box);
        const h = o.z[1] - o.z[0];
        if (Math.abs(w - design.size.w) > 0.02 || Math.abs(d - design.size.d) > 0.02 || Math.abs(h - design.size.h) > 0.02) {
          out.push({ level: "conflict", text: interpolate(t("rc4_wb_gap_size_conflict"), { name }) });
        }
      }
    }
    if (o.rotation === null || o.rotation === undefined) out.push({ level: "missing", text: interpolate(t("rc4_wb_gap_orientation"), { name }) });
  }
  for (const id of pack.staleViews ?? []) {
    const view = pack.views.find((v) => v.viewId === id);
    out.push({ level: "stale", text: interpolate(t("rc4_wb_gap_stale_view"), { id: view ? viewWords(view, t) : t("rc4_pack_pictures") }) });
  }
  if (pack.suggested > 0) out.push({ level: "suggested", text: interpolate(t("rc4_pack_left"), { n: String(pack.suggested) }) });
  return out;
}

const GAP_STYLE: Record<Gap["level"], string> = {
  missing: "border-status-failed/40 text-status-failed",
  conflict: "border-status-failed/40 text-status-failed",
  stale: "border-status-draft/40 text-status-draft",
  suggested: "border-status-draft/40 text-status-draft",
};

// --- overview ----------------------------------------------------------------------------------------------------------------

function Overview({ page, pack, records, gaps, review }: { page: RoomPage; pack: RoomPack; records: RoomRecordSummary[]; gaps: Gap[]; review: ReactNode }) {
  const { t, language } = useLanguage();
  const room = pack.room;
  const b = room ? bounds(room.polygon as Pt[]) : null;
  const connected = pack.openings.map((o) => {
    const found = records.find((r) => r.roomKey === o.leadsTo);
    return `${o.label} → ${o.leadsTo === "outside" ? t("rc4_pack_f_outside") : found ? roomTitle(found, t, language) : t("rc4_pack_place_unknown")}`;
  });
  const decided = (pack.designs ?? []).filter((d) => d.origin === "design").length;
  const master = pack.views.find((v) => v.role === "master");
  return (
    <div className="grid gap-3 md:grid-cols-[minmax(0,3fr)_minmax(0,2fr)]" data-testid="wb-overview">
      <div className="space-y-2">
        {master ? (
          // eslint-disable-next-line @next/next/no-img-element
          <img src={master.imageRef} alt={t("rc4_pack_role_master")} className="aspect-video w-full rounded-md object-cover" />
        ) : (
          <p className="text-sm text-ink-muted">{t("rc4_wb_gap_master")}</p>
        )}
        {review}
      </div>
      <dl className="space-y-2 rounded-md border border-line p-3 text-sm" data-testid="wb-summary">
        <Row label={t("rc4_wb_name")}>{roomTitle(page, t, language)}</Row>
        <Row label={t("rc4_wb_size")}>
          {room && b ? interpolate(t("rc4_wb_size_value"), { w: (b.maxX - b.minX).toFixed(2), d: (b.maxY - b.minY).toFixed(2), a: area(room.polygon).toFixed(1), corners: String(room.polygon.length) }) : t("rc4_wb_unknown")}
        </Row>
        <Row label={t("rc4_wb_ceiling")}>{room ? `${room.height.toFixed(2)} m` : t("rc4_wb_unknown")}</Row>
        <Row label={t("rc4_wb_floor")}>{room?.floor || t("rc4_wb_unknown")}</Row>
        <Row label={t("rc4_wb_connected")}>{connected.length ? connected.join("; ") : t("rc4_wb_none")}</Row>
        <Row label={t("rc4_wb_objects_count")}>{interpolate(t("rc4_wb_objects_value"), { n: String(pack.objects.length), d: String(decided), all: String((pack.designs ?? []).length) })}</Row>
        <Row label={t("rc4_wb_views_count")}>{interpolate(t("rc4_wb_views_value"), { n: String(pack.views.length), s: String((pack.staleViews ?? []).length) })}</Row>
        <Row label={t("rc4_wb_status")}>{page.approved ? t("rc4_wb_status_approved") : t("rc4_wb_status_pending")}</Row>
        <div className="pt-1">
          <dt className="text-xs uppercase tracking-wide text-ink-muted">{t("rc4_wb_missing_title")}</dt>
          <dd>
            {gaps.length === 0 ? (
              <p className="text-status-completed">{t("rc4_wb_missing_none")}</p>
            ) : (
              <ul className="mt-1 space-y-1" data-testid="wb-gaps">
                {gaps.map((g, i) => (
                  <li key={i} className={`rounded border px-2 py-0.5 text-xs ${GAP_STYLE[g.level]}`} data-level={g.level}>
                    {t(`rc4_wb_level_${g.level}` as TranslationKey)} · {g.text}
                  </li>
                ))}
              </ul>
            )}
          </dd>
        </div>
      </dl>
    </div>
  );
}

function Row({ label, children }: { label: string; children: ReactNode }) {
  return (
    <div>
      <dt className="text-xs uppercase tracking-wide text-ink-muted">{label}</dt>
      <dd className="text-ink">{children}</dd>
    </div>
  );
}

// --- objects (designs) -------------------------------------------------------------------------------------------------------

function cm(m: number | undefined): string {
  return m === undefined ? "?" : String(Math.round(m * 100));
}

function DesignsPanel({ pack, designs, names, editable, onSet, onDecide }: {
  pack: RoomPack; designs: NonNullable<RoomPack["designs"]>; names: Record<string, string>; editable: boolean;
  onSet: WorldBuilderProps["onSet"]; onDecide: WorldBuilderProps["onDecide"];
}) {
  const { t } = useLanguage();
  const [editing, setEditing] = useState<string | null>(null);
  const placedBy = (id: string) => pack.objects.filter((o) => o.designId === id).map((o) => names[o.objectId] ?? o.objectId);
  const undesigned = pack.objects.filter((o) => !o.designId);
  return (
    <div className="space-y-3" data-testid="wb-objects">
      <ul className="grid gap-3 sm:grid-cols-2 xl:grid-cols-3">
        {designs.map((d) => (
          <li key={d.designId} className="space-y-1 rounded-md border border-line p-2" data-testid={`wb-design-${d.designId}`}>
            <Reference design={d} pack={pack} />
            <div className="flex flex-wrap items-center gap-1">
              <span className="font-semibold text-ink">{d.name}</span>
              <span className="rounded border border-line px-1 text-xs text-ink-muted">{t(`rc4_wb_cat_${d.category}` as TranslationKey)}</span>
              <span className={`rounded px-1.5 text-xs ${d.origin === "suggested" ? "border border-status-draft/40 text-status-draft" : "border border-line text-ink-muted"}`}>
                {t(ORIGIN_KEY[d.origin])}
              </span>
            </div>
            <p className="text-sm text-ink">
              {d.size ? interpolate(t("rc4_wb_dims_cm"), { w: cm(d.size.w), d: cm(d.size.d), h: cm(d.size.h) }) : <span className="text-status-failed">{t("rc4_wb_no_size")}</span>}
            </p>
            <p className="text-xs text-ink-muted">{[d.material, d.colour, d.look].filter(Boolean).join(" · ") || t("rc4_wb_no_words")}</p>
            {(d.front || d.back) && <p className="text-xs text-ink-muted">{interpolate(t("rc4_wb_front_back"), { front: d.front ?? "—", back: d.back ?? "—" })}</p>}
            <p className="text-xs text-ink-muted">{interpolate(t("rc4_wb_placed_as"), { names: placedBy(d.designId).join(", ") || t("rc4_wb_none") })}</p>
            {editable && (
              <div className="flex flex-wrap gap-1">
                {d.origin === "suggested" && <Button size="sm" variant="secondary" onClick={() => onDecide("accept", "designs", d.designId)}>{t("rc4_pack_accept")}</Button>}
                <Button size="sm" variant="ghost" onClick={() => setEditing(editing === d.designId ? null : d.designId)} data-testid={`wb-edit-${d.designId}`}>{t("rc4_wb_edit")}</Button>
                <Button size="sm" variant="ghost" onClick={() => onDecide("remove", "designs", d.designId)}>{t("rc4_pack_remove")}</Button>
              </div>
            )}
            {editing === d.designId && <DesignForm initial={d} pack={pack} onSave={(v) => { onSet("designs", { ...v }); setEditing(null); }} />}
          </li>
        ))}
      </ul>
      {undesigned.length > 0 && (
        <div className="space-y-1 rounded-md border border-status-failed/30 p-2" data-testid="wb-undesigned">
          <p className="text-sm text-status-failed">{t("rc4_wb_undesigned")}</p>
          <ul className="flex flex-wrap gap-2 text-sm">
            {undesigned.map((o) => (
              <li key={o.objectId}>
                {editable ? (
                  <Button size="sm" variant="outline" onClick={() => setEditing(`new:${o.objectId}`)}>
                    {interpolate(t("rc4_wb_define_design"), { name: names[o.objectId] ?? o.objectId })}
                  </Button>
                ) : (
                  names[o.objectId] ?? o.objectId
                )}
                {editing === `new:${o.objectId}` && (
                  <DesignForm pack={pack} objectId={o.objectId} initial={{ designId: `d_${o.objectId}`, name: names[o.objectId] ?? "", category: "furniture",
                    size: { w: round(sizeOf(o.box).w), d: round(sizeOf(o.box).d), h: round(o.z[1] - o.z[0]) }, material: null, colour: null,
                    look: null, front: null, back: null, reference: null }}
                    onSave={(v) => {
                      // review H2: the design and the placement that uses it are one change (two writes against the
                      // same version would have the second refused)
                      onSet("designs", { ...v }, [{ kind: "objects", value: { ...strip(o), designId: v.designId } }]);
                      setEditing(null);
                    }} />
                )}
              </li>
            ))}
          </ul>
        </div>
      )}
    </div>
  );
}

/** A design's reference: its own picture, or its crop cut from a picture of this place (drawn from that picture). */
function Reference({ design, pack }: { design: RoomPackDesign; pack: RoomPack }) {
  const { t } = useLanguage();
  const ref = design.reference;
  if (!ref) return <div className="flex aspect-video items-center justify-center rounded bg-black/30 text-xs text-status-failed">{t("rc4_wb_no_reference")}</div>;
  if (ref.kind === "picture") {
    // eslint-disable-next-line @next/next/no-img-element
    return <img src={ref.imageRef} alt={design.name} className="aspect-video w-full rounded object-cover" />;
  }
  const view = pack.views.find((v) => v.viewId === ref.viewId);
  const objectId = ref.objectId ?? pack.objects.find((o) => o.designId === design.designId)?.objectId;
  const crop = view && objectId ? view.crops?.[objectId] : undefined;
  if (!view || !crop || !view.size) return <div className="flex aspect-video items-center justify-center rounded bg-black/30 text-xs text-status-failed">{t("rc4_wb_no_reference")}</div>;
  const [x0, y0, x1, y1] = crop;
  const [W, H] = view.size;
  // exactly the crop box of the picture (in the picture's own pixels), letterboxed in the card
  return (
    <svg viewBox={`${x0} ${y0} ${x1 - x0} ${y1 - y0}`} preserveAspectRatio="xMidYMid meet" role="img" aria-label={design.name}
      className="aspect-video w-full rounded bg-black/30" data-testid={`wb-crop-${design.designId}`}>
      <clipPath id={`crop-${design.designId}`}>
        <rect x={x0} y={y0} width={x1 - x0} height={y1 - y0} />
      </clipPath>
      <image href={view.imageRef} x={0} y={0} width={W} height={H} clipPath={`url(#crop-${design.designId})`} />
    </svg>
  );
}

function DesignForm({ initial, pack, onSave, objectId }: { initial: RoomPackDesign; pack: RoomPack; onSave: (value: RoomPackDesign) => void; objectId?: string }) {
  const { t } = useLanguage();
  const [d, setD] = useState({
    name: initial.name, category: initial.category, w: cm(initial.size?.w), dd: cm(initial.size?.d), h: cm(initial.size?.h),
    material: initial.material ?? "", colour: initial.colour ?? "", look: initial.look ?? "", front: initial.front ?? "", back: initial.back ?? "",
    refKind: initial.reference?.kind ?? "", refValue: initial.reference ? (initial.reference.kind === "picture" ? initial.reference.imageRef : initial.reference.viewId) : "",
  });
  const text = (key: keyof typeof d, label: TranslationKey) => (
    <label className="flex flex-col text-xs text-ink-muted">
      {t(label)}
      <input className="mt-0.5 rounded border border-line bg-transparent p-1 text-sm text-ink" value={d[key]} onChange={(e) => setD({ ...d, [key]: e.target.value })} data-testid={`wb-design-${key}`} />
    </label>
  );
  const save = () => {
    const sizes = [d.w, d.dd, d.h].map((v) => Number(v) / 100);
    const size = sizes.every((v) => Number.isFinite(v) && v > 0) ? { w: sizes[0], d: sizes[1], h: sizes[2] } : null;
    // review M3: a crop names the object it cuts (this design's first placement cut in that picture)
    const cut = (viewId: string) => {
      const crops = pack.views.find((v) => v.viewId === viewId)?.crops ?? {};
      const own = initial.reference?.kind === "crop" ? initial.reference.objectId : undefined;
      return [own, objectId, ...pack.objects.filter((o) => o.designId === initial.designId).map((o) => o.objectId)]
        .find((id): id is string => !!id && id in crops);
    };
    const cutId = d.refKind === "crop" && d.refValue ? cut(d.refValue) : undefined;
    const reference = d.refKind === "picture" && d.refValue ? { kind: "picture" as const, imageRef: d.refValue }
      : d.refKind === "crop" && d.refValue ? { kind: "crop" as const, viewId: d.refValue, ...(cutId ? { objectId: cutId } : {}) } : null;
    const words = (v: string) => (v.trim() ? v.trim() : null);
    onSave({ designId: initial.designId, name: d.name.trim() || initial.designId, category: d.category, size, material: words(d.material),
      colour: words(d.colour), look: words(d.look), front: words(d.front), back: words(d.back), reference });
  };
  return (
    <div className="mt-1 grid grid-cols-2 gap-1 rounded border border-line p-2" data-testid="wb-design-form">
      {text("name", "rc4_pack_f_name")}
      <label className="flex flex-col text-xs text-ink-muted">
        {t("rc4_wb_category")}
        <select className="mt-0.5 rounded border border-line bg-transparent p-1 text-sm text-ink" value={d.category} onChange={(e) => setD({ ...d, category: e.target.value as RoomPackDesign["category"] })}>
          {CATEGORIES.map((c) => <option key={c} value={c}>{t(`rc4_wb_cat_${c}` as TranslationKey)}</option>)}
        </select>
      </label>
      {text("w", "rc4_wb_width_cm")}
      {text("dd", "rc4_wb_depth_cm")}
      {text("h", "rc4_wb_height_cm")}
      {text("material", "rc4_wb_material")}
      {text("colour", "rc4_wb_colour")}
      {text("look", "rc4_wb_look")}
      {text("front", "rc4_wb_front_word")}
      {text("back", "rc4_wb_back_word")}
      <label className="flex flex-col text-xs text-ink-muted">
        {t("rc4_wb_reference")}
        <select className="mt-0.5 rounded border border-line bg-transparent p-1 text-sm text-ink" value={d.refKind} onChange={(e) => setD({ ...d, refKind: e.target.value as "" | "picture" | "crop", refValue: "" })}>
          <option value="">{t("rc4_wb_none")}</option>
          <option value="crop">{t("rc4_wb_ref_crop")}</option>
          <option value="picture">{t("rc4_wb_ref_picture")}</option>
        </select>
      </label>
      {d.refKind === "crop" ? (
        <label className="flex flex-col text-xs text-ink-muted">
          {t("rc4_wb_ref_view")}
          <select className="mt-0.5 rounded border border-line bg-transparent p-1 text-sm text-ink" value={d.refValue} onChange={(e) => setD({ ...d, refValue: e.target.value })}>
            <option value="">{t("rc4_pack_import_pick")}</option>
            {pack.views.map((v) => <option key={v.viewId} value={v.viewId}>{viewWords(v, t)}</option>)}
          </select>
        </label>
      ) : d.refKind === "picture" ? text("refValue", "rc4_pack_f_address") : <span />}
      <div className="col-span-2">
        <Button size="sm" onClick={save} data-testid="wb-design-save">{t("rc4_pack_edit_save")}</Button>
      </div>
    </div>
  );
}

// --- placement ---------------------------------------------------------------------------------------------------------------

function PlacementList({ pack, names, selected, onSelect }: { pack: RoomPack; names: Record<string, string>; selected: PlanSelection | null; onSelect: (s: PlanSelection) => void }) {
  const { t } = useLanguage();
  return (
    <ul className="space-y-1 text-sm" data-testid="wb-placements">
      {pack.objects.map((o) => {
        const [cx, cy] = centreOf(o.box);
        const isSel = selected?.kind === "objects" && selected.id === o.objectId;
        return (
          <li key={o.objectId}>
            <button type="button" onClick={() => onSelect({ kind: "objects", id: o.objectId })}
              className={`w-full rounded px-2 py-1 text-left ${isSel ? "bg-brand/20" : "hover:bg-white/5"}`}>
              <span className="text-ink">{names[o.objectId] ?? o.objectId}</span>{" "}
              <span className="text-xs text-ink-muted">
                {interpolate(t("rc4_wb_at"), { x: cx.toFixed(2), y: cy.toFixed(2) })}
                {o.rotation !== null && o.rotation !== undefined ? ` · ${interpolate(t("rc4_wb_faces"), { dir: compass(o.rotation) })}` : ` · ${t("rc4_wb_no_orientation")}`}
                {o.z[0] > 0.05 ? ` · ${interpolate(t("rc4_wb_mounted"), { z: o.z[0].toFixed(2) })}` : ""}
              </span>
            </button>
          </li>
        );
      })}
    </ul>
  );
}

// --- the inspector ------------------------------------------------------------------------------------------------------------

function NumberField({ label, value, onChange, testId }: { label: string; value: string; onChange: (v: string) => void; testId: string }) {
  return (
    <label className="flex flex-col text-xs text-ink-muted">
      {label}
      <input className="mt-0.5 w-24 rounded border border-line bg-transparent p-1 text-sm text-ink" inputMode="decimal" value={value} onChange={(e) => onChange(e.target.value)} data-testid={testId} />
    </label>
  );
}

function Inspector({ pack, selected, names, records, staging, editable, onSet, onConfirmView }: {
  pack: RoomPack; selected: PlanSelection | null; names: Record<string, string>; records: RoomRecordSummary[];
  staging: RoomPackStaging | null; editable: boolean; onSet: WorldBuilderProps["onSet"]; onConfirmView: (id: string) => void;
}) {
  const { t, language } = useLanguage();
  const [f, setF] = useState<Record<string, string>>({});
  const [error, setError] = useState<string | null>(null);
  const key = selected ? `${selected.kind}:${"id" in selected ? selected.id : selected.index}` : "";
  useEffect(() => {
    setF({});
    setError(null);
  }, [key]);
  if (!selected) return <p className="text-sm text-ink-muted" data-testid="wb-inspector">{t("rc4_wb_select_hint")}</p>;
  const v = (k: string, fallback: string) => f[k] ?? fallback;
  const set = (k: string) => (value: string) => setF({ ...f, [k]: value });
  const num = (k: string, fallback: number) => Number(v(k, String(fallback)));
  const polygon = pack.room?.polygon ?? [];

  if (selected.kind === "objects") {
    const o = pack.objects.find((x) => x.objectId === selected.id);
    if (!o) return null;
    const designId = v("design", o.designId ?? "");
    const design = (pack.designs ?? []).find((d) => d.designId === designId);
    const [cx, cy] = centreOf(o.box);
    const size = design?.size ?? { w: sizeOf(o.box).w, d: sizeOf(o.box).d, h: o.z[1] - o.z[0] };
    // review M10: an older mounted object with no anchor reads as hung on its nearest wall, so a save is never refused
    // for an anchor without its wall
    // re-review N6: an older raised object reads as hung on a wall only when it touches one; otherwise from the ceiling
    // re-review L-b: the server's own rule (wall_errors): a turned footprint corner within 15 cm of the wall
    const touches = polygon.length >= 3 && o.z[0] > 0.05 && touchesWall(polygon, footprint(o.box, o.rotation), nearestWall(polygon, [cx, cy]));
    const anchorNow = o.anchor ?? (o.z[0] > 0.05 ? (touches ? "wall" : "ceiling") : "floor");
    const wallNow = o.wall ?? (anchorNow === "wall" && polygon.length >= 3 ? nearestWall(polygon, [cx, cy]) : null);
    const save = () => {
      const x = num("x", cx);
      const y = num("y", cy);
      const rot = v("rot", o.rotation === null || o.rotation === undefined ? "" : String(o.rotation)).trim();
      const z0 = num("z0", o.z[0]);
      const anchor = v("anchor", anchorNow);
      const wall = v("wall", wallNow === null ? "" : String(wallNow));
      // review Low: a facing that is not a number is said, never sent as "unknown"
      if (![x, y, z0].every(Number.isFinite) || (rot !== "" && !Number.isFinite(Number(rot)))) {
        setError(t("rc4_wb_number_needed"));
        return;
      }
      if (anchor === "wall" && wall === "") {
        setError(t("rc4_wb_wall_needed"));
        return;
      }
      setError(null);
      onSet("objects", { ...strip(o), designId: designId || null, box: boxAt(x, y, size.w, size.d),
        z: [round(anchor === "floor" ? 0 : z0), round((anchor === "floor" ? 0 : z0) + size.h)],
        rotation: rot === "" ? null : ((Number(rot) % 360) + 360) % 360, anchor, wall: anchor === "wall" ? Number(wall) : null });
    };
    return (
      <div className="space-y-2 rounded-md border border-line p-2" data-testid="wb-inspector">
        <h5 className="font-semibold text-ink">{names[o.objectId] ?? o.objectId}</h5>
        <label className="flex flex-col text-xs text-ink-muted">
          {t("rc4_wb_design_pick")}
          <select className="mt-0.5 rounded border border-line bg-transparent p-1 text-sm text-ink" value={designId} onChange={(e) => set("design")(e.target.value)} data-testid="wb-obj-design">
            <option value="">{t("rc4_wb_gap_design_short")}</option>
            {(pack.designs ?? []).map((d) => <option key={d.designId} value={d.designId}>{d.name}</option>)}
          </select>
        </label>
        <p className="text-xs text-ink-muted">
          {design ? interpolate(t("rc4_wb_design_size"), { name: design.name, w: cm(size.w), d: cm(size.d), h: cm(size.h) }) : t("rc4_wb_gap_design_short")}
        </p>
        <div className="flex flex-wrap gap-2">
          <NumberField label={t("rc4_wb_centre_x")} value={v("x", cx.toFixed(2))} onChange={set("x")} testId="wb-obj-x" />
          <NumberField label={t("rc4_wb_centre_y")} value={v("y", cy.toFixed(2))} onChange={set("y")} testId="wb-obj-y" />
          <NumberField label={t("rc4_wb_rotation")} value={v("rot", o.rotation === null || o.rotation === undefined ? "" : String(o.rotation))} onChange={set("rot")} testId="wb-obj-rot" />
          <NumberField label={t("rc4_wb_elevation")} value={v("z0", o.z[0].toFixed(2))} onChange={set("z0")} testId="wb-obj-z0" />
          <label className="flex flex-col text-xs text-ink-muted">
            {t("rc4_wb_anchor")}
            <select className="mt-0.5 rounded border border-line bg-transparent p-1 text-sm text-ink" value={v("anchor", anchorNow)} onChange={(e) => set("anchor")(e.target.value)} data-testid="wb-obj-anchor">
              {(["floor", "wall", "ceiling"] as const).map((a) => <option key={a} value={a}>{t(`rc4_wb_anchor_${a}` as TranslationKey)}</option>)}
            </select>
          </label>
          {v("anchor", anchorNow) === "wall" && (
            <label className="flex flex-col text-xs text-ink-muted">
              {t("rc4_wb_wall")}
              <select className="mt-0.5 rounded border border-line bg-transparent p-1 text-sm text-ink" value={v("wall", wallNow === null ? "" : String(wallNow))} onChange={(e) => set("wall")(e.target.value)} data-testid="wb-obj-wall">
                <option value="">{t("rc4_pack_import_pick")}</option>
                {walls(polygon).map((w) => <option key={w.index} value={w.index}>{interpolate(t("rc4_wb_wall_label"), { n: String(w.index + 1), m: w.length.toFixed(2), side: w.facing })}</option>)}
              </select>
            </label>
          )}
        </div>
        <p className="text-xs text-ink-muted">{t("rc4_wb_rotation_hint")}</p>
        {error && <p className="text-xs text-status-failed" role="alert" data-testid="wb-obj-error">{error}</p>}
        {editable && <Button size="sm" onClick={save} data-testid="wb-obj-save">{t("rc4_pack_edit_save")}</Button>}
      </div>
    );
  }
  if (selected.kind === "openings") {
    const o = pack.openings.find((x) => x.openingId === selected.id);
    if (!o) return null;
    const width = Math.hypot(o.span[1][0] - o.span[0][0], o.span[1][1] - o.span[0][1]);
    const hingeEnd = o.hinge && Math.abs(o.hinge[0] - o.span[1][0]) < 1e-6 && Math.abs(o.hinge[1] - o.span[1][1]) < 1e-6 ? "b" : "a";
    const save = () => {
      const w = num("w", width);
      const h = num("h", o.height);
      if (!(w > 0 && h > 0)) return;
      const mid = [(o.span[0][0] + o.span[1][0]) / 2, (o.span[0][1] + o.span[1][1]) / 2];
      const ux = (o.span[1][0] - o.span[0][0]) / (width || 1);
      const uy = (o.span[1][1] - o.span[0][1]) / (width || 1);
      const a = [round(mid[0] - (ux * w) / 2), round(mid[1] - (uy * w) / 2)];
      const b = [round(mid[0] + (ux * w) / 2), round(mid[1] + (uy * w) / 2)];
      const kind = v("kind", o.kind) as "door" | "arch";
      const leadsTo = v("to", o.leadsTo);
      const into = v("into", o.swingInto === "here" ? "here" : o.swingInto ? "there" : "");
      const staged = f.staging === undefined ? o.stagingIds : f.staging.split("\n").filter(Boolean);
      onSet("openings", { ...strip(o), kind, label: v("label", o.label).trim() || o.label, span: [a, b], height: h,
        hinge: kind === "arch" ? null : v("hinge", hingeEnd) === "b" ? b : a,
        swingInto: kind === "arch" || !into ? null : into === "here" ? "here" : leadsTo, leadsTo, stagingIds: staged });
    };
    return (
      <div className="space-y-2 rounded-md border border-line p-2" data-testid="wb-inspector">
        <h5 className="font-semibold text-ink">{o.label}</h5>
        <div className="flex flex-wrap gap-2">
          <label className="flex flex-col text-xs text-ink-muted">{t("rc4_pack_f_name")}
            <input className="mt-0.5 rounded border border-line bg-transparent p-1 text-sm text-ink" value={v("label", o.label)} onChange={(e) => set("label")(e.target.value)} />
          </label>
          <label className="flex flex-col text-xs text-ink-muted">{t("rc4_pack_f_kind")}
            <select className="mt-0.5 rounded border border-line bg-transparent p-1 text-sm text-ink" value={v("kind", o.kind)} onChange={(e) => set("kind")(e.target.value)}>
              <option value="door">{t("rc4_pack_kind_door")}</option>
              <option value="arch">{t("rc4_pack_kind_arch")}</option>
            </select>
          </label>
          <NumberField label={t("rc4_wb_width_m")} value={v("w", width.toFixed(2))} onChange={set("w")} testId="wb-door-w" />
          <NumberField label={t("rc4_pack_f_height")} value={v("h", o.height.toFixed(2))} onChange={set("h")} testId="wb-door-h" />
          <label className="flex flex-col text-xs text-ink-muted">{t("rc4_wb_hinge")}
            <select className="mt-0.5 rounded border border-line bg-transparent p-1 text-sm text-ink" value={v("hinge", hingeEnd)} onChange={(e) => set("hinge")(e.target.value)} data-testid="wb-door-hinge">
              <option value="a">{t("rc4_wb_hinge_a")}</option>
              <option value="b">{t("rc4_wb_hinge_b")}</option>
            </select>
          </label>
          <label className="flex flex-col text-xs text-ink-muted">{t("rc4_pack_f_opens")}
            <select className="mt-0.5 rounded border border-line bg-transparent p-1 text-sm text-ink" value={v("into", o.swingInto === "here" ? "here" : o.swingInto ? "there" : "")} onChange={(e) => set("into")(e.target.value)} data-testid="wb-door-into">
              <option value="">{t("rc4_pack_opens_unknown")}</option>
              <option value="here">{t("rc4_pack_opens_here")}</option>
              <option value="there">{t("rc4_pack_opens_there")}</option>
            </select>
          </label>
          <label className="flex flex-col text-xs text-ink-muted">{t("rc4_pack_f_leads")}
            <select className="mt-0.5 rounded border border-line bg-transparent p-1 text-sm text-ink" value={v("to", o.leadsTo)} onChange={(e) => set("to")(e.target.value)}>
              <option value="outside">{t("rc4_pack_f_outside")}</option>
              {records.map((r) => <option key={r.roomKey} value={r.roomKey}>{roomTitle(r, t, language)}</option>)}
            </select>
          </label>
          <fieldset className="flex flex-col text-xs text-ink-muted" data-testid="wb-door-staging">
            <legend>{t("rc4_wb_staging_door")}</legend>
            {/* review M10: a doorway may be several of the Direction's doors (each scene names its own) */}
            {!(staging?.doors ?? []).length && <span>{staging?.direction ? t("rc4_wb_none") : t("rc4_wb_no_direction")}</span>}
            {(() => {
              const chosen = f.staging === undefined ? o.stagingIds : f.staging.split("\n").filter(Boolean);
              const listed = new Set((staging?.doors ?? []).map((d) => d.stagingId));
              const kept = o.stagingIds.filter((id) => !listed.has(id));
              return (
                <>
                  {(staging?.doors ?? []).map((d) => (
                    <label key={d.stagingId} className="flex items-center gap-1 text-sm text-ink">
                      <input type="checkbox" checked={chosen.includes(d.stagingId)} data-testid={`wb-door-staging-${d.stagingId}`}
                        onChange={(e) => set("staging")((e.target.checked ? [...chosen, d.stagingId] : chosen.filter((x) => x !== d.stagingId)).join("\n"))} />
                      {d.label}
                    </label>
                  ))}
                  {kept.length > 0 && <span>{interpolate(t("rc4_wb_staging_kept"), { n: String(kept.length) })}</span>}
                </>
              );
            })()}
          </fieldset>
        </div>
        {editable && <Button size="sm" onClick={save} data-testid="wb-door-save">{t("rc4_pack_edit_save")}</Button>}
      </div>
    );
  }
  if (selected.kind === "zones") {
    const z = pack.zones.find((x) => x.zoneId === selected.id);
    if (!z) return null;
    const used = staging?.zones.find((s) => s.zoneId === z.zoneId);
    return (
      <div className="space-y-1 rounded-md border border-line p-2 text-sm" data-testid="wb-inspector">
        <h5 className="font-semibold text-ink">{z.label ?? t("rc4_pack_spot_unnamed")}</h5>
        {z.point && <p className="text-ink-muted">{interpolate(t("rc4_wb_at"), { x: z.point[0].toFixed(2), y: z.point[1].toFixed(2) })}</p>}
        <p className="text-ink-muted">{used ? interpolate(t("rc4_wb_spot_used"), { n: String(used.shots.length) }) : t("rc4_wb_spot_unused")}</p>
        <TechnicalDetails label={t("rc4_pack_technical")}>{z.zoneId}</TechnicalDetails>
      </div>
    );
  }
  if (selected.kind === "views") {
    const view = pack.views.find((x) => x.viewId === selected.id);
    if (!view) return null;
    return (
      <div className="space-y-1 rounded-md border border-line p-2 text-sm" data-testid="wb-inspector">
        {/* eslint-disable-next-line @next/next/no-img-element */}
        <img src={view.imageRef} alt={t("rc4_pack_pictures")} className="aspect-video w-full rounded object-cover" />
        <p className="text-ink">{viewWords(view, t)}</p>
        <ViewStatus view={view} stale={(pack.staleViews ?? []).includes(view.viewId)} />
        {editable && (pack.staleViews ?? []).includes(view.viewId) && (
          <Button size="sm" variant="secondary" onClick={() => onConfirmView(view.viewId)} data-testid="wb-view-confirm">{t("rc4_wb_confirm_view")}</Button>
        )}
      </div>
    );
  }
  const corner = polygon[selected.index];
  if (!corner || !pack.room) return null;
  return (
    <div className="space-y-2 rounded-md border border-line p-2" data-testid="wb-inspector">
      <h5 className="font-semibold text-ink">{interpolate(t("rc4_wb_corner"), { n: String(selected.index + 1) })}</h5>
      <div className="flex gap-2">
        <NumberField label="x (m)" value={v("cx", String(corner[0]))} onChange={set("cx")} testId="wb-corner-x" />
        <NumberField label="y (m)" value={v("cy", String(corner[1]))} onChange={set("cy")} testId="wb-corner-y" />
      </div>
      {editable && (
        <div className="flex gap-1">
          <Button size="sm" onClick={() => onSet("room", { ...strip(pack.room!), polygon: polygon.map((p, i) => (i === selected.index ? [num("cx", corner[0]), num("cy", corner[1])] : p)) })} data-testid="wb-corner-save">{t("rc4_pack_edit_save")}</Button>
          {polygon.length > 3 && (
            <Button size="sm" variant="ghost" onClick={() => {
              const next = polygon.filter((_, i) => i !== selected.index);
              onSet("room", { ...strip(pack.room!), polygon: next },
                renumberedWalls(pack.objects, next).map((o) => ({ kind: "objects" as const, value: { ...strip(o) } })));
            }} data-testid="wb-corner-remove">{t("rc4_pack_remove")}</Button>
          )}
        </div>
      )}
    </div>
  );
}

// --- background views ----------------------------------------------------------------------------------------------------------

function viewWords(v: RoomPackView, t: (k: TranslationKey) => string): string {
  return interpolate(t("rc4_wb_view_words"), { role: t(`rc4_pack_role_${v.role}` as TranslationKey), x: v.pose.x.toFixed(2), y: v.pose.y.toFixed(2),
    z: v.pose.z.toFixed(2), dir: compass(v.pose.yaw), fov: String(Math.round(v.pose.hfov)) });
}

function ViewStatus({ view, stale }: { view: RoomPackEntry<RoomPackView>; stale: boolean }) {
  const { t } = useLanguage();
  const key: TranslationKey = stale ? "rc4_wb_view_stale" : view.peopleCheck === "fail" ? "rc4_pack_people_fail" : view.origin === "suggested" ? "rc4_wb_view_suggested" : "rc4_wb_view_design";
  const tone = stale || view.peopleCheck === "fail" ? "text-status-failed" : view.origin === "suggested" ? "text-status-draft" : "text-status-completed";
  return <p className={`text-xs ${tone}`} data-testid={`wb-view-status-${view.viewId}`}>{t(key)}</p>;
}

function ViewsPanel({ pack, editable, onDecide, onConfirmView }: { pack: RoomPack; editable: boolean; onDecide: WorldBuilderProps["onDecide"]; onConfirmView: (id: string) => void }) {
  const { t } = useLanguage();
  const stale = new Set(pack.staleViews ?? []);
  return (
    <div className="space-y-2" data-testid="wb-views">
      <ul className="grid gap-3 sm:grid-cols-2 xl:grid-cols-3">
        {pack.views.map((v) => (
          <li key={v.viewId} className="space-y-1 rounded-md border border-line p-2">
            {/* eslint-disable-next-line @next/next/no-img-element */}
            <img src={v.imageRef} alt={t("rc4_pack_pictures")} className="aspect-video w-full rounded object-cover" />
            <p className="text-sm text-ink">{viewWords(v, t)}</p>
            <ViewStatus view={v} stale={stale.has(v.viewId)} />
            {editable && (
              <div className="flex flex-wrap gap-1">
                {v.origin === "suggested" && <Button size="sm" variant="secondary" onClick={() => onDecide("accept", "views", v.viewId)}>{t("rc4_pack_accept_picture")}</Button>}
                {stale.has(v.viewId) && <Button size="sm" variant="secondary" onClick={() => onConfirmView(v.viewId)}>{t("rc4_wb_confirm_view")}</Button>}
                <Button size="sm" variant="ghost" onClick={() => onDecide("remove", "views", v.viewId)}>{t("rc4_pack_remove")}</Button>
              </div>
            )}
          </li>
        ))}
      </ul>
      <p className="text-xs text-ink-muted">{t("rc4_wb_views_needed_hint")}</p>
    </div>
  );
}
