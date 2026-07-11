<script lang="ts">
  import { onMount } from 'svelte';

  const BACKEND = 'http://localhost:8011';
  type Cat = { ogen: number; tie: number; baseline: number; n: number };
  type Results = { total: number; sessions: number; categories: Record<string, Cat> };
  let data = $state<Results | null>(null);

  onMount(async () => {
    try { data = await (await fetch(BACKEND + '/survey/results')).json(); }
    catch { data = { total: 0, sessions: 0, categories: {} }; }
  });

  const LABEL: Record<string, string> = { compliance: 'Compliance tasks', general: 'General UI tasks' };
  const pct = (x: number, n: number) => (n ? Math.round((x / n) * 100) : 0);
</script>

<div class="min-h-screen bg-gray-50 p-6 text-gray-900">
  <div class="mx-auto max-w-3xl">
    <h1 class="text-3xl font-bold">Constraint-Compliant UI Arena</h1>
    <p class="mt-2 text-gray-600">
      A study comparing <b>Ogen</b> (KG + symbolic binder) against a live LLM baseline at generating
      data dashboards. Ogen guarantees typed + policy-compliant bindings by construction; the
      baseline does not. Take the blind A/B study, or browse the responses.
    </p>

    <div class="mt-6 flex gap-3">
      <a class="rounded-lg bg-blue-600 px-5 py-2.5 text-sm font-medium text-white" href="/arena/survey">Take the survey →</a>
      <a class="rounded-lg border border-gray-300 bg-white px-5 py-2.5 text-sm font-medium text-gray-700" href="/arena/results">See all results →</a>
    </div>

    <!-- overall results summary -->
    <div class="mt-8">
      <h2 class="text-sm font-semibold uppercase tracking-wide text-gray-500">Overall preference so far</h2>
      {#if !data}
        <p class="mt-3 text-sm text-gray-400">loading…</p>
      {:else if !data.total}
        <p class="mt-3 text-sm text-gray-400">No responses yet — be the first.</p>
      {:else}
        <p class="mt-1 text-xs text-gray-400">{data.total} responses · {data.sessions} participants</p>
        {#each Object.entries(data.categories) as [cat, d]}
          <div class="mt-4">
            <div class="mb-1 flex justify-between text-sm"><span class="font-medium">{LABEL[cat] ?? cat}</span><span class="text-gray-400">n={d.n}</span></div>
            <div class="flex h-6 w-full overflow-hidden rounded-md text-xs font-medium text-white">
              <div class="flex items-center justify-center bg-green-600" style="width: {pct(d.ogen, d.n)}%">{pct(d.ogen, d.n) > 8 ? pct(d.ogen, d.n) + '%' : ''}</div>
              <div class="bg-gray-400" style="width: {pct(d.tie, d.n)}%"></div>
              <div class="flex items-center justify-center bg-red-500" style="width: {pct(d.baseline, d.n)}%">{pct(d.baseline, d.n) > 8 ? pct(d.baseline, d.n) + '%' : ''}</div>
            </div>
          </div>
        {/each}
        <div class="mt-3 flex gap-4 text-xs text-gray-600">
          <span><span class="mr-1 inline-block h-2 w-2 rounded-full bg-green-600"></span>Ogen</span>
          <span><span class="mr-1 inline-block h-2 w-2 rounded-full bg-gray-400"></span>Tie</span>
          <span><span class="mr-1 inline-block h-2 w-2 rounded-full bg-red-500"></span>Baseline</span>
        </div>
      {/if}
    </div>
  </div>
</div>
