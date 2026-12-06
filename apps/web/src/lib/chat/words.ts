import { friendlyVoiceError } from '../audio/livekitAdapter';

export type Words = {
  new: string;
  title: string;
  welcomeBack: string;
  intro: string;
  /** The same line for touch screens ("Tap"). */
  introTouch: string;
  /** Adaptive greeting: the clip ended and Sarjy is still connecting. */
  almostReady: string;
  /** Adaptive greeting: still connecting well after the clip ended. */
  slowConnect: string;
  conversationTitle: string;
  connected: string;
  greeting: string;
  reconnecting: string;
  offline: string;
  audioBlocked: string;
  cancelConnecting: string;
  placeholder: string;
  send: string;
  call: string;
  end: string;
  endShort: string;
  mute: string;
  unmute: string;
  interrupt: string;
  retryCleanup: string;
  talk: string;
  micOn: string;
  micOff: string;
  memoryMode: string;
  memoryModeOff: string;
  memoryModeAsk: string;
  memoryModeAuto: string;
  memoryModeNote: string;
  undo: string;
  dismiss: string;
  delete: string;
  deleteAction: string;
  deleteConfirm: string;
  deleteWarning: string;
  deleteActive: string;
  deleteFailed: string;
  cancel: string;
  deleting: string;
  rename: string;
  renameLabel: string;
  renameSave: string;
  renameSaving: string;
  renameFailed: string;
  listError: string;
  listRetrying: string;
};

type BaseWords = Omit<Words, 'audioBlocked'>;

const EN: BaseWords = {
  new: 'New conversation',
  title: 'Meet Sarjy',
  welcomeBack: 'Welcome back',
  intro: 'Click the orb to start talking.',
  introTouch: 'Tap the orb to start talking.',
  almostReady: 'Almost ready…',
  slowConnect: 'Slow connection, still connecting…',
  conversationTitle: 'Your conversation',
  connected: 'Connected',
  greeting: 'Playing the greeting.',
  reconnecting: 'Reconnecting…',
  offline: 'Offline',
  cancelConnecting: 'Cancel connecting',
  placeholder: 'Write a message…',
  send: 'Send',
  call: 'Start call',
  end: 'End call',
  endShort: 'End',
  mute: 'Mute',
  unmute: 'Unmute microphone',
  interrupt: 'Interrupt',
  retryCleanup: 'Retry ending previous call',
  talk: 'Talk to Sarjy',
  micOn: 'Microphone on',
  micOff: 'Microphone muted',
  memoryMode: 'Memory',
  memoryModeOff: 'Off',
  memoryModeAsk: 'Ask first',
  memoryModeAuto: 'Automatic',
  memoryModeNote:
    'Controls whether new facts are saved to your memory from all chats. Each chat can follow this default or set ' +
    'its own mode. Off still keeps facts from a chat in that chat until you delete it.',
  undo: 'Undo',
  dismiss: 'Dismiss',
  delete: 'Delete',
  deleteAction: 'Delete this chat',
  deleteConfirm: 'Delete this chat?',
  deleteWarning: 'It and its temporary memories are erased permanently. Permanent memories are kept.',
  deleteActive: 'End the call before deleting this chat',
  deleteFailed: 'Could not delete this chat. Try again.',
  cancel: 'Cancel',
  deleting: 'Deleting…',
  rename: 'Rename',
  renameLabel: 'Chat name',
  renameSave: 'Save',
  renameSaving: 'Saving…',
  renameFailed: 'Could not rename this chat. Try again.',
  listError: 'Could not load conversations.',
  listRetrying: 'Having trouble loading conversations. Retrying...',
};

export function wordsFor(): Words {
  return {
    ...EN,
    audioBlocked: friendlyVoiceError('AUDIO_PLAYBACK_BLOCKED'),
  };
}
