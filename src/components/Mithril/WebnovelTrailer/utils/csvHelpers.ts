import type { WebnovelTrailerColumnMapping, WebnovelTrailerFrame } from '../types';
import { detectApiForPrompt, stripBgmFromPrompt } from './apiSelector';

/**
 * Parse CSV text into a 2D array of strings.
 * Handles: quoted fields (with commas/newlines), BOM, CRLF.
 */
export function parseCSV(text: string): string[][] {
  const cleaned = text.replace(/^﻿/, '');
  const rows: string[][] = [];
  let row: string[] = [];
  let field = '';
  let inQuotes = false;

  for (let i = 0; i < cleaned.length; i++) {
    const ch = cleaned[i];
    const next = cleaned[i + 1];

    if (inQuotes) {
      if (ch === '"' && next === '"') {
        field += '"';
        i++;
      } else if (ch === '"') {
        inQuotes = false;
      } else {
        field += ch;
      }
    } else {
      if (ch === '"') {
        inQuotes = true;
      } else if (ch === ',') {
        row.push(field);
        field = '';
      } else if (ch === '\r' && next === '\n') {
        row.push(field);
        field = '';
        rows.push(row);
        row = [];
        i++;
      } else if (ch === '\n' || ch === '\r') {
        row.push(field);
        field = '';
        rows.push(row);
        row = [];
      } else {
        field += ch;
      }
    }
  }

  row.push(field);
  if (row.some(f => f.trim() !== '')) {
    rows.push(row);
  }

  return rows;
}

/**
 * Normalize a raw CSV "Video API" cell value to a recognized provider ID.
 */
export function normalizeVideoApiValue(raw: string): string | undefined {
  const s = raw.trim().toLowerCase().replace(/[\s.\-]/g, '');
  if (!s) return undefined;
  if (s === 'sora')                                   return 'sora';
  if (s === 'veo3' || s === 'veo')                    return 'veo3';
  if (s === 'seedance')                               return 'seedance';
  if (s === 'wan22i2v' || s === 'wan22')              return 'wan22_i2v';
  if (s === 'wani2v' || s === 'wan' || s === 'wan1')  return 'wan_i2v';
  if (s === 'grokimaginei2v' || s === 'grokimagine')  return 'grok_imagine_i2v';
  if (s === 'groki2v' || s === 'grok')                return 'grok_i2v';
  return raw.trim() || undefined;
}

/**
 * Auto-detect column mapping from CSV headers.
 * Supports the 31-column reference CSV format and the legacy storyboard CSV format.
 */
export function autoDetectMapping(headers: string[]): WebnovelTrailerColumnMapping {
  const findByName = (...names: string[]) => {
    const idx = headers.findIndex((h) =>
      names.some((n) => h.trim().toLowerCase() === n.toLowerCase())
    );
    return idx > -1 ? (headers[idx] ?? '') : '';
  };

  const h = (idx: number) => headers[idx] ?? '';

  // Video Prompt: detect by name first, then by legacy positions for backward compatibility.
  const videoPromptByName = findByName('Video Prompt', '비디오 프롬프트', '영상 프롬프트');
  const veoPromptHeader = videoPromptByName || h(23) || h(19) || h(31);

  const videoApiCol = findByName('Video API', 'videoapi', 'VideoAPI');

  return {
    // Inherited CsvColumnMapping fields
    frameNumber:         h(1),
    clipLength:          h(2),
    veoPrompt:           veoPromptHeader,
    dialogue:            findByName('Dialogue (En)', 'dialogue_en', 'Dialogue') || h(24),
    sfx:                 findByName('SFX (En)', 'sfx_en', 'SFX') || h(28),
    referenceFilename:   '',
    videoApi:            videoApiCol,
    // New columns
    backgroundId:        h(4),
    background:          h(5),
    backgroundIdA:       h(6),
    backgroundIdB:       h(7),
    backgroundIdC:       h(8),
    backgroundIdD:       h(9),
    story:               h(10),
    attentionDevice:     h(11),
    attentionAction:     h(12),
    attentionExpression: h(13),
    attentionMood:       h(14),
    imagePromptA:        h(15),
    imagePromptB:        h(16),
    imagePromptC:        h(17),
    imagePromptD:        h(18),
    videoPromptA:        findByName('Video Prompt A') || h(19),
    videoPromptB:        findByName('Video Prompt B') || h(20),
    videoPromptC:        findByName('Video Prompt C') || h(21),
    videoPromptD:        findByName('Video Prompt D') || h(22),
    soraPrompt:          findByName('Sora Video Prompt', 'Sora Prompt') || h(24) || h(20),
    veoPromptCol:        findByName('Veo Video Prompt', 'Veo Prompt') || h(25) || h(21),
    pixaiPrompt:         findByName('PixAI Prompt', 'Pixai Prompt') || h(26) || h(22),
    dialogueKo:          findByName('Dialogue (Ko)', 'dialogue_ko') || h(23),
    dialogueEn:          findByName('Dialogue (En)', 'dialogue_en') || h(24),
    narrationKo:         findByName('Narration (Ko)', 'narration_ko') || h(25),
    narrationEn:         findByName('Narration (En)', 'narration_en') || h(26),
    sfxKo:               findByName('SFX (Ko)', 'sfx_ko') || h(27),
    sfxEn:               findByName('SFX (En)', 'sfx_en') || h(28),
    bgmKo:               findByName('BGM (Ko)', 'bgm_ko') || h(29),
    bgmEn:               findByName('BGM (En)', 'bgm_en') || h(30),
  };
}

/**
 * Apply a column mapping to parsed CSV rows and produce WebnovelTrailerFrame[].
 * Each CSV row produces exactly one WebnovelTrailerFrame with 4 embedded image variants.
 */
export function applyMapping(
  headers: string[],
  rows: string[][],
  mapping: WebnovelTrailerColumnMapping,
): WebnovelTrailerFrame[] {
  const idx = (col: string) => (col ? headers.indexOf(col) : -1);
  const get = (row: string[], col: string) =>
    col && idx(col) > -1 ? (row[idx(col)] ?? '').trim() : '';

  const now = Date.now();
  const frames: WebnovelTrailerFrame[] = [];
  let shotGroup = 1;
  let rowIndex = 0;

  for (const row of rows) {
    const baseFrameNumber = get(row, mapping.frameNumber) || String(rowIndex + 1);
    const veoPrompt       = stripBgmFromPrompt(get(row, mapping.veoPrompt));
    const imagePromptA    = get(row, mapping.imagePromptA);
    const imagePromptB    = get(row, mapping.imagePromptB);
    const imagePromptC    = get(row, mapping.imagePromptC);
    const imagePromptD    = get(row, mapping.imagePromptD);
    const videoPromptA    = stripBgmFromPrompt(get(row, mapping.videoPromptA));
    const videoPromptB    = stripBgmFromPrompt(get(row, mapping.videoPromptB));
    const videoPromptC    = stripBgmFromPrompt(get(row, mapping.videoPromptC));
    const videoPromptD    = stripBgmFromPrompt(get(row, mapping.videoPromptD));

    // Row is valid if it has any video prompt or at least one image prompt
    if (!veoPrompt && !videoPromptA && !videoPromptB && !videoPromptC && !videoPromptD && !imagePromptA && !imagePromptB && !imagePromptC && !imagePromptD) {
      rowIndex++;
      continue;
    }

    const soraPrompt      = get(row, mapping.soraPrompt);
    const veoPromptCol    = get(row, mapping.veoPromptCol);
    const pixaiPrompt     = get(row, mapping.pixaiPrompt);
    const videoApiRaw     = normalizeVideoApiValue(get(row, mapping.videoApi));
    const videoApi        = videoApiRaw ?? detectApiForPrompt(videoPromptA || veoPrompt || imagePromptA);
    const clipLength      = get(row, mapping.clipLength).replace(/[^0-9.]/g, '') || '5';
    const dialogue        = get(row, mapping.dialogueEn) || get(row, mapping.dialogue) || undefined;
    const sfx             = get(row, mapping.sfxEn) || get(row, mapping.sfx) || undefined;

    // Parse real sceneIndex/clipIndex from "N-M" frame number (e.g. "1-1", "2-3")
    const parts = baseFrameNumber.split('-');
    const sceneIndex = parts.length >= 2 ? Math.max(0, parseInt(parts[0], 10) - 1) : 0;
    const clipIndex  = parts.length >= 2 ? Math.max(0, parseInt(parts[1], 10) - 1) : rowIndex;

    const frame: WebnovelTrailerFrame = {
      // Base CsvFrame fields
      id:                `frame-${rowIndex}-${now}`,
      rowIndex,
      partIndex:         0,
      frameNumber:       baseFrameNumber,
      veoPrompt:         veoPrompt || imagePromptA || '',
      referenceFilename: '',
      dialogue,
      sfx,
      clipLength,
      videoApi,
      imageData:         null,
      endFrameData:      null,
      imageUrl:          null,
      videoUrl:          null,
      jobId:             null,
      s3FileName:        null,
      status:            'idle',
      // WebnovelTrailerFrame fields
      shotGroup,
      sceneIndex,
      clipIndex,
      selectedVariant:   'A',
      imageUrlA:         null,
      imageUrlB:         null,
      imageUrlC:         null,
      imageUrlD:         null,
      imagePromptA:      imagePromptA || undefined,
      imagePromptB:      imagePromptB || undefined,
      imagePromptC:      imagePromptC || undefined,
      imagePromptD:      imagePromptD || undefined,
      videoPromptA:      videoPromptA || undefined,
      videoPromptB:      videoPromptB || undefined,
      videoPromptC:      videoPromptC || undefined,
      videoPromptD:      videoPromptD || undefined,
      videoPromptOriginA: videoPromptA ? 'csv' : undefined,
      videoPromptOriginB: videoPromptB ? 'csv' : undefined,
      videoPromptOriginC: videoPromptC ? 'csv' : undefined,
      videoPromptOriginD: videoPromptD ? 'csv' : undefined,
      backgroundIdA:     get(row, mapping.backgroundIdA) || undefined,
      backgroundIdB:     get(row, mapping.backgroundIdB) || undefined,
      backgroundIdC:     get(row, mapping.backgroundIdC) || undefined,
      backgroundIdD:     get(row, mapping.backgroundIdD) || undefined,
      attentionDevice:   get(row, mapping.attentionDevice) || undefined,
      attentionAction:   get(row, mapping.attentionAction) || undefined,
      attentionExpression: get(row, mapping.attentionExpression) || undefined,
      attentionMood:     get(row, mapping.attentionMood) || undefined,
      soraPrompt:        soraPrompt || undefined,
      veoPromptOverride: veoPromptCol || undefined,
      pixaiPrompt:       pixaiPrompt || undefined,
      story:             get(row, mapping.story) || undefined,
      dialogueKo:        get(row, mapping.dialogueKo) || undefined,
      narrationKo:       get(row, mapping.narrationKo) || undefined,
      narrationEn:       get(row, mapping.narrationEn) || undefined,
      sfxKo:             get(row, mapping.sfxKo) || undefined,
      bgmKo:             get(row, mapping.bgmKo) || undefined,
      bgmEn:             get(row, mapping.bgmEn) || undefined,
    };

    frames.push(frame);
    shotGroup++;
    rowIndex++;
  }

  return frames;
}
