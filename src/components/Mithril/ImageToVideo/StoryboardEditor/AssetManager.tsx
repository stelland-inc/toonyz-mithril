"use client";

import React, { useRef, useState } from 'react';
import { Upload, Trash2, User, ImageIcon, ChevronDown, ChevronUp } from 'lucide-react';
import type { Asset } from './types';
import { Button } from '@/components/shadcnUI/Button';
import { Input } from '@/components/shadcnUI/Input';

interface AssetManagerProps {
  assets: Asset[];
  onAddAssets: (type: 'character' | 'background', files: FileList) => void;
  onUpdateAssetTags: (id: string, tags: string) => void;
  onDeleteAsset: (id: string) => void;
}

export const AssetManager: React.FC<AssetManagerProps> = ({
  assets,
  onAddAssets,
  onUpdateAssetTags,
  onDeleteAsset,
}) => {
  const charInputRef = useRef<HTMLInputElement>(null);
  const bgInputRef = useRef<HTMLInputElement>(null);
  const [showCharacters, setShowCharacters] = useState(true);
  const [showBackgrounds, setShowBackgrounds] = useState(true);

  const characters = assets.filter((a) => a.type === 'character');
  const backgrounds = assets.filter((a) => a.type === 'background');

  const handleCharUpload = (e: React.ChangeEvent<HTMLInputElement>) => {
    if (e.target.files) {
      onAddAssets('character', e.target.files);
      e.target.value = '';
    }
  };

  const handleBgUpload = (e: React.ChangeEvent<HTMLInputElement>) => {
    if (e.target.files) {
      onAddAssets('background', e.target.files);
      e.target.value = '';
    }
  };

  return (
    <div className="w-full space-y-4">
      {/* Asset Manager Header */}
      <div className="bg-slate-800/60 rounded-xl p-4 border border-slate-700/50">
        <h2 className="text-[10px] font-bold text-yellow-500 uppercase tracking-widest mb-1">
          Asset Manager
        </h2>
        <p className="text-[10px] text-gray-500">
          {assets.length} assets loaded
        </p>
      </div>

      <div className="space-y-4">
        {/* Characters Section */}
        <div className="bg-slate-800/60 rounded-xl p-4 border border-slate-700/50">
          <Button
            variant="ghost"
            onClick={() => setShowCharacters(!showCharacters)}
            className="h-auto w-full justify-between p-0 text-left mb-3 hover:bg-transparent"
          >
            <div className="flex items-center gap-2">
              <User className="w-4 h-4 text-indigo-400" />
              <span className="text-[10px] font-bold text-indigo-400 uppercase tracking-widest">
                Characters ({characters.length})
              </span>
            </div>
            {showCharacters ? (
              <ChevronUp className="w-4 h-4 text-gray-600" />
            ) : (
              <ChevronDown className="w-4 h-4 text-gray-600" />
            )}
          </Button>

          {showCharacters && (
            <div className="space-y-2">
              <Button
                variant="ghost"
                onClick={() => charInputRef.current?.click()}
                className="h-auto w-full p-3 border-2 border-dashed border-slate-600 rounded-xl hover:border-indigo-500 transition-colors gap-2 text-gray-500 hover:text-indigo-400 hover:bg-transparent"
              >
                <Upload className="w-4 h-4" />
                <span className="text-xs font-bold">Add Characters</span>
              </Button>
              <input
                ref={charInputRef}
                type="file"
                multiple
                accept="image/*"
                onChange={handleCharUpload}
                className="hidden"
              />

              <div className="grid grid-cols-2 gap-2">
                {characters.map((asset) => (
                  <AssetCard
                    key={asset.id}
                    asset={asset}
                    onUpdateTags={onUpdateAssetTags}
                    onDelete={onDeleteAsset}
                  />
                ))}
              </div>
            </div>
          )}
        </div>

        {/* Backgrounds Section */}
        <div className="bg-slate-800/60 rounded-xl p-4 border border-slate-700/50">
          <Button
            variant="ghost"
            onClick={() => setShowBackgrounds(!showBackgrounds)}
            className="h-auto w-full justify-between p-0 text-left mb-3 hover:bg-transparent"
          >
            <div className="flex items-center gap-2">
              <ImageIcon className="w-4 h-4 text-emerald-400" />
              <span className="text-[10px] font-bold text-emerald-400 uppercase tracking-widest">
                Backgrounds ({backgrounds.length})
              </span>
            </div>
            {showBackgrounds ? (
              <ChevronUp className="w-4 h-4 text-gray-600" />
            ) : (
              <ChevronDown className="w-4 h-4 text-gray-600" />
            )}
          </Button>

          {showBackgrounds && (
            <div className="space-y-2">
              <Button
                variant="ghost"
                onClick={() => bgInputRef.current?.click()}
                className="h-auto w-full p-3 border-2 border-dashed border-slate-600 rounded-xl hover:border-emerald-500 transition-colors gap-2 text-gray-500 hover:text-emerald-400 hover:bg-transparent"
              >
                <Upload className="w-4 h-4" />
                <span className="text-xs font-bold">Add Backgrounds</span>
              </Button>
              <input
                ref={bgInputRef}
                type="file"
                multiple
                accept="image/*"
                onChange={handleBgUpload}
                className="hidden"
              />

              <div className="grid grid-cols-2 gap-2">
                {backgrounds.map((asset) => (
                  <AssetCard
                    key={asset.id}
                    asset={asset}
                    onUpdateTags={onUpdateAssetTags}
                    onDelete={onDeleteAsset}
                  />
                ))}
              </div>
            </div>
          )}
        </div>
      </div>
    </div>
  );
};

// Asset card sub-component (compact for 2-column grid)
const AssetCard: React.FC<{
  asset: Asset;
  onUpdateTags: (id: string, tags: string) => void;
  onDelete: (id: string) => void;
}> = ({ asset, onUpdateTags, onDelete }) => {
  const [isEditing, setIsEditing] = useState(false);
  const [editTags, setEditTags] = useState(asset.tags);

  const handleSave = () => {
    onUpdateTags(asset.id, editTags);
    setIsEditing(false);
  };

  return (
    <div className="bg-slate-900/50 rounded-lg p-1.5 border border-slate-700/50 group">
      <div className="relative aspect-square rounded overflow-hidden bg-black mb-1">
        <img
          src={asset.image.startsWith('data:') || asset.image.startsWith('http') ? asset.image : `data:image/jpeg;base64,${asset.image}`}
          alt={asset.tags}
          className="w-full h-full object-cover"
        />
        <Button
          variant="ghost"
          onClick={() => onDelete(asset.id)}
          className="h-auto w-auto absolute top-0.5 right-0.5 p-0.5 bg-red-600/80 hover:bg-red-600 rounded opacity-0 group-hover:opacity-100 transition-opacity"
        >
          <Trash2 className="w-2.5 h-2.5 text-white" />
        </Button>
      </div>

      {isEditing ? (
        <div className="space-y-1">
          <Input
            type="text"
            value={editTags}
            onChange={(e) => setEditTags(e.target.value)}
            className="w-full h-auto px-1.5 py-0.5 !text-[9px] bg-slate-900 border-slate-600 text-gray-200 focus-visible:border-cyan-500"
            placeholder="Tags"
          />
          <div className="flex gap-1">
            <Button
              onClick={handleSave}
              className="h-auto flex-1 px-1 py-0.5 text-[8px] bg-[#619CD1] hover:bg-[#4A84BA] rounded font-bold"
            >
              Save
            </Button>
            <Button
              variant="ghost"
              onClick={() => setIsEditing(false)}
              className="h-auto flex-1 px-1 py-0.5 text-[8px] bg-slate-700 hover:bg-slate-600 rounded font-bold"
            >
              Cancel
            </Button>
          </div>
        </div>
      ) : (
        <Button
          variant="ghost"
          onClick={() => setIsEditing(true)}
          className="h-auto w-full justify-start p-0 text-left hover:bg-transparent"
        >
          <p className="text-[8px] text-gray-400 font-mono truncate hover:text-cyan-400 transition-colors">
            {asset.tags || 'No tags'}
          </p>
        </Button>
      )}
    </div>
  );
};
