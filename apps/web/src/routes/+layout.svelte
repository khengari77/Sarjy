<script lang="ts">
  import '../app.css';
  import type { Snippet } from 'svelte';
  import { page } from '$app/state';

  interface Props {
    children: Snippet;
    data: { protectedMode: boolean };
  }

  let { children }: Props = $props();
  // The skip link only makes sense where the studio's stage landmark exists.
  const showSkipLink = $derived(page.url.pathname === '/');
</script>

<svelte:head>
  <meta name="description" content="An English-first voice assistant with transparent context." />
</svelte:head>

{#if showSkipLink}<a class="skip-link" href="#voice-stage">Skip to voice</a>{/if}
{@render children()}
