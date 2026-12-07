/** The Settings tone control's state: one save at a time, through the same settings path as the voice command. */

import type { CommandResult, CommandState } from './commandStore';
import { saveTone, toneRequestId, toneSpoken, type ToneControl } from './tone';

const REVISION_CONFLICT = 'SETTINGS_REVISION_CONFLICT';

type ApplyResult = (result: CommandResult) => boolean;
type RecordFailure = (action: string, requestId: string, detail: string) => void;

export function createToneControl(state: CommandState, apply: ApplyResult, fail: RecordFailure): ToneControl {
  let saving = $state(false);
  let error = $state('');

  async function set(tone: string | null): Promise<boolean> {
    if (saving) return false;
    saving = true;
    error = '';
    const requestId = toneRequestId(tone, state.settings.revision);
    try {
      const result = await saveTone(tone, state.settings.revision);
      return apply({
        request_id: requestId,
        kind: result.changed ? 'executed' : 'unchanged',
        action: 'SetTone',
        settings: result.settings,
        navigation: null,
        theme: null,
        changed: result.changed,
        spoken: toneSpoken(result.settings.tone ?? null, result.changed),
        detail: null,
      });
    } catch (failure) {
      const detail = failure instanceof Error ? failure.message : 'SETTING_REJECTED';
      error =
        detail === REVISION_CONFLICT ? 'Settings changed in another window. Try again.' : "Couldn't change the tone.";
      fail('SetTone', requestId, detail);
      return false;
    } finally {
      saving = false;
    }
  }

  return {
    get tone() {
      return state.settings.tone ?? null;
    },
    get saving() {
      return saving;
    },
    get error() {
      return error;
    },
    set,
  };
}
