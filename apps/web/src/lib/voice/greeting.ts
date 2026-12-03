/**
 * Browser-played greeting audio. The worker is silent for these sessions, so
 * the clip is the only thing masking its cold start.
 */

import type { SessionIntro } from '../api';
import { browserStorage } from '../storage';

export interface VoiceGreeting {
  text: string;
  kind: 'full' | 'short';
}

/** Internal greeting record; the attempt id survives Svelte's state proxying. */
export interface ActiveGreeting extends VoiceGreeting {
  attempt: number;
  /** The clip being played (`<voice>/<kind>.mp3`), so a late server answer in another voice can replace it. */
  asset?: string;
}

export interface GreetingPlayer {
  /** Unlock audio inside the click's call stack, before any await. */
  prepare(): void;
  /** Resolve on the ended event, or 'failed' on error, rejection, 404, stop or a stalled clip. Never rejects. */
  play(url: string, onPlaying?: () => void): Promise<'ended' | 'failed'>;
  stop(): void;
  readonly playing: boolean;
}

/** Well over twice the longest clip (~20 s), so only a genuinely stalled clip hits it. */
export const GREETING_MAX_PLAY_MS = 45_000;

/**
 * How long the greeting may wait after the press for the room to connect. The
 * clip plays at the first of this deadline and a connected room, so a slow
 * connect never leaves silence after a short returning-user clip.
 */
export const GREETING_MAX_HOLD_MS = 1500;

/** The last intro the server sent; the deadline fallback when a call is slow. */
export type GreetingIntro = Pick<SessionIntro, 'asset' | 'kind' | 'text'>;

const LAST_INTRO_KEY = 'sarjy-last-intro';

export function rememberLastIntro(intro: GreetingIntro | null | undefined): void {
  if (!intro) return;
  try {
    browserStorage().setItem(
      LAST_INTRO_KEY,
      JSON.stringify({ asset: intro.asset, kind: intro.kind, text: intro.text }),
    );
  } catch {
    /* remembering the clip is best effort */
  }
}

/**
 * Point the remembered clip at the owner's current voice. The remembered clip plays when a call is slow to start,
 * so without this a changed voice greets in the old one while the call answers in the new (owner, 3 Dec).
 */
export function retargetLastIntro(voiceId: string | null | undefined): void {
  const intro = readLastIntro();
  if (!intro) return;
  const voice = voiceId || DEFAULT_GREETING_VOICE;
  const asset = `${voice}/${intro.kind}.mp3`;
  if (asset !== intro.asset) rememberLastIntro({ ...intro, asset });
}

export function readLastIntro(): GreetingIntro | null {
  try {
    const raw = browserStorage().getItem(LAST_INTRO_KEY);
    if (!raw) return null;
    const parsed = JSON.parse(raw) as Partial<GreetingIntro> | null;
    if (!parsed || typeof parsed.asset !== 'string' || typeof parsed.text !== 'string') return null;
    if (parsed.kind !== 'full' && parsed.kind !== 'short') return null;
    return { asset: parsed.asset, kind: parsed.kind, text: parsed.text };
  } catch {
    return null;
  }
}

export interface GreetingPlayerOptions {
  maxPlayMs?: number;
}

/** Stop the clip and drop its caption. */
export function clearGreeting(state: { greeting: ActiveGreeting | null }, player: GreetingPlayer): void {
  player.stop();
  state.greeting = null;
}

/** One silent frame, played muted to unlock the element for later playback. */
const SILENT_AUDIO = 'data:audio/wav;base64,UklGRiQAAABXQVZFZm10IBAAAAABAAEAQB8AAEAfAAABAAgAZGF0YQAAAAA=';

/** The server's configured default when the owner has saved no voice. */
const DEFAULT_GREETING_VOICE = 'aura-2-thalia-en';

interface ActivePlayback {
  audio: HTMLAudioElement;
  resolve(outcome: 'ended' | 'failed'): void;
  onEnded(): void;
  onError(): void;
  onPlaying(): void;
  timeout: ReturnType<typeof setTimeout> | null;
}

export function createBrowserGreetingPlayer(options: GreetingPlayerOptions = {}): GreetingPlayer {
  const maxPlayMs = options.maxPlayMs ?? GREETING_MAX_PLAY_MS;
  let element: HTMLAudioElement | null = null;
  let active: ActivePlayback | null = null;
  let playToken = 0;

  function ensureElement(): HTMLAudioElement | null {
    if (element) return element;
    try {
      if (typeof Audio === 'undefined') return null;
      element = new Audio();
      element.preload = 'auto';
    } catch {
      element = null;
    }
    return element;
  }

  function finish(outcome: 'ended' | 'failed') {
    const current = active;
    if (!current) return;
    active = null;
    if (current.timeout !== null) clearTimeout(current.timeout);
    current.audio.removeEventListener('ended', current.onEnded);
    current.audio.removeEventListener('error', current.onError);
    current.audio.removeEventListener('playing', current.onPlaying);
    current.resolve(outcome);
  }

  return {
    prepare() {
      const audio = ensureElement();
      if (!audio || active) return;
      try {
        audio.muted = true;
        audio.src = SILENT_AUDIO;
        audio.load();
        const started = audio.play();
        if (started && typeof started.catch === 'function') started.catch(() => {});
      } catch {
        /* unlock is best effort: play() still reports a blocked autoplay */
      }
    },

    play(url, onPlaying) {
      const audio = ensureElement();
      if (!audio) return Promise.resolve('failed');
      finish('failed');
      playToken += 1;
      // Stop the previous clip before swapping sources so its queued events
      // cannot resolve the new playback.
      try {
        audio.pause();
      } catch {
        /* pause is best effort */
      }
      return new Promise<'ended' | 'failed'>((resolve) => {
        const token = playToken;
        const onEnded = () => {
          if (token === playToken) finish('ended');
        };
        const onError = () => {
          if (token === playToken) finish('failed');
        };
        let playingMarked = false;
        const handlePlaying = () => {
          if (token !== playToken || playingMarked) return;
          playingMarked = true;
          onPlaying?.();
        };
        const timeout =
          maxPlayMs > 0
            ? setTimeout(() => {
                if (token === playToken) finish('failed');
              }, maxPlayMs)
            : null;
        active = { audio, resolve, onEnded, onError, onPlaying: handlePlaying, timeout };
        try {
          audio.muted = false;
          audio.src = url;
        } catch {
          if (token === playToken) finish('failed');
          return;
        }
        audio.addEventListener('ended', onEnded);
        audio.addEventListener('error', onError);
        audio.addEventListener('playing', handlePlaying);
        try {
          const started = audio.play();
          if (started && typeof started.catch === 'function') {
            started.catch(() => {
              if (token === playToken) finish('failed');
            });
          }
        } catch {
          if (token === playToken) finish('failed');
        }
      });
    },

    stop() {
      const audio = element;
      finish('failed');
      if (!audio) return;
      try {
        audio.pause();
        audio.removeAttribute('src');
        audio.load();
      } catch {
        /* stopping is best effort */
      }
    },

    get playing() {
      return active !== null;
    },
  };
}

/** Warm the two clips for the voice this browser is most likely to hear. */
export function prefetchGreetings(voiceId: string | null | undefined): void {
  if (typeof fetch === 'undefined') return;
  const voice = voiceId || DEFAULT_GREETING_VOICE;
  for (const kind of ['full', 'short'] as const) {
    try {
      void fetch(`/greetings/${encodeURIComponent(voice)}/${kind}.mp3`, {
        cache: 'force-cache',
        priority: 'low',
      }).catch(() => {});
    } catch {
      /* prefetch is best effort */
    }
  }
}
