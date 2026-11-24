"use client";

import { useEffect, useState } from "react";
import { Archive, BookMarked, Check, Flag, PencilLine, Plus, X } from "lucide-react";
import { Button, Field, Input, NativeSelect } from "@/ui";
import { Disclosure, FormActions, Panel, StatusPill, UnsavedNote, type StatusTone } from "@/features/studio/Workspace";
import { useLanguage } from "@/contexts/LanguageContext";
import { interpolate } from "@/lib/i18n";
import type { TranslationKey } from "@/lib/i18n";
import { callRc3World, isRc3WorldStateEnabled, type Rc3WorldBody } from "@/lib/rc3/rc3World";
import {
  RC3_LEDGER_ATTRIBUTES,
  RC3_LEDGER_PERMANENCE,
  setRc3LedgerStatus,
  subscribeToRc3Ledger,
  type Rc3LedgerAttribute,
  type Rc3LedgerEntry,
  type Rc3LedgerPermanence,
  type Rc3LedgerStatus,
} from "../../services/firestore/rc3Ledger";

const ATTRIBUTE_KEYS: Record<Rc3LedgerAttribute, TranslationKey> = {
  outfit: "rc3_ledger_outfit",
  possession: "rc3_ledger_possession",
  condition: "rc3_ledger_condition",
  appearance: "rc3_ledger_appearance",
  item_condition: "rc3_ledger_item_condition",
  place_condition: "rc3_ledger_place_condition",
  ability: "rc3_ledger_ability",
  identity_state: "rc3_ledger_identity_state",
  relationship: "rc3_ledger_relationship",
};
const SCOPE_KEYS: Record<Rc3LedgerEntry["scope"], TranslationKey> = {
  scene: "rc3_ledger_scope_scene",
  arc: "rc3_ledger_scope_arc",
  series: "rc3_ledger_scope_series",
};
const STATUS_KEYS: Record<Rc3LedgerStatus, TranslationKey> = {
  proposed: "rc3_ledger_status_proposed",
  approved: "rc3_ledger_status_approved",
  retired: "rc3_ledger_status_retired",
};
const PERMANENCE_KEYS: Record<Rc3LedgerPermanence, TranslationKey> = {
  permanent: "rc3_ledger_permanent",
  lasting: "rc3_ledger_lasting",
  temporary: "rc3_ledger_temporary",
  scene: "rc3_ledger_scene_only",
};

const STATUS_TONES: Record<Rc3LedgerStatus, StatusTone> = {
  proposed: "blocked",
  approved: "ready",
  retired: "neutral",
};

/** Form-control sizes for the ledger's forms. */
const inputDense = "h-10 px-3.5 text-small";
const selectDense = "h-10 text-small";

type LedgerAction = "approve" | "retire" | "edit" | "end" | "add";

/** W3: one fact's v1 label, read as before: "injured" for a condition with no other value. */
function factLabel(t: (key: TranslationKey) => string, entry: Rc3LedgerEntry): string {
  const key = ATTRIBUTE_KEYS[entry.attribute] ?? "rc3_ledger_condition";
  if (entry.attribute === "condition" && entry.value !== "injured") {
    return interpolate(t("rc3_ledger_condition_value"), { name: entry.name, value: entry.value });
  }
  if (entry.attribute === "ability") {
    // W7: the ability is the facet (its id); the value says whether it can be used.
    return interpolate(t("rc3_ledger_ability"), { name: entry.name, value: entry.value, ability: entry.key ?? "" });
  }
  return interpolate(t(key), { name: entry.name, value: entry.value });
}

/** W3: correct a fact's value, detail and permanence. */
function EditFact({ entry, onSave, onCancel }: {
  entry: Rc3LedgerEntry;
  onSave: (fields: Partial<Rc3WorldBody>) => Promise<void>;
  onCancel: () => void;
}) {
  const { t } = useLanguage();
  const [value, setValue] = useState(entry.value);
  const [detail, setDetail] = useState(entry.detail ?? "");
  const [permanence, setPermanence] = useState<Rc3LedgerPermanence | "">(entry.permanence ?? "");
  const dirty = value !== entry.value || detail !== (entry.detail ?? "") || permanence !== (entry.permanence ?? "");
  return (
    <div className="space-y-4 rounded-2xl border border-line-strong bg-white/[0.02] p-4" data-testid={`ledger-edit-${entry.entryId}`}>
      <div className="grid gap-4 md:grid-cols-3">
        <Field label={t("rc3_ledger_value")}>
          <Input className={inputDense} value={value} onChange={(e) => setValue(e.target.value)} aria-label={t("rc3_ledger_value")} data-testid="ledger-edit-value" />
        </Field>
        <Field label={t("rc3_ledger_detail")}>
          <Input className={inputDense} value={detail} onChange={(e) => setDetail(e.target.value)} aria-label={t("rc3_ledger_detail")} data-testid="ledger-edit-detail" />
        </Field>
        <Field label={t("rc3_ledger_permanence")}>
          <NativeSelect wrapperClassName="w-full" className={selectDense} value={permanence} onChange={(e) => setPermanence(e.target.value as Rc3LedgerPermanence)} aria-label={t("rc3_ledger_permanence")} data-testid="ledger-edit-permanence">
            {RC3_LEDGER_PERMANENCE.map((p) => (
              <option key={p} value={p}>{t(PERMANENCE_KEYS[p])}</option>
            ))}
          </NativeSelect>
        </Field>
      </div>
      <FormActions status={dirty ? <UnsavedNote>{t("studio_form_unsaved")}</UnsavedNote> : null}>
        <Button variant="ghost" size="sm" onClick={onCancel}>{t("cancel")}</Button>
        <Button size="sm" disabled={!value.trim()} onClick={() => void onSave({ value, detail, permanence: permanence || undefined })} data-testid="ledger-edit-save">
          {t("rc3_ledger_save")}
        </Button>
      </FormActions>
    </div>
  );
}

/** W3: a fact the source states that staging did not propose; cited, or recorded as the PD's. */
function AddFact({ onAdd }: { onAdd: (fields: Partial<Rc3WorldBody>) => Promise<boolean> }) {
  const { t } = useLanguage();
  const empty = { entityId: "", name: "", attribute: "condition" as Rc3LedgerAttribute, key: "", value: "", detail: "", permanence: "", sceneId: "", sources: "" };
  const [form, setForm] = useState(empty);
  const set = (patch: Partial<typeof empty>) => setForm({ ...form, ...patch });
  const ready = form.entityId.trim() && form.value.trim() && form.sceneId.trim();
  const dirty = (Object.keys(empty) as Array<keyof typeof empty>).some((field) => form[field] !== empty[field]);
  return (
    <div data-testid="ledger-add">
      <Disclosure variant="inline" title={t("rc3_ledger_add")} icon={Plus} bodyClassName="space-y-4 p-4">
        <div className="grid gap-4 md:grid-cols-2">
          <Field label={t("rc3_ledger_entity_id")}>
            <Input className={inputDense} value={form.entityId} onChange={(e) => set({ entityId: e.target.value })} data-testid="ledger-add-entity" />
          </Field>
          <Field label={t("rc3_ledger_name")}>
            <Input className={inputDense} value={form.name} onChange={(e) => set({ name: e.target.value })} data-testid="ledger-add-name" />
          </Field>
          <Field label={t("rc3_ledger_attribute")}>
            <NativeSelect wrapperClassName="w-full" className={selectDense} value={form.attribute} onChange={(e) => set({ attribute: e.target.value as Rc3LedgerAttribute })} aria-label={t("rc3_ledger_attribute")} data-testid="ledger-add-attribute">
              {RC3_LEDGER_ATTRIBUTES.map((a) => (
                <option key={a} value={a}>{a}</option>
              ))}
            </NativeSelect>
          </Field>
          <Field label={t("rc3_ledger_key")}>
            <Input className={inputDense} value={form.key} onChange={(e) => set({ key: e.target.value })} data-testid="ledger-add-key" />
          </Field>
          <Field label={t("rc3_ledger_value")}>
            <Input className={inputDense} value={form.value} onChange={(e) => set({ value: e.target.value })} data-testid="ledger-add-value" />
          </Field>
          <Field label={t("rc3_ledger_detail")}>
            <Input className={inputDense} value={form.detail} onChange={(e) => set({ detail: e.target.value })} data-testid="ledger-add-detail" />
          </Field>
          <Field label={t("rc3_ledger_permanence")}>
            <NativeSelect wrapperClassName="w-full" className={selectDense} value={form.permanence} onChange={(e) => set({ permanence: e.target.value })} aria-label={t("rc3_ledger_permanence")} data-testid="ledger-add-permanence">
              <option value="">{t("rc3_ledger_permanence_default")}</option>
              {RC3_LEDGER_PERMANENCE.map((p) => (
                <option key={p} value={p}>{t(PERMANENCE_KEYS[p])}</option>
              ))}
            </NativeSelect>
          </Field>
          <Field label={t("rc3_ledger_from_scene")}>
            <Input className={inputDense} value={form.sceneId} onChange={(e) => set({ sceneId: e.target.value })} data-testid="ledger-add-scene" />
          </Field>
          <Field label={t("rc3_ledger_sources")} hint={t("rc3_ledger_add_hint")} className="md:col-span-2">
            <Input className={inputDense} value={form.sources} onChange={(e) => set({ sources: e.target.value })} data-testid="ledger-add-sources" />
          </Field>
        </div>
        <FormActions status={dirty ? <UnsavedNote>{t("studio_form_unsaved")}</UnsavedNote> : null}>
          <Button
            size="sm"
            disabled={!ready}
            data-testid="ledger-add-save"
            onClick={async () => {
              const done = await onAdd({
                entityId: form.entityId.trim(),
                name: form.name.trim() || undefined,
                attribute: form.attribute,
                key: form.key.trim() || undefined,
                value: form.value,
                detail: form.detail || undefined,
                permanence: (form.permanence || undefined) as Rc3LedgerPermanence | undefined,
                sceneId: form.sceneId.trim(),
                sourceRefs: form.sources.split(",").map((s) => s.trim()).filter(Boolean),
              });
              if (done) setForm(empty);
            }}
          >
            <Plus aria-hidden />
            {t("rc3_ledger_add_save")}
          </Button>
        </FormActions>
      </Disclosure>
    </div>
  );
}

/**
 * Batch 14: facts that may outlast a scene, proposed by code from the episode's staging. Only
 * approved ones reach the next episode. W3 (with its flag): decisions go through the backend, and
 * the PD can correct a fact, end it from a scene, or add one the source states. Renders nothing
 * while there are none, unless the PD can add one.
 */
export function LedgerPanel({ projectId, approver }: { projectId: string; approver: { id: string; name: string } | null }) {
  const { t } = useLanguage();
  const world = isRc3WorldStateEnabled();
  const [entries, setEntries] = useState<Rc3LedgerEntry[]>([]);
  const [error, setError] = useState<string | null>(null);
  const [editing, setEditing] = useState<string | null>(null);
  const [ending, setEnding] = useState<{ entryId: string; sceneId: string } | null>(null);

  useEffect(() => {
    setEntries([]);
    return subscribeToRc3Ledger(projectId, setEntries);
  }, [projectId]);

  if (entries.length === 0 && !(world && approver)) return null;

  const act = async (action: LedgerAction, fields: Partial<Rc3WorldBody> = {}): Promise<boolean> => {
    setError(null);
    try {
      await callRc3World("ledger", { projectId, decision: action, ...fields });
      return true;
    } catch (err) {
      console.error("Failed to save the ledger decision:", err);
      setError(t("rc3_ledger_save_failed"));
      return false;
    }
  };

  const decide = async (entry: Rc3LedgerEntry, status: Rc3LedgerStatus) => {
    if (!approver) return;
    if (world) {
      await act(status === "approved" ? "approve" : "retire", { entryId: entry.entryId });
      return;
    }
    setError(null);
    try {
      await setRc3LedgerStatus(projectId, entry.entryId, status, approver.name);
    } catch (err) {
      console.error("Failed to save the ledger decision:", err);
      setError(t("rc3_ledger_save_failed"));
    }
  };

  return (
    <div data-testid="ledger">
      <Panel title={t("rc3_ledger_title")} icon={BookMarked} bodyClassName="space-y-4">
        <p className="text-[12px] leading-snug text-ink-subtle">{t("rc3_ledger_note")}</p>
        {entries.length > 0 && (
          <ul className="-mx-2 space-y-1">
            {entries.map((entry) => (
              <li
                key={entry.entryId}
                className="space-y-3 rounded-xl px-3 py-2.5 transition-colors duration-200 hover:bg-white/[0.03]"
                data-testid={`ledger-${entry.entryId}`}
              >
                {/* The fact, where it holds, and the decisions on it. */}
                <div className="flex flex-wrap items-start justify-between gap-x-4 gap-y-2">
                  <div className="min-w-0 flex-1 space-y-1">
                    <p className="text-small text-ink">
                      {world ? factLabel(t, entry) : interpolate(t(ATTRIBUTE_KEYS[entry.attribute]), { name: entry.name, value: entry.value })}
                      {world && entry.detail && <span className="text-ink-muted"> ({entry.detail})</span>}
                    </p>
                    <div className="flex flex-wrap items-center gap-x-2.5 gap-y-1 text-[12px] text-ink-subtle">
                      <span className="font-mono">
                        {entry.validFrom?.shotId ?? entry.validFrom?.sceneId} · {t(SCOPE_KEYS[entry.scope])}
                      </span>
                      {world && entry.permanence && (
                        <span data-testid={`ledger-permanence-${entry.entryId}`}>{t(PERMANENCE_KEYS[entry.permanence])}</span>
                      )}
                      {world && entry.validUntil && (
                        <span data-testid={`ledger-until-${entry.entryId}`}>
                          {interpolate(t("rc3_ledger_until"), { scene: entry.validUntil.sceneId })}
                        </span>
                      )}
                      {world && entry.origin === "pd" && <span>{t("rc3_ledger_by_pd")}</span>}
                      <span data-status={entry.status}>
                        <StatusPill tone={STATUS_TONES[entry.status] ?? "neutral"}>{t(STATUS_KEYS[entry.status])}</StatusPill>
                      </span>
                    </div>
                  </div>
                  <div className="flex flex-wrap items-center gap-1.5">
                    {approver && entry.status !== "approved" && (
                      <Button variant="secondary" size="sm" onClick={() => void decide(entry, "approved")}>
                        <Check aria-hidden />
                        {t("rc3_ledger_approve")}
                      </Button>
                    )}
                    {approver && entry.status !== "retired" && (
                      <Button variant="ghost" size="sm" onClick={() => void decide(entry, "retired")}>
                        <Archive aria-hidden />
                        {t("rc3_ledger_retire")}
                      </Button>
                    )}
                    {world && approver && editing !== entry.entryId && (
                      <Button variant="ghost" size="sm" onClick={() => setEditing(entry.entryId)} data-testid={`ledger-edit-open-${entry.entryId}`}>
                        <PencilLine aria-hidden />
                        {t("rc3_ledger_edit")}
                      </Button>
                    )}
                    {world && approver && !entry.validUntil && ending?.entryId !== entry.entryId && (
                      <Button variant="ghost" size="sm" onClick={() => setEnding({ entryId: entry.entryId, sceneId: "" })} data-testid={`ledger-end-open-${entry.entryId}`}>
                        <Flag aria-hidden />
                        {t("rc3_ledger_end")}
                      </Button>
                    )}
                  </div>
                </div>
                {world && approver && editing === entry.entryId && (
                  <EditFact
                    entry={entry}
                    onCancel={() => setEditing(null)}
                    onSave={async (fields) => {
                      if (await act("edit", { entryId: entry.entryId, ...fields })) setEditing(null);
                    }}
                  />
                )}
                {world && approver && ending?.entryId === entry.entryId && (
                  // One field: its buttons stay beside it.
                  <div className="flex flex-wrap items-center gap-2 rounded-xl border border-line bg-white/[0.02] p-2">
                    <Input
                      wrapperClassName="min-w-[10rem] flex-1"
                      className="h-9 rounded-lg px-3 text-small"
                      placeholder={t("rc3_ledger_end_scene")}
                      aria-label={t("rc3_ledger_end_scene")}
                      value={ending.sceneId}
                      onChange={(e) => setEnding({ entryId: entry.entryId, sceneId: e.target.value })}
                      data-testid="ledger-end-scene"
                    />
                    <Button variant="ghost" size="sm" onClick={() => setEnding(null)}>
                      <X aria-hidden />
                      {t("cancel")}
                    </Button>
                    <Button
                      size="sm"
                      disabled={!ending.sceneId.trim()}
                      data-testid="ledger-end-save"
                      onClick={async () => {
                        if (await act("end", { entryId: entry.entryId, untilSceneId: ending.sceneId.trim() })) setEnding(null);
                      }}
                    >
                      <Flag aria-hidden />
                      {t("rc3_ledger_end")}
                    </Button>
                  </div>
                )}
              </li>
            ))}
          </ul>
        )}
        {world && approver && <AddFact onAdd={(fields) => act("add", fields)} />}
        {error && <p className="text-small text-status-failed">{error}</p>}
      </Panel>
    </div>
  );
}
