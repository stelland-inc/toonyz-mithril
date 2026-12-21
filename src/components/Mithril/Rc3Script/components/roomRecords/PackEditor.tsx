"use client";

import { useState, type ReactNode } from "react";

import { Button } from "@/features/studio/StudioButton";
import { useLanguage } from "@/contexts/LanguageContext";
import type { TranslationKey } from "@/lib/i18n";
import { fetchPackSources, type RoomPackBackground, type RoomPackKind, type RoomPage, type RoomRecordSummary } from "@/lib/rc4/roomRecords";
import { objectName, objectsById, roomTitle } from "./roomWords";

/**
 * Re-review R-1: you build a place pack by hand, without a measured layout: start it (a layout of its own, or the same
 * layout as a connected place, so their positions line up), then set its size, add a picture with the camera it was
 * taken from (one of this project's own pictures), add a doorway, place a piece of furniture. Positions are metres from
 * the layout's corner. Each entry you write is your design; the room still needs your approval.
 */

const num = (v: string) => (v.trim() === "" ? NaN : Number(v));
const ok = (...values: number[]) => values.every((v) => Number.isFinite(v));
const newId = (prefix: string) => `${prefix}_${Date.now().toString(36)}`;

function Field({ label, value, onChange, testId }: { label: string; value: string; onChange: (v: string) => void; testId: string }) {
  return (
    <label className="flex flex-col text-xs text-ink-muted">
      {label}
      <input
        className="mt-0.5 w-24 rounded border border-line bg-transparent p-1 text-sm text-ink"
        value={value}
        inputMode="decimal"
        onChange={(e) => onChange(e.target.value)}
        data-testid={testId}
      />
    </label>
  );
}

function Form({ title, children }: { title: string; children: ReactNode }) {
  return (
    <details className="rounded border border-line p-2">
      <summary className="cursor-pointer text-sm font-semibold text-ink">{title}</summary>
      <div className="mt-2 flex flex-wrap items-end gap-2">{children}</div>
    </details>
  );
}

interface PackEditorProps {
  projectId: string;
  page: RoomPage;
  records: RoomRecordSummary[];
  busy: boolean;
  onStart: (joinRoomKey?: string) => void;
  onSet: (kind: RoomPackKind, value: Record<string, unknown>) => void;
}

export function PackEditor({ projectId, page, records, busy, onStart, onSet }: PackEditorProps) {
  const { t, language } = useLanguage();
  const [join, setJoin] = useState("");
  const [backgrounds, setBackgrounds] = useState<RoomPackBackground[] | null>(null);
  const [bg, setBg] = useState("");
  const loadBackgrounds = async () => {
    try {
      setBackgrounds((await fetchPackSources(projectId)).backgrounds ?? []);
    } catch {
      setBackgrounds([]);
    }
  };
  const [f, setF] = useState<Record<string, string>>({});
  const v = (key: string) => f[key] ?? "";
  const set = (key: string) => (value: string) => setF({ ...f, [key]: value });
  const field = (key: string, label: TranslationKey) => <Field key={key} label={t(label)} value={v(key)} onChange={set(key)} testId={`pack-edit-${key}`} />;
  const others = records.filter((r) => r.roomKey !== page.roomKey);

  if (!page.pack) {
    return (
      <section className="space-y-2 rounded-md border border-line p-2" data-testid="pack-editor">
        <h5 className="font-semibold text-ink">{t("rc4_pack_start_title")}</h5>
        <label className="block text-sm text-ink">
          {t("rc4_pack_start_join")}
          <select className="mt-1 block w-full rounded border border-line bg-transparent p-1" value={join} onChange={(e) => setJoin(e.target.value)} data-testid="pack-edit-join">
            <option value="">{t("rc4_pack_start_own")}</option>
            {others.map((r) => (
              <option key={r.roomKey} value={r.roomKey}>
                {roomTitle(r, t, language)}
              </option>
            ))}
          </select>
        </label>
        <Button size="sm" disabled={busy} onClick={() => onStart(join || undefined)} data-testid="pack-edit-start">
          {t("rc4_pack_start_go")}
        </Button>
      </section>
    );
  }

  const size = () => {
    const [x, y, w, d, h] = ["sx", "sy", "sw", "sd", "sh"].map((k) => num(v(k) || (k === "sx" || k === "sy" ? "0" : "")));
    if (!ok(x, y, w, d, h)) return;
    onSet("room", { polygon: [[x, y], [x + w, y], [x + w, y + d], [x, y + d]], height: h });
  };
  const picture = () => {
    const [x, y, z, yaw, hfov] = ["px", "py", "pz", "pyaw", "phfov"].map((k) => num(v(k)));
    // A view drawn from further back than its camera: without this the record would say it shows less than it does.
    const back = v("pback").trim() ? num(v("pback")) : 0;
    if (!ok(x, y, z, yaw, hfov, back) || !v("pref").trim()) return;
    onSet("views", {
      viewId: newId("v"), imageRef: v("pref").trim(), baseImageRef: null, role: v("prole") || "view", faces: null,
      pose: { x, y, z, yaw, hfov, ...(back ? { back } : {}) }, size: null, crops: {}, lookOnly: false, peopleCheck: null,
    });
  };
  const doorway = () => {
    const [x1, y1, x2, y2, h] = ["dx1", "dy1", "dx2", "dy2", "dh"].map((k) => num(v(k)));
    const leadsTo = v("dto") || "outside";
    if (!ok(x1, y1, x2, y2, h) || !v("dname").trim()) return;
    const arch = v("dkind") === "arch";
    const into = v("dinto");
    onSet("openings", {
      openingId: newId("door"), objectId: null, kind: arch ? "arch" : "door", label: v("dname").trim(),
      span: [[x1, y1], [x2, y2]], height: h, hinge: arch ? null : [x1, y1],
      swingInto: arch || !into ? null : into === "here" ? "here" : leadsTo, leadsTo, stagingIds: [],
    });
  };
  const furniture = () => {
    const [x1, y1, x2, y2, h] = ["fx1", "fy1", "fx2", "fy2", "fh"].map((k) => num(v(k)));
    if (!ok(x1, y1, x2, y2, h) || !v("fobj")) return;
    // review H2: a placement rewritten here keeps its design, facing, anchor and wall (only its box and height change)
    const old = page.pack?.objects.find((o) => o.objectId === v("fobj"));
    const { origin: _o, at: _a, ...kept } = (old ?? {}) as Record<string, unknown>;
    onSet("objects", {
      ...kept, objectId: v("fobj"), box: [Math.min(x1, x2), Math.min(y1, y2), Math.max(x1, x2), Math.max(y1, y2)],
      // re-review N6: a raised object keeps its elevation (an older one with no anchor too)
      z: old && (old.anchor ? old.anchor !== "floor" : old.z[0] > 0.05) ? [old.z[0], old.z[0] + h] : [0, h],
    });
  };
  const objects = [...objectsById(page).values()];
  return (
    <section className="space-y-2" data-testid="pack-editor">
      <h5 className="font-semibold text-ink">{t("rc4_pack_edit_title")}</h5>
      <p className="text-xs text-ink-muted">{t("rc4_pack_edit_hint")}</p>
      <Form title={t("rc4_pack_edit_background")}>
        {backgrounds === null ? (
          <Button size="sm" variant="secondary" disabled={busy} onClick={() => void loadBackgrounds()} data-testid="pack-edit-bg-load">
            {t("rc4_pack_edit_background_load")}
          </Button>
        ) : backgrounds.length === 0 ? (
          <p className="text-sm text-ink-muted">{t("rc4_pack_edit_background_none")}</p>
        ) : (
          <>
            <select className="rounded border border-line bg-transparent p-1 text-sm text-ink" value={bg} onChange={(e) => setBg(e.target.value)} data-testid="pack-edit-bg">
              <option value="">{t("rc4_pack_import_pick")}</option>
              {backgrounds.map((b) => (
                <option key={b.assetId} value={b.assetId}>{b.name || t("rc4_pack_place_unknown")}</option>
              ))}
            </select>
            <Button size="sm" disabled={busy || !bg} onClick={() => onSet("bindings", { assetId: bg })} data-testid="pack-edit-bg-save">
              {t("rc4_pack_edit_save")}
            </Button>
          </>
        )}
      </Form>
      <Form title={t("rc4_pack_edit_size")}>
        {field("sx", "rc4_pack_f_x")}
        {field("sy", "rc4_pack_f_y")}
        {field("sw", "rc4_pack_f_width")}
        {field("sd", "rc4_pack_f_depth")}
        {field("sh", "rc4_pack_f_height")}
        <Button size="sm" disabled={busy} onClick={size} data-testid="pack-edit-size-save">{t("rc4_pack_edit_save")}</Button>
      </Form>
      <Form title={t("rc4_pack_edit_picture")}>
        <label className="flex w-full flex-col text-xs text-ink-muted">
          {t("rc4_pack_f_address")}
          <input className="mt-0.5 rounded border border-line bg-transparent p-1 text-sm text-ink" value={v("pref")} onChange={(e) => set("pref")(e.target.value)} data-testid="pack-edit-pref" />
        </label>
        <label className="flex flex-col text-xs text-ink-muted">
          {t("rc4_pack_f_role")}
          <select className="mt-0.5 rounded border border-line bg-transparent p-1 text-sm text-ink" value={v("prole") || "view"} onChange={(e) => set("prole")(e.target.value)} data-testid="pack-edit-prole">
            <option value="master">{t("rc4_pack_role_master")}</option>
            <option value="view">{t("rc4_pack_role_view")}</option>
            <option value="plate">{t("rc4_pack_role_plate")}</option>
          </select>
        </label>
        {field("px", "rc4_pack_f_cam_x")}
        {field("py", "rc4_pack_f_cam_y")}
        {field("pz", "rc4_pack_f_cam_z")}
        {field("pyaw", "rc4_pack_f_facing")}
        {field("phfov", "rc4_pack_f_view_width")}
        {field("pback", "rc4_pack_f_stepped_back")}
        <Button size="sm" disabled={busy} onClick={picture} data-testid="pack-edit-picture-save">{t("rc4_pack_edit_save")}</Button>
      </Form>
      <Form title={t("rc4_pack_edit_doorway")}>
        <label className="flex flex-col text-xs text-ink-muted">
          {t("rc4_pack_f_name")}
          <input className="mt-0.5 rounded border border-line bg-transparent p-1 text-sm text-ink" value={v("dname")} onChange={(e) => set("dname")(e.target.value)} data-testid="pack-edit-dname" />
        </label>
        <label className="flex flex-col text-xs text-ink-muted">
          {t("rc4_pack_f_kind")}
          <select className="mt-0.5 rounded border border-line bg-transparent p-1 text-sm text-ink" value={v("dkind") || "door"} onChange={(e) => set("dkind")(e.target.value)}>
            <option value="door">{t("rc4_pack_kind_door")}</option>
            <option value="arch">{t("rc4_pack_kind_arch")}</option>
          </select>
        </label>
        {field("dx1", "rc4_pack_f_from_x")}
        {field("dy1", "rc4_pack_f_from_y")}
        {field("dx2", "rc4_pack_f_to_x")}
        {field("dy2", "rc4_pack_f_to_y")}
        {field("dh", "rc4_pack_f_height")}
        <label className="flex flex-col text-xs text-ink-muted">
          {t("rc4_pack_f_leads")}
          <select className="mt-0.5 rounded border border-line bg-transparent p-1 text-sm text-ink" value={v("dto")} onChange={(e) => set("dto")(e.target.value)} data-testid="pack-edit-dto">
            <option value="">{t("rc4_pack_f_outside")}</option>
            {others.map((r) => (
              <option key={r.roomKey} value={r.roomKey}>{roomTitle(r, t, language)}</option>
            ))}
          </select>
        </label>
        <label className="flex flex-col text-xs text-ink-muted">
          {t("rc4_pack_f_opens")}
          <select className="mt-0.5 rounded border border-line bg-transparent p-1 text-sm text-ink" value={v("dinto")} onChange={(e) => set("dinto")(e.target.value)}>
            <option value="">{t("rc4_pack_opens_unknown")}</option>
            <option value="here">{t("rc4_pack_opens_here")}</option>
            <option value="there">{t("rc4_pack_opens_there")}</option>
          </select>
        </label>
        <Button size="sm" disabled={busy} onClick={doorway} data-testid="pack-edit-doorway-save">{t("rc4_pack_edit_save")}</Button>
      </Form>
      <Form title={t("rc4_pack_edit_furniture")}>
        <label className="flex flex-col text-xs text-ink-muted">
          {t("rc4_pack_f_object")}
          <select className="mt-0.5 rounded border border-line bg-transparent p-1 text-sm text-ink" value={v("fobj")} onChange={(e) => set("fobj")(e.target.value)} data-testid="pack-edit-fobj">
            <option value="">{t("rc4_pack_import_pick")}</option>
            {objects.map((o) => (
              <option key={o.objectId} value={o.objectId}>{objectName(o, language) || t("rc4_room_not_stated")}</option>
            ))}
          </select>
        </label>
        {field("fx1", "rc4_pack_f_from_x")}
        {field("fy1", "rc4_pack_f_from_y")}
        {field("fx2", "rc4_pack_f_to_x")}
        {field("fy2", "rc4_pack_f_to_y")}
        {field("fh", "rc4_pack_f_height")}
        <Button size="sm" disabled={busy} onClick={furniture} data-testid="pack-edit-furniture-save">{t("rc4_pack_edit_save")}</Button>
      </Form>
    </section>
  );
}
