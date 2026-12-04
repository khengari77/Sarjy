/**
 * Wheel-of-emotions tones (PERSONA_ENABLED): the server's offered list, saving one, and the Settings control state.
 * The list comes from `GET /v1/tones`, so the wheel stays defined once, on the server.
 */

import { request, type SettingsActionResult } from '../api';

export interface ToneGroup {
  sector: string;
  tones: string[];
}

export interface ToneOffer {
  enabled: boolean;
  groups: ToneGroup[];
}

/** What the Settings control needs: the tone (`null` is Sarjy's own self), a save in flight, the last failure. */
export interface ToneControl {
  tone: string | null;
  saving: boolean;
  error: string;
  set: (tone: string | null) => Promise<boolean>;
}

const LABELS: Record<string, string> = {
  accepted: 'Accepted (supportive)',
  intimate: 'Intimate (warm)',
  powerful: 'Powerful (decisive)',
  critical: 'Critical (honest critique)',
};

const SECTORS: Record<string, string> = { neutral: 'Neutral', happy: 'Happy', surprise: 'Surprise', anger: 'Anger' };

export function toneLabel(tone: string): string {
  return LABELS[tone] ?? tone.charAt(0).toUpperCase() + tone.slice(1);
}

export function sectorLabel(sector: string): string {
  return SECTORS[sector] ?? sector.charAt(0).toUpperCase() + sector.slice(1);
}

function isGroup(value: unknown): value is ToneGroup {
  if (typeof value !== 'object' || value === null) return false;
  const group = value as Record<string, unknown>;
  return (
    typeof group.sector === 'string' &&
    Array.isArray(group.tones) &&
    group.tones.every((tone) => typeof tone === 'string')
  );
}

export function parseToneOffer(value: unknown): ToneOffer | null {
  if (typeof value !== 'object' || value === null) return null;
  const offer = value as Record<string, unknown>;
  if (typeof offer.enabled !== 'boolean' || !Array.isArray(offer.groups) || !offer.groups.every(isGroup)) return null;
  return { enabled: offer.enabled, groups: offer.groups };
}

/** The offered tones, or `null` when they cannot be loaded (the control then stays hidden). */
export async function loadToneOffer(): Promise<ToneOffer | null> {
  try {
    return parseToneOffer(await request<unknown>('tones'));
  } catch {
    return null;
  }
}

export function toneRequestId(tone: string | null, revision: number): string {
  return `tone:${revision}:${tone ?? 'self'}`;
}

/** Persist the tone owner-side; the server snapshot is authoritative. */
export async function saveTone(tone: string | null, expectedRevision: number): Promise<SettingsActionResult> {
  return request<SettingsActionResult>('settings/actions', {
    request_id: toneRequestId(tone, expectedRevision),
    expected_revision: expectedRevision,
    action: { kind: 'SetTone', tone },
  });
}

/** The same sentence the voice command speaks (app.domain.commands._tone_outcome). */
export function toneSpoken(tone: string | null, changed: boolean): string {
  if (tone === null) return changed ? 'Back to my usual self from my next reply.' : "I'm already my usual self.";
  return changed ? `Okay, ${tone} from my next reply.` : `I'm already ${tone}.`;
}
