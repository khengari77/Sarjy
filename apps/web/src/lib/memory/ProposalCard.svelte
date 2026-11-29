<script lang="ts">
  import {
    decideProposal,
    loadProposal,
    proposalCopy,
    proposalFailureText,
    proposalHeading,
    type MemoryProposal,
    type ProposalDecision,
  } from './proposal';

  interface Props {
    conversationId: string | null;
    /** Changes when a turn finalises; Ask-mode proposals are created per turn. */
    revision?: string;
    arabic?: boolean;
  }

  let { conversationId, revision = '', arabic = false }: Props = $props();

  const words = $derived(proposalCopy(arabic));

  let proposal = $state<MemoryProposal | null>(null);
  let deciding = $state<ProposalDecision | null>(null);
  let error = $state('');
  let lastKey = '';
  let loadedId: string | null | undefined = undefined;
  let generation = 0;

  $effect(() => {
    const id = conversationId;
    const key = `${id ?? ''}:${revision}`;
    if (key === lastKey) return;
    lastKey = key;
    if (id !== loadedId) {
      loadedId = id;
      proposal = null;
      error = '';
    }
    if (id) void load(id, ++generation);
  });

  async function load(id: string, run: number) {
    try {
      const loaded = await loadProposal(id);
      if (run !== generation) return;
      proposal = loaded;
      error = '';
    } catch (failure) {
      if (run === generation) error = proposalFailureText(failure, arabic);
    }
  }

  /** A silent refresh never overwrites a visible error after a confirmed decision. */
  async function refreshSilently(id: string, run: number) {
    try {
      const loaded = await loadProposal(id);
      if (run === generation) proposal = loaded;
    } catch {
      // The decision already landed; the next turn revision retries the read.
    }
  }

  async function decide(decision: ProposalDecision) {
    const current = proposal;
    if (!current || !conversationId || deciding) return;
    deciding = decision;
    error = '';
    try {
      await decideProposal(conversationId, current.confirmation_id, decision);
      proposal = null;
      void refreshSilently(conversationId, ++generation);
    } catch (failure) {
      error = proposalFailureText(failure, arabic);
    } finally {
      deciding = null;
    }
  }
</script>

<!-- Always present so an appearing proposal is announced by the live region. -->
<div class="proposal-live" aria-live="polite" aria-atomic="true" data-testid="memory-proposal-region">
  {#if proposal && conversationId}
    <section class="proposal-card" data-testid="memory-proposal" data-kind={proposal.kind}>
      <p class="proposal-heading">{proposalHeading(proposal.kind, arabic)}</p>
      <p class="proposal-text">{proposal.text}</p>
      <div class="proposal-actions">
        <button
          type="button"
          class="proposal-button proposal-save"
          data-testid="memory-proposal-save"
          disabled={deciding !== null}
          onclick={() => void decide('confirm')}
        >
          {deciding === 'confirm' ? words.saving : words.save}
        </button>
        <button
          type="button"
          class="proposal-button"
          data-testid="memory-proposal-decline"
          disabled={deciding !== null}
          onclick={() => void decide('decline')}
        >
          {deciding === 'decline' ? words.declining : words.decline}
        </button>
      </div>
      {#if error}
        <p class="proposal-error" role="status" data-testid="memory-proposal-error">{error}</p>
      {/if}
    </section>
  {/if}
</div>

<style>
  .proposal-live:empty {
    display: none;
  }

  .proposal-card {
    display: flex;
    flex-direction: column;
    gap: 8px;
    padding: 12px;
    border: 1px solid var(--border-subtle);
    border-radius: var(--radius-control);
    background: color-mix(in srgb, var(--orb-memory) 12%, transparent);
  }

  .proposal-heading {
    margin: 0;
    font-size: 12px;
    font-weight: 600;
    color: var(--text-muted);
  }

  .proposal-text {
    margin: 0;
    font-size: 14px;
    line-height: 1.5;
  }

  .proposal-actions {
    display: flex;
    flex-wrap: wrap;
    gap: 8px;
  }

  .proposal-button {
    font: inherit;
    font-size: 13px;
    min-height: var(--control-height);
    min-width: 44px;
    padding: 0 16px;
    border: 1px solid var(--border-subtle);
    border-radius: var(--radius-pill);
    background: transparent;
    color: var(--text-primary);
    cursor: pointer;
  }

  .proposal-button:hover:not(:disabled) {
    background: var(--surface-hover);
  }

  .proposal-save {
    background: var(--surface-raised);
    border-color: var(--accent-text);
    color: var(--accent-text);
  }

  .proposal-button:disabled {
    cursor: progress;
    opacity: 0.7;
  }

  .proposal-error {
    margin: 0;
    font-size: 12px;
    color: var(--text-primary);
  }
</style>
