import { request } from '../api';
import type { VoiceRuntime } from '../audio/voice-runtime';
import { createVoiceRuntime } from '../audio/runtime-factory';
import type { CommandResult, SettingsSnapshot } from '../commands/commandStore';
import type { CatalogState } from './catalog';
import { createCatalogStore } from './catalog';
import type { VoiceState } from './connection';
import { createVoiceConnection } from './connection';
import type { ConversationState } from './conversations';
import { createConversationStore } from './conversations';
import { bindVoicePage } from './pageLifecycle';
import { createMeterController } from './meters';
import { prefetchGreetings } from './greeting';
import { browserStorage } from '../storage';

export type DevOverlay = 'none' | 'memory_work' | 'confirming' | 'muted' | 'error';

export interface StudioBoot {
  voice: VoiceState;
  catalog: CatalogState;
  conversation: ConversationState;
  restoreLanguage: boolean;
  setArabic(value: boolean): void;
  hydrateSettings(settings: Partial<SettingsSnapshot>): void;
  applyCommand(result: CommandResult): boolean | void;
  /** The sidebar's New conversation flow; false means creation failed. */
  newConversation(): Promise<boolean>;
  setDevOverlay(value: DevOverlay): void;
  run(work: () => Promise<void>, onError?: (error: unknown) => void): Promise<void>;
  getLanguage(): 'ar' | 'en';
  onVoiceError(error: unknown): void;
}

export function bootStudio(options: StudioBoot) {
  const { voice, catalog, conversation } = options;
  if (import.meta.env.DEV) {
    const params = new URLSearchParams(location.search);
    const fixture = params.get('phase');
    const overlay = params.get('overlay');
    if (fixture === 'idle' || fixture === 'disconnected' || fixture === 'connecting') voice.transportStatus = fixture;
    else if (fixture === 'listening' || fixture === 'thinking' || fixture === 'speaking') voice.agentState = fixture;
    if (overlay === 'memory_work' || overlay === 'confirming' || overlay === 'muted' || overlay === 'error')
      options.setDevOverlay(overlay);
  }
  // Blocked storage must not abort mount: these are presentation preferences
  // and every default below matches the missing-storage behaviour.
  const storage = browserStorage();
  if (options.restoreLanguage) options.setArabic(storage?.getItem('sarjy-language') === 'ar');
  // Voice selection is server-owned; the retired local-only key is ignored.
  storage?.removeItem('sarjy-voice-id');

  const runtime: VoiceRuntime = createVoiceRuntime();
  const meters = createMeterController(
    voice,
    () => runtime,
    () => voice.live !== null,
    () => voice.muted,
  );
  const catalogStore = createCatalogStore(catalog, {
    onSettings: (settings) => {
      options.hydrateSettings(settings);
      // The saved voice (or the server default) is the one this call will hear.
      prefetchGreetings(settings.approved_voice_id);
    },
    onVoiceSaved: (result) => options.applyCommand(result),
  });
  const connection = createVoiceConnection(voice, {
    ensureConversation: () => conversations!.ensureConversation(),
    getConversationId: () => conversation.current,
    refresh: () => conversations!.refresh(),
    getRuntime: () => runtime,
    getLanguage: () => options.getLanguage(),
    applyCommand: (result) => options.applyCommand(result),
    newConversation: () => options.newConversation(),
    resyncSettings: () => void catalogStore.loadSettings(),
    // The server fell back from a dead or unreachable saved voice: adopt its settings.
    onVoiceFallback: () => void catalogStore.loadSettings(),
    getVoice: () => {
      const name = catalog.voices.find((entry) => entry.id === catalog.voiceId)?.name || catalog.voiceId;
      return { id: catalog.voiceId, name };
    },
    meters,
  });
  const conversations = createConversationStore(conversation, {
    getLive: () => voice.live !== null,
    endVoice: () => connection.end(),
  });
  const dispose = bindVoicePage({
    runtime,
    onEvent: (event) => connection.handleEvent(event),
    bootstrap: () =>
      options.run(async () => {
        await request('demo-session', {});
        await catalogStore.loadSettings();
        // The list fills the history sidebar, but opening Sarjy always starts a new conversation (owner, 2 Dec):
        // nothing is selected, and the first call or message creates the chat (ensureConversation).
        await conversations.reload();
      }),
    getLive: () => voice.live,
    endExpired: () => void options.run(() => connection.end(), options.onVoiceError),
    refresh: () => conversations.refresh(),
    stopGreeting: () => connection.stopGreeting(),
  });

  return {
    runtime,
    connection,
    conversations,
    catalogStore,
    cleanup: () => {
      conversations.dispose();
      connection.dispose();
      meters.teardownMeters();
      dispose();
    },
  };
}

export type StudioBootResult = ReturnType<typeof bootStudio>;
