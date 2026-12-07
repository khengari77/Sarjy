<script lang="ts">
  import type { Snippet } from 'svelte';
  import DrawerCloseButton from './DrawerCloseButton.svelte';
  import Segmented from './Segmented.svelte';

  /**
   * Two panels, one concern each:
   *  - Settings: every interactive setting (voice, speed, captions).
   *  - Transcript: the full conversation, opened from the caption bubble.
   * Memory management moved to its own header-launched popup (MemoryDialog);
   * Appearance was removed because its theme control lives in the header and
   * captions moved into Settings, so the panel would have been empty. The
   * Context inspector was removed by owner decision (2026-11-15): the
   * compiled-context blocks belong to the memory store, not to a fourth tab.
   */
  export type TabId = 'controls' | 'transcript';

  interface Tab {
    id: TabId;
    label: string;
  }

  interface Props {
    /** Functional settings stay reachable in the Settings tab. */
    voicePanel?: Snippet;
    /** Full conversation transcript. */
    transcriptPanel?: Snippet;
    /** Selected tab, bindable so command navigation can choose it. */
    activeTab?: TabId;
  }

  let { voicePanel, transcriptPanel, activeTab = $bindable<TabId>('controls') }: Props = $props();

  const tabs: Tab[] = [
    { id: 'controls', label: 'Settings' },
    { id: 'transcript', label: 'Transcript' },
  ];

  const tabOptions = tabs.map((tab) => ({
    value: tab.id,
    label: tab.label,
    id: `drawer-tab-${tab.id}`,
    controls: `drawer-panel-${tab.id}`,
  }));

  function selectTab(value: string) {
    const tab = tabs.find((candidate) => candidate.id === value);
    if (tab) activeTab = tab.id;
  }
</script>

<div class="drawer">
  <div class="drawer-top">
    <DrawerCloseButton panel="right" />
    <div class="tabs">
      <Segmented
        mode="tabs"
        fill
        options={tabOptions}
        selected={activeTab}
        label="Settings and transcript panels"
        onselect={selectTab}
      />
    </div>
  </div>

  {#each tabs as tab (tab.id)}
    <!-- Every tab owns a real panel: both ids exist in the DOM so each tab's
         aria-controls resolves. Only the selected panel is shown. -->
    <div
      class="panel"
      role="tabpanel"
      id={`drawer-panel-${tab.id}`}
      aria-labelledby={`drawer-tab-${tab.id}`}
      tabindex={activeTab === tab.id ? 0 : -1}
      hidden={activeTab !== tab.id}
    >
      {#if tab.id === 'controls'}
        {#if voicePanel}
          {@render voicePanel()}
        {:else}
          <p class="placeholder">Voice controls are unavailable.</p>
        {/if}
      {:else if tab.id === 'transcript'}
        {#if transcriptPanel}
          {@render transcriptPanel()}
        {:else}
          <p class="placeholder">No messages yet.</p>
        {/if}
      {/if}
    </div>
  {/each}
</div>

<style>
  /* The aside is a scrolling flex column. An explicit min-height replaces the
     content-based minimum, so without flex-shrink: 0 the drawer and its panel
     shrink to the viewport and the settings overflow their boxes: the panel's
     focus ring then cuts across the content when scrolled, and the sticky tab
     bar scrolls away with the shrunken drawer on short screens. */
  .drawer {
    display: flex;
    flex-direction: column;
    flex-shrink: 0;
    min-height: 100%;
  }

  /* Close first in the DOM and at the inline end visually: row-reverse keeps
     the tab order and the reading order identical to the focus order. */
  .drawer-top {
    position: sticky;
    top: 0;
    z-index: 1;
    display: flex;
    flex-direction: row-reverse;
    align-items: center;
    gap: 4px;
    padding: max(6px, env(safe-area-inset-top)) 8px 6px;
    background: var(--bg-sidebar);
    border-bottom: 1px solid var(--border-subtle);
  }

  .tabs {
    display: flex;
    flex: 1;
    min-width: 0;
  }

  .panel {
    flex: 1;
    min-height: 0;
    padding: 16px;
  }

  .placeholder {
    margin: 0 0 8px;
    color: var(--text-muted);
    font-size: var(--text-sm);
    line-height: 1.5;
  }
</style>
