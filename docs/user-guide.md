# Using Sarjy

A two-minute guide to the voice app. Sarjy is a voice assistant that keeps
a memory you can see and control. You talk to it, and anything it remembers
stays listed where you can hide, restore or delete it.

## Start

1. Open the app and sign in or create an account when the page asks.
2. Click or tap the orb (or **Start call**) and allow microphone access when the
   browser asks.
3. Wait for the greeting, then talk. The orb shows what Sarjy is doing:
   listening, thinking or speaking. Captions appear under it.
4. You can interrupt by speaking over Sarjy.
5. Prefer typing? Use the message box (**Write a message…**) and **Send**.
6. After your first call's introduction, a **Get started** card suggests four things to try (the weather, a
   voice command, telling Sarjy something about you, and **Why this answer**). Each ticks itself off when you
   do it. **Later** folds it away; **Skip** hides it for good.

If the microphone is blocked, the page says so. Allow it in the browser's site
settings and retry.

On a phone the top bar shows the conversations button (☰), the name, **Memory** and **More** (⋯). More holds the
light/dark theme, **Settings**, **What you can say** and **Sign out**. Picking a chat from the list closes the list.
Opening a chat that already has messages shows them on the main screen, with a small orb above the message box; tap it
to talk. During a call the orb grows and the messages stay in view.

## Things you can say

Commands work as whole sentences, with nothing else in the same breath. Say
**help** or **what can you do** to hear the list.

| Say | What happens |
| --- | --- |
| "end the call", "hang up" | Ends the call. |
| "mute", "mute the mic" | Mutes your microphone. Click the microphone to unmute; there is no voice unmute, because a muted mic is not heard. |
| "new conversation", "start a new chat" | Starts a fresh conversation. |
| "show my conversations" | Opens your previous conversations. |
| "open the memory explorer" | Opens the memory window. |
| "speak slower", "speak faster" | Changes speed from the next reply. |
| "hide captions", "show captions" | Turns captions off or on. |
| "dark mode", "light mode", "system theme" | Switches the theme. |
| "be more critical", "be serious", "stop joking", "be yourself again" | Changes how Sarjy talks, from the next reply. Tones come from the wheel of emotions (for example joyful, curious, calm, excited, critical); Sarjy says honestly when it will not take one on ("be angry"). Also in Settings, under Tone. |
| "teach me how espresso works", "I want to learn about black holes" | Starts a lesson: Sarjy asks what you already know, then teaches one small piece at a time and checks you got it with a question. A wrong answer gets a hint rather than the answer. A card on the screen shows the topic and which step you are on (on a wide screen, beside the orb with every step and the ones done). Say "stop the lesson" or "let's stop here", or press End lesson on the card, to end it. In a later call, Sarjy may open with a quick question about something you learned; get it right and it comes back less often. The Memory popup lists what you learned under "Learned", where you can delete any of it. |
| "help", "help memory" | Lists the commands, or the memory commands. |

Plain conversation is just conversation: "goodbye" or "thanks" does not hang up.

## Memory: you decide

Sarjy can remember facts about you across conversations, such as "I like tea".
Say it naturally, for example "remember I like tea". When it saves something, a
**Remembered** note appears with **Undo**, available for a few seconds.

Each chat has a memory mode:

| Mode | Behaviour |
| --- | --- |
| Automatic | Sarjy just talks with you and saves ordinary facts right after it replies. Facts about health, money or other people wait as a **Save / Not now** card in the memory window. |
| Ask first | Sarjy proposes a fact and waits for your yes or no. |
| Off | Nothing new is saved to your memory. Sarjy still keeps facts from this chat, in this chat only, until you delete it. |
| Follow my default | The chat uses your account-wide setting. |

By voice: "turn memory off", "ask before remembering", "remember automatically",
or "go back to my default memory setting". These change **this chat** only.
Add "by default" to change your account default instead.

Open the **memory** window from the header, or say "open the memory explorer",
to see every saved fact with where it came from.

You can also hide memories by voice. Say "forget" followed by a topic. Sarjy
tells you how many memories match and asks you to confirm with a yes or no, then
stops using them. Say "undo" right afterwards to bring back the most recent
hide, or use **Restore** in the memory window. Voice never deletes a memory;
deleting is done in the memory window.

In the memory window you can:

- **Hide** a fact so Sarjy stops using it. Hiding is reversible: **Restore**
  brings it back.
- **Delete** a fact for good. Deleting is permanent and only available here.
- Change this chat's memory mode with the control at the top.

Deleting a conversation also removes any memories that belong only to that conversation.

## Other things

- **Conversations:** the left rail lists previous conversations; pick one to
  read it, or start a new one.
- **Settings and transcript:** the right drawer holds your settings and the
  full transcript of the current conversation.
- **Wordle:** a daily word puzzle opens from the left rail, or by voice during
  a call. The server keeps the answer and the score. When random rounds are
  on, asking to play once today's puzzle is done gives you a random word
  ("play another Wordle", or **New word** on a finished board); "play today's
  Wordle" always brings back the daily. Random rounds don't count toward your
  streak.

## Limits worth knowing

- Sarjy's daily speech and model budget is capped; when it runs out, the app
  says so instead of failing silently.
- A reply typically starts within a couple of seconds; an occasional slow one takes longer.
- When web search is on, Sarjy can look up news and facts it doesn't know ("who won the last
  World Cup?") and names the site it used. Results come from a search engine and can be wrong
  or out of date, and a lookup adds about a second.
- This is a development build: things may change, and the memory list is the
  source of truth for what has been saved.

For how it is built, see [docs/codebase/README.md](codebase/README.md).
