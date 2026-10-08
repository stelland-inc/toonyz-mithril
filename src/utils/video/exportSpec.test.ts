import { describe, it, expect } from 'vitest';
import {
  normalizeExportOptions,
  canvasSize,
  formatSpec,
  clampVolume,
  clampFade,
  videoFadeFilter,
  audioLevelFilter,
  DEFAULT_EXPORT_OPTIONS,
} from './exportSpec';

describe('normalizeExportOptions', () => {
  it('falls back to defaults for missing or invalid input', () => {
    expect(normalizeExportOptions(undefined)).toEqual(DEFAULT_EXPORT_OPTIONS);
    expect(normalizeExportOptions({ format: 'avi', aspect: '4:3', resolution: 480 })).toEqual(DEFAULT_EXPORT_OPTIONS);
  });
  it('accepts valid values, including a numeric-string resolution', () => {
    expect(normalizeExportOptions({ format: 'mov', aspect: '9:16', resolution: '1080' })).toEqual({
      format: 'mov',
      aspect: '9:16',
      resolution: 1080,
    });
  });
});

describe('canvasSize', () => {
  it('maps aspect + resolution to even pixel sizes', () => {
    expect(canvasSize('16:9', 720)).toEqual({ width: 1280, height: 720 });
    expect(canvasSize('16:9', 1080)).toEqual({ width: 1920, height: 1080 });
    expect(canvasSize('9:16', 720)).toEqual({ width: 720, height: 1280 });
    expect(canvasSize('1:1', 1080)).toEqual({ width: 1080, height: 1080 });
  });
});

describe('formatSpec', () => {
  it('describes mp4 and mov', () => {
    expect(formatSpec('mp4')).toMatchObject({ extension: 'mp4', contentType: 'video/mp4', muxer: 'mp4' });
    expect(formatSpec('mov')).toMatchObject({ extension: 'mov', contentType: 'video/quicktime', muxer: 'mov' });
  });
});

describe('clips: volume and fades', () => {
  it('clamps volume to 0..2 and defaults to 1', () => {
    expect(clampVolume(undefined)).toBe(1);
    expect(clampVolume(5)).toBe(2);
    expect(clampVolume(-1)).toBe(0);
    expect(clampVolume(0)).toBe(0);
  });
  it('caps each fade at half the clip', () => {
    expect(clampFade(0.5, 4)).toBe(0.5);
    expect(clampFade(3, 4)).toBe(2);
    expect(clampFade(0, 4)).toBe(0);
    expect(clampFade(undefined, 4)).toBe(0);
  });
  it('builds video fade filters positioned from the clip end', () => {
    expect(videoFadeFilter(0.5, 0.5, 4)).toBe(',fade=t=in:st=0:d=0.500,fade=t=out:st=3.500:d=0.500');
    expect(videoFadeFilter(0, 0, 4)).toBe('');
  });
  it('builds audio filters: mute, volume and fades', () => {
    expect(audioLevelFilter(0, 0, 0, 4)).toBe(',volume=0.000');
    expect(audioLevelFilter(1, 0, 0, 4)).toBe('');
    expect(audioLevelFilter(1.5, 0.5, 0.5, 4)).toBe(',volume=1.500,afade=t=in:st=0:d=0.500,afade=t=out:st=3.500:d=0.500');
  });
});
