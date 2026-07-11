<script lang="ts">
  import { onMount } from 'svelte';

  const BACKEND = 'http://localhost:8011';
  type Cat = { ogen: number; tie: number; baseline: number; n: number };
  type Results = { total: number; sessions: number; categories: Record<string, Cat> };
  type Session = { session_id: string; participant: string | null; n: number; ogen: number; tie: number; baseline: number; first_ts: number | null; last_ts: number | null };
  let data = $state<Results | null>(null);
  let sessions = $state<Session[]>([]);

  onMount(async () => {
    try { data = await (await fetch(BACKEND + '/survey/results')).json(); } catch { data = { total: 0, sessions: 0, categories: {} }; }
    try { sessions = (await (await fetch(BACKEND + '/survey/sessions')).json()).sessions ?? []; } catch { sessions = []; }
  });

  const LABEL: Record<string, string> = { compliance: 'Compliance tasks', general: 'General UI tasks' };
  const pct = (x: number, n: number) => (n ? Math.round((x / n) * 100) : 0);
  const fmt = (ts: number | null) => (ts ? new Date(ts * 1000).toLocaleString() : '—');
  const shortId = (sid: string) => sid.slice(0, 8);
</script>

<div class="min-h-screen bg-gray-50 p-6 text-gray-900">
  <div class="mx-auto max-w-3xl">
    <div class="flex items-baseline justify-between">
      <h1 class="text-2xl font-bold">Survey Results</h1>
      <a class="text-sm text-blue-600" href="/arena">← back</a>
    </div>

    <!-- overall -->
    {#if data}
      <p class="mt-1 text-sm text-gray-500">{data.total} responses · {data.sessions} participants</p>
      {#each Object.entries(data.categories) as [cat, d]}
        <div class="mt-5 rounded-xl border border-gray-200 bg-white p-5">
          <div class="mb-2 flex items-baseline justify-between"><h2 class="font-semibold">{LABEL[cat] ?? cat}</h2><span class="text-xs text-gray-400">n = {d.n}</span></div>
          <div class="flex h-7 w-full overflow-hidden rounded-md text-xs font-medium text-white">
            <div class="flex items-center justify-center bg-green-600" style="width: {pct(d.ogen, d.n)}%">{pct(d.ogen, d.n) > 6 ? pct(d.ogen, d.n) + '%' : ''}</div>
            <div class="bg-gray-400" style="width: {pct(d.tie, d.n)}%"></div>
            <div class="flex items-center justify-center bg-red-500" style="width: {pct(d.baseline, d.n)}%">{pct(d.baseline, d.n) > 6 ? pct(d.baseline, d.n) + '%' : ''}</div>
          </div>
          <div class="mt-2 flex gap-4 text-xs text-gray-600">
            <span><span class="mr-1 inline-block h-2 w-2 rounded-full bg-green-600"></span>Ogen ({d.ogen})</span>
            <span><span class="mr-1 inline-block h-2 w-2 rounded-full bg-gray-400"></span>Tie ({d.tie})</span>
            <span><span class="mr-1 inline-block h-2 w-2 rounded-full bg-red-500"></span>Baseline ({d.baseline})</span>
          </div>
        </div>
      {/each}
    {/if}

    <!-- per-participant session history -->
    <h2 class="mt-8 text-sm font-semibold uppercase tracking-wide text-gray-500">Participant sessions ({sessions.length})</h2>
    <div class="mt-2 max-h-[28rem] divide-y divide-gray-100 overflow-y-auto rounded-xl border border-gray-200 bg-white">
      {#each sessions as s}
        <a href={`/arena/results/${s.session_id}`} class="flex items-center justify-between gap-3 px-4 py-2.5 text-sm hover:bg-gray-50">
          <div class="min-w-0 flex-1">
            <div class="flex items-center gap-2">
              <span class="font-medium text-gray-800">{s.participant ?? 'anonymous'}</span>
              <span class="shrink-0 rounded bg-gray-100 px-1.5 py-0.5 font-mono text-[10px] text-gray-500">{shortId(s.session_id)}</span>
              <span class="text-gray-500">· {s.n} {s.n === 1 ? 'answer' : 'answers'}</span>
            </div>
            <div class="mt-0.5 text-xs text-gray-400">{fmt(s.last_ts)}</div>
          </div>
          <div class="flex shrink-0 items-center gap-2 text-xs">
            <span class="rounded-full bg-green-100 px-2 py-0.5 font-medium text-green-700">Ogen {s.ogen}</span>
            <span class="rounded-full bg-gray-100 px-2 py-0.5 font-medium text-gray-600">Tie {s.tie}</span>
            <span class="rounded-full bg-red-100 px-2 py-0.5 font-medium text-red-700">Base {s.baseline}</span>
            <span class="text-gray-300">→</span>
          </div>
        </a>
      {/each}
      {#if !sessions.length}
        <div class="px-4 py-6 text-center text-sm text-gray-400">No sessions yet.</div>
      {/if}
    </div>
  </div>
</div>
