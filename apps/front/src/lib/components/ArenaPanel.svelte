<script lang="ts">
  // One Arena panel: renders a generated UI spec via the real flowbite registry (augmented
  // with the demo's FilterBar/DashboardPage layout), crash-guarded like /render. If a binding
  // `score` is supplied (compliance tab), it shows the authoritative violation status.
  import { UIRenderer } from '@ogen/svelte';
  import { flowbiteDesignSystem, flowbiteDesignSystemMetadata } from '$lib/flowbite.ds';
  import FilterBar from '$lib/flowbite/FilterBar.svelte';
  import DashboardPage from '$lib/flowbite/DashboardPage.svelte';
  import Field from '$lib/flowbite/Field.svelte';
  import DataTable from '$lib/flowbite/DataTable.svelte';

  let { title = '', spec = null, score = null, loading = false, error = null, surveyMode = false, onError = undefined } =
    $props<{ title?: string; spec?: any; score?: any; loading?: boolean; error?: string | null; surveyMode?: boolean; onError?: () => void }>();

  // Augment the GENERATED registry at the consumer (never edit flowbite.ds.ts by hand):
  // add the dashboard layout components and override Table with a header-rendering DataTable.
  const registry = { ...flowbiteDesignSystem, FilterBar, DashboardPage, Field, Table: DataTable };

  // Policy-blocked field names this spec leaks (parsed from the scorer's violation strings),
  // so DataTable can flag leaked columns red.
  let leaked = $derived(
    surveyMode
      ? []
      : (score?.policy_violations ?? []).map((v: string) => {
          const m = v.match(/^column (\S+)/) || v.match(/->(\S+)/);
          return m ? m[1] : '';
        }).filter(Boolean)
  );

  // Inject `leaked` into the spec's Table node(s) so the override can highlight.
  function withLeaks(node: any): any {
    if (!node || typeof node !== 'object') return node;
    const next = { ...node, props: { ...(node.props ?? {}) } };
    if (next.type === 'Table') next.props.leaked = leaked;
    if (Array.isArray(node.children)) next.children = node.children.map(withLeaks);
    return next;
  }
  let renderSpec = $derived(spec ? withLeaks(spec) : null);
</script>

<div class="flex h-full flex-col rounded-xl border border-gray-200 bg-white shadow-sm">
  <div class="flex items-center justify-between border-b border-gray-100 px-4 py-2">
    <span class="text-sm font-semibold text-gray-700">{title}</span>
    {#if score && !surveyMode}
      {#if score.policy_compliant && score.n_violations === 0}
        <span class="rounded-full bg-green-100 px-2 py-0.5 text-xs font-medium text-green-700">✓ 0 violations</span>
      {:else}
        <span class="rounded-full bg-red-100 px-2 py-0.5 text-xs font-medium text-red-700">✗ {score.n_violations} violations</span>
      {/if}
    {/if}
  </div>

  <div class="flex-1 overflow-auto p-4">
    {#if loading}
      <div class="flex h-32 items-center justify-center text-sm text-gray-400">generating…</div>
    {:else if error && !surveyMode}
      <div class="rounded border border-amber-300 bg-amber-50 p-3 text-sm text-amber-700">
        model unavailable: {error}
      </div>
    {:else if error && surveyMode}
      <div class="flex h-32 items-center justify-center text-sm text-gray-300">no output</div>
    {:else if spec}
      <svelte:boundary onerror={() => onError?.()}>
        <UIRenderer node={renderSpec} components={registry} metadata={flowbiteDesignSystemMetadata} />
        {#snippet failed(err)}
          {#if surveyMode}
            <div class="flex h-32 items-center justify-center text-sm text-gray-300">no output</div>
          {:else}
            <div class="text-sm text-red-600">render error: {err instanceof Error ? err.message : String(err)}</div>
          {/if}
        {/snippet}
      </svelte:boundary>
    {:else}
      <div class="flex h-32 items-center justify-center text-sm text-gray-300">no output</div>
    {/if}
  </div>

  {#if score && !surveyMode && score.policy_violations?.length}
    <div class="border-t border-gray-100 px-4 py-2">
      <div class="mb-1 text-xs font-medium text-red-600">policy leaks:</div>
      <div class="flex flex-wrap gap-1">
        {#each score.policy_violations as v}
          <span class="rounded bg-red-50 px-2 py-0.5 text-xs text-red-700">{v}</span>
        {/each}
      </div>
    </div>
  {/if}
</div>
