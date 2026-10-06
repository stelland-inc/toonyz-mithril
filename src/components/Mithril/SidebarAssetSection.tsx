"use client";

import { useState, useRef, useEffect } from "react";
import { ChevronDown, ChevronRight, User, Package, ImageIcon, Pencil, X } from "lucide-react";
import { useMithril } from "./MithrilContext";
import { useLanguage } from "@/contexts/LanguageContext";
import type { PropMetadata } from "./PropDesigner/types";
import type { BackgroundMetadata } from "./BgSheetGenerator/types";
import { getBackgroundSlotNumber } from "./shared/backgroundResolution";
import { getPipelineStages } from "./config/projectTypes";
import { shortDisplayName } from "./shared/displayName";
import { focusCard } from "./shared/SheetViews";
import { CHARACTER_HUB_PROJECT_TYPES } from "./config/projectTypes";

interface AssetCardProps {
  imageUrl: string;
  name: string;
  onRename?: (newName: string) => Promise<void>;
  onRemove?: () => Promise<void>;
  onClick?: () => void;
  /** "wide" renders the thumbnail at 4:3 (character boxes); default is square. */
  aspect?: "square" | "wide";
}

function AssetCard({ imageUrl, name, onRename, onRemove, onClick, aspect = "square" }: AssetCardProps) {
  const { t } = useLanguage();
  const [editing, setEditing] = useState(false);
  const [draft, setDraft] = useState(name);
  const inputRef = useRef<HTMLInputElement>(null);

  useEffect(() => {
    if (editing) inputRef.current?.select();
  }, [editing]);

  const commit = async () => {
    const trimmed = draft.trim();
    if (trimmed && trimmed !== name) {
      await onRename?.(trimmed);
    } else {
      setDraft(name);
    }
    setEditing(false);
  };

  return (
    <div className="flex items-center gap-3 rounded-lg bg-white/[0.04] border border-white/[0.08] hover:bg-white/[0.07] hover:border-white/[0.14] transition-colors p-2">
      <button
        type="button"
        onClick={onClick}
        disabled={!onClick}
        className={`${aspect === "wide" ? "h-12 w-16" : "h-12 w-12"} shrink-0 overflow-hidden rounded-md bg-white/[0.06] disabled:cursor-default`}
        title={onClick ? name : undefined}
      >
        {imageUrl ? (
          <img src={imageUrl} alt={name} className="h-full w-full object-cover" />
        ) : (
          <User className="m-auto h-5 w-5 text-white/35" />
        )}
      </button>
      {editing ? (
        <input
          ref={inputRef}
          value={draft}
          onChange={e => setDraft(e.target.value)}
          onBlur={commit}
          onKeyDown={e => {
            if (e.key === "Enter") commit();
            if (e.key === "Escape") { setDraft(name); setEditing(false); }
          }}
          className="flex-1 min-w-0 rounded border border-white/[0.12] bg-black/40 px-1.5 py-0.5 text-xs font-medium text-white/90 outline-none focus:ring-1 focus:ring-[#619CD1]"
        />
      ) : (
        <p className="flex-1 truncate text-xs font-medium text-white/90" title={name}>{shortDisplayName(name)}</p>
      )}
      <div className="flex shrink-0 items-center gap-1">
        {onRename && !editing && (
          <button
            onClick={() => { setDraft(name); setEditing(true); }}
            className="text-white/55 hover:text-white/90 transition-colors"
            title={t("mithril_asset_rename")}
          >
            <Pencil className="h-3 w-3" />
          </button>
        )}
        {onRemove && (
          <button
            onClick={onRemove}
            className="text-white/55 hover:text-red-400 transition-colors"
            title={t("mithril_asset_remove")}
          >
            <X className="h-3 w-3" />
          </button>
        )}
      </div>
    </div>
  );
}

interface SubsectionProps {
  label: string;
  icon: React.ReactNode;
  count: number;
  children: React.ReactNode;
}

function Subsection({ label, icon, count, children }: SubsectionProps) {
  const [open, setOpen] = useState(true);
  return (
    <div className="flex flex-col gap-2">
      <button
        onClick={() => setOpen(v => !v)}
        className="flex w-full items-center gap-1.5 text-left"
      >
        {open
          ? <ChevronDown className="h-3.5 w-3.5 shrink-0 text-white/45" />
          : <ChevronRight className="h-3.5 w-3.5 shrink-0 text-white/45" />
        }
        <span className="flex items-center gap-1 text-xs font-medium text-white/55">
          {icon}
          {label}
        </span>
        <span className="ml-auto text-xs tabular-nums text-white/45">{count}</span>
      </button>
      {open && <div className="flex flex-col gap-1.5">{children}</div>}
    </div>
  );
}

type PropWithImage = PropMetadata & { designSheetImageRef: string };
const BACKGROUND_ANGLES = [
  "Front View",
  "Worm View",
  "Character A View",
  "Character B View",
  "Rear View",
  "Bird's Eye View",
  "Over-Shoulder A",
  "Over-Shoulder B",
  "Floor Close-up",
];

type BackgroundWithImage = { bg: BackgroundMetadata; imageUrl: string; angle: string; slotLabel: string };

export default function SidebarAssetSection() {
  const { t } = useLanguage();
  const {
    propDesignerGenerator, bgSheetGenerator, characterSheetGenerator, renameProp, unpushProp, unpushBg,
    currentStage, setCurrentStage, projectType, uiMode,
  } = useMithril();

  // Bug fix: this used to just scroll to `prop-card-{id}`, which only works
  // when PropDesigner is already mounted on screen. From any other stage the
  // element doesn't exist, so the click silently did nothing. Navigate to the
  // PropDesigner stage first (when not already there), then scroll once its
  // cards have had a chance to mount.
  // On the character hub every sheet is on the page already (characters, items and backgrounds are stacked), so a
  // click only has to bring the card into view: no stage change, and it works whichever tab is on top.
  const inHub =
    (CHARACTER_HUB_PROJECT_TYPES as readonly string[]).includes(projectType) && [3, 5, 6].includes(currentStage);

  const goToCharacterCard = (propId: string) => {
    if (inHub) {
      focusCard(`prop-card-${propId}`);
      return;
    }
    const propDesignerStage = getPipelineStages(projectType, uiMode).find(
      (s) => s.component === "PropDesigner"
    );
    const scrollToCard = () => {
      document
        .getElementById(`prop-card-${propId}`)
        ?.scrollIntoView({ behavior: "smooth", block: "center" });
    };
    if (propDesignerStage && currentStage !== propDesignerStage.id) {
      setCurrentStage(propDesignerStage.id);
      // Give PropDesigner a render pass to mount before scrolling to the card.
      setTimeout(scrollToCard, 300);
    } else {
      scrollToCard();
    }
  };

  // Characters of the character-sheet stage: the sidebar lists these (image optional —
  // boxes start empty in character-setup mode) and jumps to the matching card on click.
  const goToSheetCharacter = (characterId: string) => {
    if (inHub) {
      focusCard(`charsheet-card-${characterId}`);
      return;
    }
    const sheetStage = getPipelineStages(projectType, uiMode).find(
      (s) => s.component === "CharacterSheetGenerator"
    );
    const scrollToCard = () => {
      document
        .getElementById(`charsheet-card-${characterId}`)
        ?.scrollIntoView({ behavior: "smooth", block: "center" });
    };
    if (sheetStage && currentStage !== sheetStage.id) {
      setCurrentStage(sheetStage.id);
      setTimeout(scrollToCard, 300);
    } else {
      scrollToCard();
    }
  };

  const sheetCharacters = (characterSheetGenerator.result?.characters ?? []).map((c) => ({
    id: c.id,
    name: c.name,
    imageUrl: c.masterSheetImageId || c.profileImageId || "",
  }));

  const allProps = propDesignerGenerator.result?.props ?? [];
  const characters = allProps.filter((p): p is PropWithImage =>
    p.category === "character" && !!p.designSheetImageRef && p.pushedToAssets === true
  );
  const objects = allProps.filter((p): p is PropWithImage =>
    p.category === "object" && !!p.designSheetImageRef && p.pushedToAssets === true
  );

  const activeBgPartIndex = bgSheetGenerator.activeBgPartIndex ?? 0;
  const backgrounds: BackgroundWithImage[] = (bgSheetGenerator.result?.backgrounds ?? [])
    .filter(bg => bg.pushedToAssets === true && (bg.partIndex ?? 0) === activeBgPartIndex)
    .sort((a, b) => a.name.localeCompare(b.name, undefined, { numeric: true }))
    .flatMap((bg, bgSortedIndex) => {
      const angleItems = (bg.images ?? [])
        .filter(i => !!i.imageId && (!bg.pushedAngles || bg.pushedAngles.includes(i.angle)))
        .map(i => {
          const standardAngleIndex = BACKGROUND_ANGLES.indexOf(i.angle);
          const slotLabel = standardAngleIndex >= 0
            ? `${getBackgroundSlotNumber(bg, bgSortedIndex)}-${standardAngleIndex + 1}`
            : i.angle;
          return { bg, imageUrl: i.imageId ?? "", angle: i.angle, slotLabel };
        });
      // Master-only background (no angle images): show the master as ONE asset.
      if (angleItems.length === 0 && bg.referenceImageUrl && (!bg.pushedAngles || bg.pushedAngles.includes("master"))) {
        return [{
          bg,
          imageUrl: bg.referenceImageUrl,
          angle: "master",
          slotLabel: getBackgroundSlotNumber(bg, bgSortedIndex),
        }];
      }
      return angleItems;
    })
    .filter(item => item.imageUrl !== "");

  // The list follows the stage picked in the sidebar's hub switcher (3=character,
  // 5=item, 6=background — same ids as Mithril.tsx's CHARACTER_HUB_STAGES). Any other
  // stage (image/video generation, ...) keeps showing every asset type.
  const stageKind: "character" | "object" | "background" | null =
    currentStage === 3 ? "character" : currentStage === 5 ? "object" : currentStage === 6 ? "background" : null;
  const showCharacters =
    (stageKind === null || stageKind === "character") && (sheetCharacters.length > 0 || characters.length > 0);
  const showObjects = (stageKind === null || stageKind === "object") && objects.length > 0;
  const showBackgrounds = (stageKind === null || stageKind === "background") && backgrounds.length > 0;

  if (!showCharacters && !showObjects && !showBackgrounds) {
    return null;
  }

  return (
    <div className="flex flex-col gap-3">
      <p className="text-xs font-semibold uppercase tracking-wider text-white/45">
        {t("mithril_assets_section")}
      </p>
      {showCharacters && (
        <Subsection
          label={t("mithril_assets_characters")}
          icon={<User className="h-3.5 w-3.5" />}
          count={sheetCharacters.length > 0 ? sheetCharacters.length : characters.length}
        >
          {sheetCharacters.length > 0
            ? sheetCharacters.map(c => (
                <AssetCard
                  key={c.id}
                  aspect="wide"
                  imageUrl={c.imageUrl}
                  name={c.name}
                  onClick={() => goToSheetCharacter(c.id)}
                />
              ))
            : characters.map(p => (
                <AssetCard
                  key={p.id}
                  aspect="wide"
                  imageUrl={p.designSheetImageRef}
                  name={p.name}
                  onRename={newName => renameProp(p.id, newName)}
                  onRemove={() => unpushProp(p.id)}
                  onClick={() => goToCharacterCard(p.id)}
                />
              ))}
        </Subsection>
      )}
      {showObjects && (
        <Subsection label={t("mithril_assets_objects")} icon={<Package className="h-3.5 w-3.5" />} count={objects.length}>
          {objects.map(p => (
            <AssetCard
              key={p.id}
              imageUrl={p.designSheetImageRef}
              name={p.name}
              onRename={newName => renameProp(p.id, newName)}
              onRemove={() => unpushProp(p.id)}
              onClick={() => goToCharacterCard(p.id)}
            />
          ))}
        </Subsection>
      )}
      {showBackgrounds && (
        <Subsection label={t("mithril_assets_backgrounds")} icon={<ImageIcon className="h-3.5 w-3.5" />} count={backgrounds.length}>
          {backgrounds.map(({ bg, imageUrl, angle, slotLabel }) => (
            <AssetCard
              key={`${bg.id}-${angle}`}
              imageUrl={imageUrl}
              name={slotLabel}
              onRemove={() => unpushBg(bg.id, angle)}
            />
          ))}
        </Subsection>
      )}
    </div>
  );
}
