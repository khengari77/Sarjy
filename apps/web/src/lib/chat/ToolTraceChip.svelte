<script lang="ts">
  interface Props {
    name: string;
    result?: unknown;
  }

  let { name, result }: Props = $props();

  const FRIENDLY: Record<string, string> = {
    get_weather: 'Checked weather',
    weather: 'Checked weather',
    search_memory: 'Searched memory',
    propose_context_exclusion: 'Prepared a context change',
  };

  function location(value: unknown): string | null {
    if (!value || typeof value !== 'object') return null;
    const record = value as Record<string, unknown>;
    const city = record.city ?? record.location ?? record.name;
    return typeof city === 'string' && city.trim() ? city.trim().slice(0, 60) : null;
  }

  const city = $derived(location(result));
  const base = $derived(Object.hasOwn(FRIENDLY, name) ? FRIENDLY[name] : `Used ${name}`);
  const label = $derived(city ? `${base} · ${city}` : base);
</script>

<span class="chip">{label}</span>

<style>
  /* Audit detail, not conversation: quiet italic text in the full transcript
     drawer only. Never a pill under the live answer. */
  .chip {
    display: inline;
    color: var(--text-muted);
    font-size: var(--text-xs);
    font-style: italic;
    white-space: nowrap;
  }
</style>
