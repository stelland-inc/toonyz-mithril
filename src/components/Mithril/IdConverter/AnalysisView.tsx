"use client";

import { useState } from "react";
import { Trash2, Plus, Save, Search, Loader2, ChevronDown, ChevronRight } from "lucide-react";
import type {
  AgeCategory,
  IdConverterEntity,
  IdConverterEntityRole,
  IdConverterVariant,
} from "../services/firestore/types";

interface AnalysisViewProps {
  glossary: IdConverterEntity[];
  context: { fileUri?: string; text?: string };
  onConfirm: (updatedGlossary: IdConverterEntity[]) => void;
  onRetake: () => void;
  apiKey?: string;
}

const AGE_CATEGORY_LABELS: Record<AgeCategory, string> = {
  young_child: "Young Child (0–6)",
  pre_teen:    "Pre-teen (7–11)",
  teenager:    "Teenager (12–17)",
  young_adult: "Young Adult (18–29)",
  middle_aged: "Middle-aged (30–55)",
  elderly:     "Elderly (56+)",
};

const ENTITY_TYPE_STYLES = {
  CHARACTER: "bg-purple-500/20 text-purple-300 border-purple-500/30",
  ITEM: "bg-amber-500/20 text-amber-300 border-amber-500/30",
  LOCATION: "bg-blue-500/20 text-blue-300 border-blue-500/30",
};

const ENTITY_ROLE_STYLES: Record<IdConverterEntityRole, string> = {
  main: "bg-[#619CD1]/20 text-[#619CD1] border-[#619CD1]/30",
  supporting: "bg-green-500/20 text-green-300 border-green-500/30",
  extra: "bg-gray-500/20 text-gray-400 border-gray-500/30",
};

const ENTITY_ROLE_LABELS: Record<IdConverterEntityRole, string> = {
  main: "Main",
  supporting: "Supporting",
  extra: "Extra",
};

interface EntityCardProps {
  entity: IdConverterEntity;
  entIdx: number;
  onNameChange: (index: number, name: string) => void;
  onTypeChange: (index: number, type: IdConverterEntity["type"]) => void;
  onRoleChange: (index: number, role: IdConverterEntityRole) => void;
  onRemove: (index: number) => void;
  onVariantChange: (entityIndex: number, variantIndex: number, field: keyof IdConverterVariant, value: string | string[]) => void;
  onAddVariant: (entityIndex: number) => void;
  onRemoveVariant: (entityIndex: number, variantIndex: number) => void;
}

function EntityCard({
  entity,
  entIdx,
  onNameChange,
  onTypeChange,
  onRoleChange,
  onRemove,
  onVariantChange,
  onAddVariant,
  onRemoveVariant,
}: EntityCardProps) {
  const role = entity.role ?? "supporting";
  return (
    <div className="bg-gray-800 rounded-lg p-6 border border-gray-700 shadow-lg">
      <div className="flex items-center gap-3 mb-4 flex-wrap">
        <select
          value={entity.type}
          onChange={(e) => onTypeChange(entIdx, e.target.value as IdConverterEntity["type"])}
          className={`px-3 py-1.5 rounded text-xs font-bold border ${ENTITY_TYPE_STYLES[entity.type]} bg-transparent cursor-pointer`}
        >
          <option value="CHARACTER">CHARACTER</option>
          <option value="ITEM">ITEM</option>
          <option value="LOCATION">LOCATION</option>
        </select>
        {entity.type === "CHARACTER" && (
          <select
            value={role}
            onChange={(e) => onRoleChange(entIdx, e.target.value as IdConverterEntityRole)}
            className={`px-3 py-1.5 rounded text-xs font-bold border ${ENTITY_ROLE_STYLES[role]} bg-transparent cursor-pointer`}
          >
            <option value="main">Main</option>
            <option value="supporting">Supporting</option>
            <option value="extra">Extra</option>
          </select>
        )}
        <input
          value={entity.name}
          onChange={(e) => onNameChange(entIdx, e.target.value)}
          className="bg-transparent text-xl font-bold text-white border-b border-transparent focus:border-[#619CD1] outline-none flex-1 min-w-0"
        />
        <button
          onClick={() => onRemove(entIdx)}
          className="text-gray-500 hover:text-red-400 hover:bg-red-900/10 p-2 rounded transition-colors"
          title="Delete entire entity"
        >
          <Trash2 size={20} />
        </button>
      </div>

      <div className="space-y-3 pl-4 border-l-2 border-gray-700">
        {entity.variants.map((variant, varIdx) => (
          <div
            key={varIdx}
            className="flex flex-col gap-2 bg-gray-900/50 p-3 rounded"
          >
            <div className="flex flex-col md:flex-row gap-3 items-start md:items-center">
              <div className="flex-1 w-full md:w-auto">
                <label className="text-xs text-gray-500 uppercase font-mono">
                  Context ID
                </label>
                <input
                  value={variant.id}
                  onChange={(e) => onVariantChange(entIdx, varIdx, "id", e.target.value)}
                  className="w-full bg-gray-900 border border-gray-700 rounded px-3 py-1 text-[#619CD1] font-mono focus:border-[#619CD1] outline-none"
                />
              </div>
              <div className="flex-[2] w-full md:w-auto">
                <label className="text-xs text-gray-500 uppercase font-mono">
                  Description (KO)
                </label>
                <input
                  value={variant.description}
                  onChange={(e) => onVariantChange(entIdx, varIdx, "description", e.target.value)}
                  className="w-full bg-gray-900 border border-gray-700 rounded px-3 py-1 text-gray-300 focus:border-[#619CD1] outline-none"
                />
              </div>
              <button
                onClick={() => onRemoveVariant(entIdx, varIdx)}
                className="text-red-400 hover:bg-red-900/20 p-2 rounded mt-4 md:mt-0 transition-colors"
              >
                <Trash2 size={16} />
              </button>
            </div>
            {entity.type === "CHARACTER" && (
              <div className="w-full md:w-64">
                <label className="text-xs text-gray-500 uppercase font-mono">
                  Age Stage
                </label>
                <select
                  value={variant.ageCategory ?? ""}
                  onChange={(e) =>
                    onVariantChange(entIdx, varIdx, "ageCategory", e.target.value)
                  }
                  className="w-full bg-gray-900 border border-gray-700 rounded px-3 py-1 text-gray-300 focus:border-[#619CD1] outline-none text-sm"
                >
                  <option value="">— unknown —</option>
                  {(Object.keys(AGE_CATEGORY_LABELS) as AgeCategory[]).map((cat) => (
                    <option key={cat} value={cat}>
                      {AGE_CATEGORY_LABELS[cat]}
                    </option>
                  ))}
                </select>
              </div>
            )}
          </div>
        ))}
        <button
          onClick={() => onAddVariant(entIdx)}
          className="flex items-center gap-2 text-sm text-[#619CD1] hover:text-[#619CD1]/80 mt-2"
        >
          <Plus size={14} /> Add Variant
        </button>
      </div>
    </div>
  );
}

export function AnalysisView({
  glossary,
  context,
  onConfirm,
  onRetake,
  apiKey,
}: AnalysisViewProps) {
  const [entities, setEntities] = useState<IdConverterEntity[]>(glossary);
  const [newEntityName, setNewEntityName] = useState("");
  const [isAddingEntity, setIsAddingEntity] = useState(false);
  const [isAnalyzingNew, setIsAnalyzingNew] = useState(false);
  const [showExtras, setShowExtras] = useState(false);

  const handleEntityNameChange = (index: number, newName: string) => {
    const newEntities = [...entities];
    newEntities[index] = { ...newEntities[index], name: newName };
    setEntities(newEntities);
  };

  const handleEntityTypeChange = (
    index: number,
    newType: IdConverterEntity["type"]
  ) => {
    const newEntities = [...entities];
    newEntities[index] = { ...newEntities[index], type: newType };
    setEntities(newEntities);
  };

  const handleEntityRoleChange = (
    index: number,
    newRole: IdConverterEntityRole
  ) => {
    const newEntities = [...entities];
    newEntities[index] = { ...newEntities[index], role: newRole };
    setEntities(newEntities);
  };

  const removeEntity = (index: number) => {
    if (
      confirm(
        `Are you sure you want to delete the entity "${entities[index].name}" and all its variants?`
      )
    ) {
      const newEntities = [...entities];
      newEntities.splice(index, 1);
      setEntities(newEntities);
    }
  };

  const handleVariantChange = (
    entityIndex: number,
    variantIndex: number,
    field: keyof IdConverterVariant,
    value: string | string[]
  ) => {
    const newEntities = [...entities];
    const newVariants = [...newEntities[entityIndex].variants];
    const coercedValue = field === "ageCategory" && value === "" ? undefined : value;
    newVariants[variantIndex] = {
      ...newVariants[variantIndex],
      [field]: coercedValue,
    };
    newEntities[entityIndex] = { ...newEntities[entityIndex], variants: newVariants };
    setEntities(newEntities);
  };

  const addVariant = (entityIndex: number) => {
    const newEntities = [...entities];
    const newVariants = [
      ...newEntities[entityIndex].variants,
      {
        id: "NEW_ID",
        description: "새로운 변형 설명",
        tags: [],
      },
    ];
    newEntities[entityIndex] = { ...newEntities[entityIndex], variants: newVariants };
    setEntities(newEntities);
  };

  const removeVariant = (entityIndex: number, variantIndex: number) => {
    const newEntities = [...entities];
    const newVariants = [...newEntities[entityIndex].variants];
    newVariants.splice(variantIndex, 1);
    newEntities[entityIndex] = { ...newEntities[entityIndex], variants: newVariants };
    setEntities(newEntities);
  };

  const handleAddNewEntity = async () => {
    if (!newEntityName.trim()) return;

    setIsAnalyzingNew(true);
    try {
      const response = await fetch("/api/id-converter/analyze-entity", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          text: context.text,
          entityName: newEntityName,
          apiKey,
        }),
      });

      if (!response.ok) {
        const error = await response.json();
        throw new Error(error.error || "Failed to analyze entity");
      }

      const data = await response.json();
      if (data.entity) {
        setEntities((prev) => [...prev, data.entity]);
        setNewEntityName("");
        setIsAddingEntity(false);
      } else {
        alert(
          `Could not find any relevant information for "${newEntityName}" in the text.`
        );
      }
    } catch (e) {
      console.error(e);
      alert("Failed to analyze the new entity. Please try again.");
    } finally {
      setIsAnalyzingNew(false);
    }
  };

  return (
    <div className="w-full max-w-5xl mx-auto">
      <div className="mb-8 border-b border-gray-700 pb-4">
        <h2 className="text-2xl font-bold text-[#619CD1] mb-2">
          Entity Analysis
        </h2>
        <p className="text-gray-400">
          The AI has detected the following entities. Review and edit the IDs
          before processing.
        </p>
      </div>

      <div className="grid gap-6">
        {entities
          .map((entity, originalIdx) => ({ entity, originalIdx }))
          .filter(({ entity }) => entity.type !== "CHARACTER" || (entity.role ?? "supporting") !== "extra")
          .map(({ entity, originalIdx: entIdx }) => (
          <EntityCard
            key={entIdx}
            entity={entity}
            entIdx={entIdx}
            onNameChange={handleEntityNameChange}
            onTypeChange={handleEntityTypeChange}
            onRoleChange={handleEntityRoleChange}
            onRemove={removeEntity}
            onVariantChange={handleVariantChange}
            onAddVariant={addVariant}
            onRemoveVariant={removeVariant}
          />
        ))}

        {/* Extras section */}
        {entities.some((e) => e.type === "CHARACTER" && (e.role ?? "supporting") === "extra") && (
          <div className="border border-gray-700 rounded-lg overflow-hidden">
            <button
              onClick={() => setShowExtras((v) => !v)}
              className="w-full flex items-center justify-between px-5 py-3 bg-gray-800/60 hover:bg-gray-800 text-gray-400 hover:text-gray-200 transition-colors text-sm font-medium"
            >
              <span className="flex items-center gap-2">
                {showExtras ? <ChevronDown size={16} /> : <ChevronRight size={16} />}
                Background / Extra characters ({entities.filter((e) => e.type === "CHARACTER" && (e.role ?? "supporting") === "extra").length})
              </span>
              <span className="text-xs text-gray-500">These will still be included in the glossary — promote to Supporting if needed</span>
            </button>
            {showExtras && (
              <div className="grid gap-4 p-4 bg-gray-800/20">
                {entities
                  .map((entity, originalIdx) => ({ entity, originalIdx }))
                  .filter(({ entity }) => entity.type === "CHARACTER" && (entity.role ?? "supporting") === "extra")
                  .map(({ entity, originalIdx: entIdx }) => (
                  <EntityCard
                    key={entIdx}
                    entity={entity}
                    entIdx={entIdx}
                    onNameChange={handleEntityNameChange}
                    onTypeChange={handleEntityTypeChange}
                    onRoleChange={handleEntityRoleChange}
                    onRemove={removeEntity}
                    onVariantChange={handleVariantChange}
                    onAddVariant={addVariant}
                    onRemoveVariant={removeVariant}
                  />
                ))}
              </div>
            )}
          </div>
        )}

        {/* Add New Entity Section */}
        {!isAddingEntity ? (
          <button
            onClick={() => setIsAddingEntity(true)}
            className="w-full py-4 border-2 border-dashed border-gray-700 rounded-lg text-gray-500 hover:text-[#619CD1] hover:border-[#619CD1]/50 hover:bg-gray-800/50 transition-all flex items-center justify-center gap-2"
          >
            <Plus size={20} />
            <span>Add Missing Entity (Analyze with AI)</span>
          </button>
        ) : (
          <div className="bg-gray-800 rounded-lg p-6 border border-[#619CD1]/50 shadow-lg">
            <h3 className="text-lg font-bold text-white mb-4">
              Add New Entity
            </h3>
            <div className="flex flex-col md:flex-row gap-4">
              <div className="flex-1">
                <label className="text-xs text-gray-400 uppercase font-mono mb-1 block">
                  Entity Name (Korean/English)
                </label>
                <input
                  value={newEntityName}
                  onChange={(e) => setNewEntityName(e.target.value)}
                  placeholder="e.g. The Black Dragon or 흑룡"
                  className="w-full bg-gray-900 border border-gray-700 rounded px-4 py-3 text-white focus:border-[#619CD1] outline-none"
                  onKeyDown={(e) => e.key === "Enter" && handleAddNewEntity()}
                />
              </div>
              <div className="flex items-end gap-2">
                <button
                  onClick={handleAddNewEntity}
                  disabled={isAnalyzingNew || !newEntityName.trim()}
                  className="bg-[#619CD1] hover:bg-[#619CD1]/80 disabled:bg-gray-700 disabled:text-gray-500 text-white px-6 py-3 rounded font-bold flex items-center gap-2 transition-colors min-w-[140px] justify-center"
                >
                  {isAnalyzingNew ? (
                    <Loader2 className="animate-spin" />
                  ) : (
                    <Search size={18} />
                  )}
                  {isAnalyzingNew ? "Analyzing..." : "Analyze & Add"}
                </button>
                <button
                  onClick={() => {
                    setIsAddingEntity(false);
                    setNewEntityName("");
                  }}
                  className="bg-gray-700 hover:bg-gray-600 text-gray-300 px-4 py-3 rounded transition-colors"
                >
                  Cancel
                </button>
              </div>
            </div>
            <p className="text-xs text-gray-500 mt-3">
              * The AI will scan the source text to identify variants and
              generate descriptions.
            </p>
          </div>
        )}
      </div>

      <div className="sticky bottom-6 mt-12 flex justify-between bg-gray-900/90 backdrop-blur-sm p-4 border border-gray-700 rounded-xl shadow-2xl z-20">
        <button
          onClick={onRetake}
          className="px-6 py-2 rounded-lg text-gray-400 hover:text-white hover:bg-gray-800 transition-colors"
        >
          Cancel / Upload Different File
        </button>
        <button
          onClick={() => onConfirm(entities)}
          className="flex items-center gap-2 px-8 py-3 rounded-lg bg-[#619CD1] hover:bg-[#619CD1]/80 text-white font-bold shadow-lg transition-all transform hover:scale-105"
        >
          <Save size={18} /> Confirm Glossary & Start Processing
        </button>
      </div>
    </div>
  );
}
