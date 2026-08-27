'use client';

import { useCallback, useEffect, useMemo, useState } from 'react';
import { GripVertical, Plus, Trash2, Save, RotateCcw } from 'lucide-react';
import {
  Card,
  CardContent,
  CardHeader,
  CardTitle,
} from '@/components/shadcnUI/Card';
import { Button } from '@/components/shadcnUI/Button';
import { Input } from '@/components/shadcnUI/Input';
import { Label } from '@/components/shadcnUI/Label';
import { Badge } from '@/components/shadcnUI/Badge';
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from '@/components/shadcnUI/Select';
import { useMithrilAuth } from '@/components/Mithril/auth';
import { useLanguage } from '@/contexts/LanguageContext';
import {
  MG_TAXONOMY,
  MG_SCENE_LABEL_KEYS,
  HOOK_TAXONOMY,
  emptySlot,
  getProductionTemplate,
  listProductionTemplateGenres,
  updateProductionTemplate,
  type ProductionTemplate,
  type TemplateSlot,
} from '@/components/Mithril/services/firestore/productionTemplates';

// `hook_type_en` is already English, so the hook dropdown needs no lookup.
const HOOK_OPTIONS = Object.entries(HOOK_TAXONOMY).map(([id, entry]) => ({
  id,
  label: `${id} · ${entry.hook_type_en}`,
}));

function reorder<T>(list: T[], from: number, to: number): T[] {
  const next = [...list];
  const [moved] = next.splice(from, 1);
  next.splice(to, 0, moved);
  return next;
}

export default function ProductionTemplateEditor() {
  const { user } = useMithrilAuth();
  const { t } = useLanguage();

  // Built inside the component so the labels re-resolve when the language changes.
  const mgOptions = useMemo(
    () =>
      Object.keys(MG_TAXONOMY).map((id) => ({
        id,
        label: MG_SCENE_LABEL_KEYS[id] ? `${id} · ${t(MG_SCENE_LABEL_KEYS[id])}` : id,
      })),
    [t]
  );

  const [genres, setGenres] = useState<string[]>([]);
  const [selectedGenre, setSelectedGenre] = useState<string>('');
  const [template, setTemplate] = useState<ProductionTemplate | null>(null);
  const [slots, setSlots] = useState<TemplateSlot[]>([]);
  const [dragIndex, setDragIndex] = useState<number | null>(null);

  const [loading, setLoading] = useState(false);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [savedMessage, setSavedMessage] = useState<string | null>(null);

  // Load the list of genres that have templates.
  useEffect(() => {
    listProductionTemplateGenres()
      .then((list) => {
        setGenres(list);
        if (list.length > 0) setSelectedGenre((prev) => prev || list[0]);
      })
      .catch(() => setError('Failed to load genres'));
  }, []);

  const loadTemplate = useCallback(async (genre: string) => {
    if (!genre) return;
    setLoading(true);
    setError(null);
    setSavedMessage(null);
    try {
      const tpl = await getProductionTemplate(genre);
      setTemplate(tpl);
      setSlots(tpl ? tpl.slots.map((s) => ({ ...s })) : []);
    } catch {
      setError('Failed to load template');
      setTemplate(null);
      setSlots([]);
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    if (selectedGenre) loadTemplate(selectedGenre);
  }, [selectedGenre, loadTemplate]);

  const dirty = useMemo(() => {
    if (!template) return slots.length > 0;
    return JSON.stringify(template.slots.map((s, i) => ({ ...s, order: i }))) !==
      JSON.stringify(slots.map((s, i) => ({ ...s, order: i })));
  }, [template, slots]);

  const updateSlot = useCallback(
    (index: number, patch: Partial<TemplateSlot>) => {
      setSlots((prev) => prev.map((s, i) => (i === index ? { ...s, ...patch } : s)));
      setSavedMessage(null);
    },
    []
  );

  const removeSlot = useCallback((index: number) => {
    setSlots((prev) => prev.filter((_, i) => i !== index));
    setSavedMessage(null);
  }, []);

  const addSlot = useCallback(() => {
    setSlots((prev) => [...prev, emptySlot(prev.length)]);
    setSavedMessage(null);
  }, []);

  const handleDrop = useCallback(
    (targetIndex: number) => {
      if (dragIndex === null || dragIndex === targetIndex) {
        setDragIndex(null);
        return;
      }
      setSlots((prev) => reorder(prev, dragIndex, targetIndex));
      setDragIndex(null);
      setSavedMessage(null);
    },
    [dragIndex]
  );

  const handleSave = useCallback(async () => {
    if (!selectedGenre) return;
    setSaving(true);
    setError(null);
    setSavedMessage(null);
    try {
      const updatedBy = user?.email || user?.displayName || 'unknown';
      const written = await updateProductionTemplate(
        selectedGenre,
        slots,
        updatedBy,
        template?.version ?? 0
      );
      setTemplate(written);
      setSlots(written.slots.map((s) => ({ ...s })));
      setSavedMessage(`Saved as version ${written.version}`);
    } catch {
      setError('Failed to save template');
    } finally {
      setSaving(false);
    }
  }, [selectedGenre, slots, template, user]);

  return (
    <div className="px-12 pb-8">
      <Card>
        <CardHeader>
          <div className="flex items-center justify-between gap-4 flex-wrap">
            <div>
              <CardTitle className="flex items-center gap-2">
                Production Templates
                {template && (
                  <Badge variant="secondary">v{template.version}</Badge>
                )}
              </CardTitle>
              <p className="text-sm text-gray-500 mt-1">
                Edit the per-genre episode skeleton. Changes take effect on the
                next storyboard generation — no redeploy.
              </p>
            </div>
            <div className="flex items-center gap-2">
              <Select value={selectedGenre} onValueChange={setSelectedGenre}>
                <SelectTrigger className="w-56">
                  <SelectValue placeholder="Select genre" />
                </SelectTrigger>
                <SelectContent>
                  {genres.map((g) => (
                    <SelectItem key={g} value={g}>
                      {g}
                    </SelectItem>
                  ))}
                </SelectContent>
              </Select>
              <Button
                variant="outline"
                size="sm"
                onClick={() => loadTemplate(selectedGenre)}
                disabled={loading || !selectedGenre}
              >
                <RotateCcw className="w-4 h-4 mr-1" />
                Revert
              </Button>
              <Button
                size="sm"
                onClick={handleSave}
                disabled={saving || !dirty || !selectedGenre}
              >
                <Save className="w-4 h-4 mr-1" />
                {saving ? 'Saving…' : 'Save'}
              </Button>
            </div>
          </div>
        </CardHeader>
        <CardContent>
          {error && (
            <div className="mb-4 text-sm text-red-500">{error}</div>
          )}
          {savedMessage && (
            <div className="mb-4 text-sm text-green-600">{savedMessage}</div>
          )}
          {template && (
            <div className="mb-4 text-xs text-gray-400">
              Last updated by {template.updatedBy}
            </div>
          )}

          {loading ? (
            <div className="text-gray-400 py-8">Loading…</div>
          ) : !selectedGenre ? (
            <div className="text-gray-400 py-8">No genres available.</div>
          ) : (
            <div className="space-y-3">
              {slots.map((slot, index) => (
                <div
                  key={index}
                  draggable
                  onDragStart={() => setDragIndex(index)}
                  onDragOver={(e) => e.preventDefault()}
                  onDrop={() => handleDrop(index)}
                  className={`rounded-lg border p-4 bg-white dark:bg-[#1a1a1a] dark:border-gray-800 ${
                    dragIndex === index ? 'opacity-50' : ''
                  }`}
                >
                  <div className="flex items-start gap-3">
                    <div className="flex flex-col items-center pt-1 text-gray-400 cursor-grab active:cursor-grabbing">
                      <GripVertical className="w-4 h-4" />
                      <span className="text-xs mt-1">{index + 1}</span>
                    </div>
                    <div className="flex-1 grid grid-cols-1 md:grid-cols-3 gap-3">
                      <div>
                        <Label className="text-xs">Structure slot</Label>
                        <Input
                          value={slot.structure_slot}
                          onChange={(e) =>
                            updateSlot(index, { structure_slot: e.target.value.toUpperCase() })
                          }
                          placeholder="e.g. HOOK"
                        />
                      </div>
                      <div>
                        <Label className="text-xs">MG (Media Grammar)</Label>
                        <Select
                          value={slot.mg_id || undefined}
                          onValueChange={(v) => updateSlot(index, { mg_id: v })}
                        >
                          <SelectTrigger>
                            <SelectValue placeholder="Select MG" />
                          </SelectTrigger>
                          <SelectContent>
                            {mgOptions.map((o) => (
                              <SelectItem key={o.id} value={o.id}>
                                {o.label}
                              </SelectItem>
                            ))}
                          </SelectContent>
                        </Select>
                      </div>
                      <div>
                        <Label className="text-xs">Hook</Label>
                        <Select
                          value={slot.hook_id || undefined}
                          onValueChange={(v) => updateSlot(index, { hook_id: v })}
                        >
                          <SelectTrigger>
                            <SelectValue placeholder="Select hook" />
                          </SelectTrigger>
                          <SelectContent>
                            {HOOK_OPTIONS.map((o) => (
                              <SelectItem key={o.id} value={o.id}>
                                {o.label}
                              </SelectItem>
                            ))}
                          </SelectContent>
                        </Select>
                      </div>
                      <div>
                        <Label className="text-xs">Target hook strength (1–5)</Label>
                        <Input
                          type="number"
                          min={1}
                          max={5}
                          value={slot.target_hook_strength}
                          onChange={(e) =>
                            updateSlot(index, {
                              target_hook_strength: Math.max(
                                1,
                                Math.min(5, Number(e.target.value) || 0)
                              ),
                            })
                          }
                        />
                      </div>
                      <div>
                        <Label className="text-xs">Shot type</Label>
                        <Input
                          value={slot.shot_type}
                          onChange={(e) => updateSlot(index, { shot_type: e.target.value })}
                        />
                      </div>
                      <div>
                        <Label className="text-xs">Angle</Label>
                        <Input
                          value={slot.angle}
                          onChange={(e) => updateSlot(index, { angle: e.target.value })}
                        />
                      </div>
                      <div>
                        <Label className="text-xs">Movement</Label>
                        <Input
                          value={slot.movement}
                          onChange={(e) => updateSlot(index, { movement: e.target.value })}
                        />
                      </div>
                      <div>
                        <Label className="text-xs">Technique</Label>
                        <Input
                          value={slot.technique}
                          onChange={(e) => updateSlot(index, { technique: e.target.value })}
                        />
                      </div>
                      <div>
                        <Label className="text-xs">Color hex</Label>
                        <div className="flex items-center gap-2">
                          <Input
                            value={slot.color_hex}
                            onChange={(e) => updateSlot(index, { color_hex: e.target.value })}
                            placeholder="#000000"
                          />
                          {/^#[0-9a-fA-F]{6}$/.test(slot.color_hex) && (
                            <span
                              className="w-6 h-6 rounded border border-gray-300 shrink-0"
                              style={{ backgroundColor: slot.color_hex }}
                            />
                          )}
                        </div>
                      </div>
                      <div className="md:col-span-3">
                        <Label className="text-xs">Notes</Label>
                        <Input
                          value={slot.notes}
                          onChange={(e) => updateSlot(index, { notes: e.target.value })}
                          placeholder="Optional direction notes"
                        />
                      </div>
                    </div>
                    <Button
                      variant="ghost"
                      size="icon"
                      onClick={() => removeSlot(index)}
                      className="text-gray-400 hover:text-red-500"
                    >
                      <Trash2 className="w-4 h-4" />
                    </Button>
                  </div>
                </div>
              ))}

              <Button variant="outline" onClick={addSlot} className="w-full">
                <Plus className="w-4 h-4 mr-1" />
                Add slot
              </Button>
            </div>
          )}
        </CardContent>
      </Card>
    </div>
  );
}
