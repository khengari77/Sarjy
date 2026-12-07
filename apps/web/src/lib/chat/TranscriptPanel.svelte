<script lang="ts">
  import type { Turn } from '../api';
  import type { ProvisionalTranscript } from '../voice/connection';
  import { createTurnContextReceipts } from '../context/receipt.svelte';
  import TurnContextReceipt from '../context/TurnContextReceipt.svelte';
  import { contextWords } from '../context/copy';
  import ToolTraceChip from './ToolTraceChip.svelte';

  interface Props {
    conversationId: string | null;
    turns: Turn[];
    tools: { id: string; name: string; result: unknown }[];
    provisional?: ProvisionalTranscript | null;
    /** `stage`: the phone chat screen's bubbles (StageMessages); `drawer` (default): the Transcript tab. */
    variant?: 'drawer' | 'stage';
  }

  let { conversationId, turns, tools, provisional = null, variant = 'drawer' }: Props = $props();

  const FAILED_REPLY = contextWords().failedReply;
  const receipts = createTurnContextReceipts({ conversationId: () => conversationId });

  function speaker(role: string): string {
    if (role === 'assistant') return 'Sarjy';
    return 'You';
  }

  /** A reply that failed before saying anything: one plain line instead of an empty "Failed" card. */
  function failedEmpty(turn: Turn): boolean {
    return turn.role === 'assistant' && turn.status === 'failed' && !turn.text.trim();
  }

  /** Only a turn that did not complete normally earns a status. */
  function status(turn: Turn): string | null {
    if (turn.status === 'interrupted') return 'Interrupted';
    if (turn.status === 'failed' && !failedEmpty(turn)) return 'Failed';
    return null;
  }
</script>

<section
  class="transcript"
  class:stage={variant === 'stage'}
  aria-label={variant === 'stage' ? 'Messages' : 'Conversation transcript'}
>
  {#if turns.length === 0 && !provisional}
    <p class="empty">No messages yet.</p>
  {/if}
  {#each turns as turn (turn.id)}
    {@const note = status(turn)}
    <article class="turn" class:assistant={turn.role === 'assistant'} dir="auto">
      <small>
        <span class="speaker">{speaker(turn.role)}</span>{#if note}<span class="note" data-status={turn.status}
            >{variant === 'stage' ? note : ` · ${note}`}</span
          >{/if}
      </small>
      {#if failedEmpty(turn)}
        <p class="failed" data-testid="failed-reply">{FAILED_REPLY}</p>
      {:else}
        <p>{turn.text}</p>
      {/if}
      {#if turn.role === 'assistant' && conversationId && !failedEmpty(turn)}
        <TurnContextReceipt turnId={turn.id} {receipts} />
      {/if}
    </article>
  {/each}
  {#if provisional}
    <article class="turn provisional" dir="auto" aria-label="Provisional transcript">
      <small><span class="speaker">{speaker(provisional.speaker)}</span></small>
      <p>{provisional.text}…</p>
    </article>
  {/if}
  {#if tools.length}
    <div class="traces">
      {#each tools as tool (tool.id)}
        <ToolTraceChip name={tool.name} result={tool.result} />
      {/each}
    </div>
  {/if}
</section>

<style>
  .transcript {
    display: flex;
    flex-direction: column;
    gap: 10px;
  }

  /* Turns are surfaces, not outlines: yours on the hover surface, Sarjy's on the elevated one. */
  .turn {
    text-align: start;
    background: var(--surface-hover);
    border: 1px solid transparent;
    border-radius: var(--radius-panel);
    padding: 10px 14px;
  }

  .turn.assistant {
    background: var(--surface-elevated);
  }

  .turn small {
    color: var(--text-muted);
    font-size: var(--text-xs);
    font-weight: 600;
    letter-spacing: 0.04em;
  }

  .turn .note {
    font-weight: 400;
    opacity: 0.8;
  }

  .turn p.failed {
    color: var(--text-muted);
    font-style: italic;
  }

  .turn.provisional {
    border: 1px dashed var(--border-subtle);
    opacity: 0.75;
    font-style: italic;
  }

  .turn p {
    margin: 4px 0 0;
    white-space: pre-wrap;
    overflow-wrap: anywhere;
    font-size: var(--text-md);
    line-height: 1.45;
  }

  /* Chat bubbles on the phone stage: yours on the inline end, Sarjy's on the start. */
  .transcript.stage {
    gap: 8px;
  }

  .transcript.stage .turn {
    max-width: 85%;
    align-self: flex-end;
    padding: 8px 12px;
    border-radius: var(--radius-panel) var(--radius-panel) 6px var(--radius-panel);
  }

  .transcript.stage .turn.assistant {
    align-self: flex-start;
    border-radius: var(--radius-panel) var(--radius-panel) var(--radius-panel) 6px;
  }

  /* The side shows who spoke; the name stays for screen readers, and a status note stays visible. */
  .transcript.stage .speaker {
    position: absolute;
    width: 1px;
    height: 1px;
    overflow: hidden;
    clip-path: inset(50%);
    white-space: nowrap;
  }

  .transcript.stage .turn p {
    margin: 0;
    font-size: var(--text-md);
  }

  .traces {
    display: flex;
    flex-wrap: wrap;
    gap: 8px;
  }

  .empty {
    margin: 0;
    color: var(--text-muted);
    font-size: var(--text-md);
  }
</style>
