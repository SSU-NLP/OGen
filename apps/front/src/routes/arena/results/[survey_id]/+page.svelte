<script lang="ts">
  import { page } from '$app/stores';
  import ArenaPanel from '$lib/components/ArenaPanel.svelte';

  const BACKEND = 'http://localhost:8011';

  // survey_id = one participant's session; ?id = one question (vote) within it.
  let surveyId = $derived($page.params.survey_id ?? '');
  let questionId = $derived($page.url.searchParams.get('id'));

  // --- session question list (no ?id) ---
  let responses = $state<any[] | null>(null);
  let sessionMissing = $state(false);
  let participant = $derived(responses?.[0]?.participant ?? null);
  // --- single question detail (?id present) ---
  let rec = $state<any>(null);
  let recMissing = $state(false);

  const fmt = (ts: number | null) => (ts ? new Date(ts * 1000).toLocaleString() : '—');
  const shortId = (sid: string) => (sid ? sid.slice(0, 8) : '');

  // Re-fetch whenever the route (session) or query (question) changes.
  $effect(() => {
    const sid = surveyId;
    const qid = questionId;
    if (qid) loadQuestion(qid);
    else loadSession(sid);
  });

  async function loadSession(sid: string) {
    responses = null; sessionMissing = false;
    try {
      const r = await fetch(`${BACKEND}/survey/session/${sid}`);
      if (!r.ok) { sessionMissing = true; return; }
      responses = (await r.json()).responses ?? [];
    } catch { sessionMissing = true; }
  }

  async function loadQuestion(qid: string) {
    rec = null; recMissing = false;
    try {
      const r = await fetch(`${BACKEND}/survey/response/${qid}`);
      if (!r.ok) { recMissing = true; return; }
      rec = await r.json();
    } catch { recMissing = true; }
  }

  // which side was Ogen / which was chosen, in the detail view
  const sideTag = (side: 'A' | 'B') => (rec ? (rec.ogen_side === side ? 'Ogen' : 'Baseline (LLM)') : '');
  const chosen = (side: 'A' | 'B') => rec && rec.vote === side;
  const voteLabel = (r: any) =>
    r.vote === 'tie' ? 'Tie' : r.vote === r.ogen_side ? 'Ogen preferred' : 'Baseline preferred';
</script>

<div class="min-h-screen bg-gray-50 p-6 text-gray-900">
  <div class="mx-auto max-w-6xl">

    {#if questionId}
      <!-- ============ single-question detail ============ -->
      <div class="flex items-baseline justify-between">
        <h1 class="text-2xl font-bold">Question detail</h1>
        <a class="text-sm text-blue-600" href={`/arena/results/${surveyId}`}>← session {shortId(surveyId)}</a>
      </div>

      {#if recMissing}
        <p class="mt-6 text-sm text-gray-400">Question not found.</p>
      {:else if !rec}
        <p class="mt-6 text-sm text-gray-400">loading…</p>
      {:else}
        <div class="mt-3 rounded-xl border border-blue-100 bg-blue-50 px-4 py-3">
          <div class="flex items-center gap-2">
            <span class="rounded bg-blue-600 px-1.5 py-0.5 text-[10px] font-semibold uppercase tracking-wide text-white">{rec.category}</span>
            <span class="text-xs font-medium uppercase tracking-wide text-blue-700">Task</span>
          </div>
          <p class="mt-1 text-sm text-gray-800">{rec.request ?? rec.trial_id}</p>
        </div>
        <div class="mt-2 flex flex-wrap items-center gap-2 text-sm text-gray-500">
          <span class="rounded-full px-2 py-0.5 text-xs font-medium {rec.vote === 'tie' ? 'bg-gray-100 text-gray-600' : (rec.vote === rec.ogen_side ? 'bg-green-100 text-green-700' : 'bg-red-100 text-red-700')}">
            {rec.vote === 'tie' ? 'Voted: Tie' : `Chose Design ${rec.vote} (${rec.vote === rec.ogen_side ? 'Ogen' : 'Baseline'})`}
          </span>
        </div>
        {#if rec.reason}
          <p class="mt-2 rounded-lg border border-gray-200 bg-white px-3 py-2 text-sm text-gray-700">“{rec.reason}”</p>
        {/if}

        <div class="mt-4 grid grid-cols-2 gap-4" style="min-height: 340px;">
          <div class="rounded-xl {chosen('A') ? 'ring-2 ring-blue-500' : ''}">
            <ArenaPanel title={`Design A — ${sideTag('A')}${chosen('A') ? '  ✓ chosen' : ''}`} spec={rec.spec_a} surveyMode={true} />
          </div>
          <div class="rounded-xl {chosen('B') ? 'ring-2 ring-blue-500' : ''}">
            <ArenaPanel title={`Design B — ${sideTag('B')}${chosen('B') ? '  ✓ chosen' : ''}`} spec={rec.spec_b} surveyMode={true} />
          </div>
        </div>
      {/if}

    {:else}
      <!-- ============ session question history ============ -->
      <div class="flex items-baseline justify-between">
        <div>
          <h1 class="text-2xl font-bold">{participant ? `Participant: ${participant}` : 'Session detail'}</h1>
          <p class="mt-1 font-mono text-xs text-gray-400">{surveyId}</p>
        </div>
        <a class="text-sm text-blue-600" href="/arena/results">← all sessions</a>
      </div>

      {#if sessionMissing}
        <p class="mt-6 text-sm text-gray-400">Session not found.</p>
      {:else if !responses}
        <p class="mt-6 text-sm text-gray-400">loading…</p>
      {:else}
        <p class="mt-1 text-sm text-gray-500">{responses.length} {responses.length === 1 ? 'answer' : 'answers'}</p>
        <div class="mt-3 divide-y divide-gray-100 overflow-hidden rounded-xl border border-gray-200 bg-white">
          {#each responses as r, i}
            <a href={`/arena/results/${surveyId}?id=${r.id}`} class="flex items-center justify-between gap-3 px-4 py-2.5 text-sm hover:bg-gray-50">
              <div class="min-w-0 flex-1">
                <div class="flex items-center gap-2">
                  <span class="shrink-0 text-xs text-gray-400">Q{i + 1}</span>
                  <span class="shrink-0 rounded bg-gray-100 px-1.5 py-0.5 text-xs text-gray-600">{r.category}</span>
                  <span class="truncate text-gray-800">{r.request ?? r.trial_id}</span>
                </div>
                {#if r.reason}<div class="mt-0.5 truncate text-xs text-gray-400">“{r.reason}”</div>{/if}
              </div>
              <div class="flex shrink-0 items-center gap-3">
                <span class="rounded-full px-2 py-0.5 text-xs font-medium {r.vote === 'tie' ? 'bg-gray-100 text-gray-600' : r.ogen_preferred ? 'bg-green-100 text-green-700' : 'bg-red-100 text-red-700'}">{voteLabel(r)}</span>
                <span class="text-xs text-gray-400">{fmt(r.ts)}</span>
              </div>
            </a>
          {/each}
          {#if !responses.length}
            <div class="px-4 py-6 text-center text-sm text-gray-400">No answers in this session.</div>
          {/if}
        </div>
      {/if}
    {/if}

  </div>
</div>
