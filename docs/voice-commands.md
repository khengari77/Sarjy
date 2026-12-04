# Voice call controls

These exact phrases are whole-utterance commands. Case, trailing punctuation and
polite wrappers such as "please" or "can you" are ignored; a longer sentence that
mentions one of them is ordinary conversation. They are outside the Jev
classifier and never change a setting.

| Command | Accepted phrases | Spoken reply | Effect |
| --- | --- | --- | --- |
| End the call | "end the call", "end call", "end this call", "hang up", "stop the call" | "Ending the call." | Ends the live call after the reply finishes speaking (6 s cap). |
| Mute the microphone | "mute", "mute the mic", "mute the microphone", "mute my mic", "mute my microphone", "mute myself", "mute me", "turn off the mic", "turn off the microphone", "turn the mic off", "turn the microphone off" | "Muted. Tap the microphone to unmute." | Mutes a live, unmuted microphone once and never toggles it back on. If it is already muted the client leaves it muted and shows the same fixed sentence the worker spoke; the state-dependent "already muted" line is not spoken. |
| New conversation | "new conversation", "new chat", "start a new conversation", "start a new chat", "open a new conversation", "open a new chat", "start a fresh conversation", "start a fresh chat" | "Starting a new conversation." | Ends a live call after the reply, creates and selects an empty chat, and reconnects with the microphone if a call was live. |
| Rename this chat (#42) | "rename this chat to X", "call this chat X", "let's call this chat X", "change the chat's name to X", "name this conversation X" | "Done. This chat is now called X." ("This chat is already called X." when unchanged; "rename this chat" alone gets "What should I call it? Say \"rename this chat to\" and then the name.") | Renames the chat being talked in; the history list shows the new name. Typed or spoken. The phrase must name the chat, so "let's call it a day" is conversation. The sidebar menu's Rename does the same. |
| Help | "help", "what can I say", "what can you do", "list commands", "voice commands" | "You can say: end the call, mute, start a new conversation, change the theme, speed, or captions, show my conversations, rename this chat, or open the memory explorer. Say help memory for memory commands." | Changes nothing. The same text is spoken and shown in the command notice. |
| Tone (persona on) | Exact: "be more <tone>", "be a bit <tone>", "be <tone> with me", "sound <tone>", "try to be <tone>", "<tone> mode", "switch to <tone> mode", "stop joking", "be yourself again", "back to normal". Any other wording goes to Jev ("could you cheer up a bit?", "can you be gentler with me?") | "Okay, <tone> from my next reply." / "I'm already <tone>." / "Back to my usual self from my next reply." A refused word: "I can't do <word>, but I can be peaceful, joyful, interested or serious." (from Jev: "I can't take on that tone, but …") | Sets `user_settings.tone` (`SetTone`). Tones are the kept second ring of the wheel of emotions plus `serious`, and a few clear aliases ("calm", "curious", "happy"). The exact rows are generated from the wheel's words, not a pattern. Outer-ring words and prefaces such as "be honest with me" or "be open with me", the user's own feelings ("I'm so excited") and questions ("are you serious?") stay ordinary conversation. With `PERSONA_ENABLED=false` these phrases stay ordinary conversation. |
| Stop a lesson (lessons on, only during one) | Exact: "stop the lesson", "end the lesson", "pause the lesson", "let's stop here", "that's enough for now", "enough for today", "lesson over". Any other wording goes to Jev ("can we leave it there?", "I'm done for today") | "Okay, we'll stop the lesson here. Nice work." | Ends the chat's active lesson (`EndLesson`); the next reply is ordinary conversation. "stop", "stop talking" and "stop, that's wrong" are not lesson commands. With `LESSONS_ENABLED=false`, or with no lesson running, these phrases stay ordinary conversation. |
| Memory help | "help memory", "memory commands" | "You can say: turn memory off, ask before remembering, remember automatically, go back to your default memory setting, forget a topic, or restore memories. Memory mode changes apply to this chat unless you say by default." | Changes nothing. The same text is spoken and shown in the command notice. |

The help replies name only commands that exist. Besides the call controls
above, the general reply refers to these whole-utterance commands:

- Theme: "dark mode", "light mode", "system theme" and the "switch to …" forms.
- Speed: "speak slower", "speak faster", "set speed to 1.2".
- Captions: "show captions", "hide captions", "turn captions off".
- History and memory: "show my previous conversations", "open the memory explorer".
- Memory modes: "turn memory off", "ask before remembering", "remember
  automatically", "go back to my default memory setting" (add "by default" for
  the account instead of this chat).
- Memory content: "forget <topic>", "restore memories", "undo".

There is deliberately no voice "unmute" command: a muted microphone is not
published, so the agent cannot hear it. "Goodbye", "bye", "thanks", "end", "stop",
"end the conversation" and "start over" are not call-control commands; "start
over" belongs to Wordle.
