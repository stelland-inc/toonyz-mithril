"use client";

import { useState } from "react";

import { Button } from "@/features/studio/StudioButton";
import { useLanguage } from "@/contexts/LanguageContext";
import { interpolate } from "@/lib/i18n";
import { fetchPackSources, type RoomPackSource, type RoomRecordSummary } from "@/lib/rc4/roomRecords";
import { roomTitle } from "./roomWords";

/**
 * Review H5: bring a measured layout into this room's place pack, as suggestions only. You pick the measured room this
 * record is, and for each other room of that place you say which record it is, ask for a new connected place (named as
 * the measurement names it), or leave it out. The server refuses an import that leaves out a room a doorway joins.
 */

const CREATE = "__create__";
const NONE = "";

interface PackImportPanelProps {
  projectId: string;
  roomKey: string;
  records: RoomRecordSummary[];
  busy: boolean;
  onImport: (placeKey: string, worldRoomId: string, linked: Record<string, string>, create: Record<string, string>) => void;
}

export function PackImportPanel({ projectId, roomKey, records, busy, onImport }: PackImportPanelProps) {
  const { t, language } = useLanguage();
  const [sources, setSources] = useState<RoomPackSource[] | null>(null);
  const [failed, setFailed] = useState(false);
  const [choice, setChoice] = useState("");
  const [links, setLinks] = useState<Record<string, string>>({});
  const open = async () => {
    setFailed(false);
    try {
      setSources((await fetchPackSources(projectId)).sources);
    } catch {
      setFailed(true);
    }
  };
  if (sources === null) {
    return (
      <section className="space-y-1" data-testid="pack-import">
        <Button size="sm" variant="secondary" disabled={busy} onClick={() => void open()}>
          {t("rc4_pack_import_open")}
        </Button>
        {failed && <p className="text-sm text-status-failed">{t("rc4_room_err_other")}</p>}
      </section>
    );
  }
  const options = sources.flatMap((s) => s.rooms.map((r) => ({ value: `${s.placeKey}|${r.worldRoomId}`, source: s, room: r })));
  const picked = options.find((o) => o.value === choice);
  const others = picked ? picked.source.rooms.filter((r) => r.worldRoomId !== picked.room.worldRoomId) : [];
  const submit = () => {
    if (!picked) return;
    const linked: Record<string, string> = {};
    const create: Record<string, string> = {};
    for (const r of others) {
      const value = links[r.worldRoomId] ?? NONE;
      if (value === CREATE) create[r.worldRoomId] = r.label || t("rc4_pack_place_unknown");
      else if (value) linked[r.worldRoomId] = value;
    }
    onImport(picked.source.placeKey, picked.room.worldRoomId, linked, create);
  };
  return (
    <section className="space-y-2 rounded-md border border-line p-2" data-testid="pack-import">
      <h5 className="font-semibold text-ink">{t("rc4_pack_import_title")}</h5>
      {options.length === 0 ? (
        <p className="text-sm text-ink-muted">{t("rc4_pack_import_none")}</p>
      ) : (
        <>
          <label className="block text-sm text-ink">
            {t("rc4_pack_import_which")}
            <select
              className="mt-1 block w-full rounded border border-line bg-transparent p-1"
              value={choice}
              onChange={(e) => setChoice(e.target.value)}
              data-testid="pack-import-room"
            >
              <option value="">{t("rc4_pack_import_pick")}</option>
              {options.map((o) => (
                <option key={o.value} value={o.value}>
                  {o.room.label || t("rc4_pack_place_unknown")}
                </option>
              ))}
            </select>
          </label>
          {others.map((r) => (
            <label key={r.worldRoomId} className="block text-sm text-ink">
              {interpolate(t("rc4_pack_import_link"), { name: r.label || t("rc4_pack_place_unknown") })}
              <select
                className="mt-1 block w-full rounded border border-line bg-transparent p-1"
                value={links[r.worldRoomId] ?? NONE}
                onChange={(e) => setLinks({ ...links, [r.worldRoomId]: e.target.value })}
                data-testid={`pack-import-link-${r.worldRoomId}`}
              >
                <option value={NONE}>{t("rc4_pack_import_not_joined")}</option>
                <option value={CREATE}>{t("rc4_pack_import_create")}</option>
                {records
                  .filter((rec) => rec.roomKey !== roomKey)
                  .map((rec) => (
                    <option key={rec.roomKey} value={rec.roomKey}>
                      {roomTitle(rec, t, language)}
                    </option>
                  ))}
              </select>
            </label>
          ))}
          <Button size="sm" disabled={busy || !picked} onClick={submit} data-testid="pack-import-submit">
            {t("rc4_pack_import_go")}
          </Button>
        </>
      )}
    </section>
  );
}
