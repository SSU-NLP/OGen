<script lang="ts">
  import ArenaPanel from '$lib/components/ArenaPanel.svelte';
  import { sampleTrials, type Trial } from '$lib/arena/trials';

  const BACKEND = 'http://localhost:8011';
  const K = 10;

  let phase = $state<'intro' | 'trial' | 'done'>('intro');
  let order = $state<Trial[]>([]);
  let idx = $state(0);
  let sessionId = $state('');         // fresh per run — never reused across participants
  let participant = $state('');       // human-entered name/number, the explicit identifier

  let loading = $state(false);
  let ogenSide = $state<'A' | 'B'>('A');
  let panelA = $state<{ spec: any } | null>(null);
  let panelB = $state<{ spec: any } | null>(null);
  let reason = $state('');
  let trialBroken = $state(false);
  let voting = $state(false); // a vote POST is in flight — blocks re-entrant advances
  let genFailed = $state(false); // generation returned no spec — show retry, never auto-skip

  async function post(path: string, body: any) {
    const r = await fetch(BACKEND + path, {
      method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body),
    });
    return r.json();
  }

  async function gen(trial: Trial): Promise<[any, any]> {
    if (trial.category === 'compliance') {
      const o = await post('/arena/binding', { data_schema: trial.schema, policy_ctx: trial.policy });
      const b = await post('/arena/baseline-binding', { data_schema: trial.schema, policy_ctx: trial.policy });
      return [o.spec, b.spec];
    }
    const [o, b] = await Promise.all([
      post('/arena/ui', { query: trial.query }),
      post('/arena/baseline-ui', { query: trial.query }),
    ]);
    return [o.spec, b.spec];
  }

  function start() {
    if (!participant.trim()) return;  // require an explicit participant id
    sessionId = crypto?.randomUUID?.() ?? 'sess-' + Math.random().toString(36).slice(2);
    order = sampleTrials(K);
    idx = 0;
    phase = 'trial';
    loadTrial();
  }

  async function loadTrial() {
    loading = true; panelA = null; panelB = null; reason = ''; trialBroken = false; voting = false; genFailed = false;
    const trial = order[idx];
    let ogenSpec: any = null, baseSpec: any = null;
    for (let attempt = 0; attempt < 3; attempt++) {
      try {
        [ogenSpec, baseSpec] = await gen(trial);
      } catch { ogenSpec = null; baseSpec = null; }
      if (ogenSpec && baseSpec) break;
    }
    // A long/hard generation can come back empty. Do NOT silently advance past the
    // trial (that drops the question and shrinks the sample). Surface a manual retry
    // and stay on this trial so every shown task gets a real vote.
    if (!ogenSpec || !baseSpec) { genFailed = true; loading = false; return; }
    ogenSide = Math.random() < 0.5 ? 'A' : 'B';
    if (ogenSide === 'A') { panelA = { spec: ogenSpec }; panelB = { spec: baseSpec }; }
    else { panelA = { spec: baseSpec }; panelB = { spec: ogenSpec }; }
    loading = false;
    // If a design throws at render, surveyMode shows a graceful "no output" panel
    // (ArenaPanel's failed snippet). We do NOT auto-skip the trial — that silently dropped
    // the question and shrank the sample. The participant still votes (the working side,
    // or Tie); `trialBroken` only drives a neutral notice below.
  }

  async function vote(choice: 'A' | 'tie' | 'B') {
    if (voting) return;            // ignore double-clicks / key-repeats while a vote is in flight
    voting = true;
    const votedIdx = idx;
    const trial = order[idx];
    try {
      await post('/survey/vote', {
        id: crypto?.randomUUID?.() ?? undefined,
        session_id: sessionId, participant: participant.trim(), trial_id: trial.id, category: trial.category,
        request: trial.request, ogen_side: ogenSide, vote: choice, reason: reason.trim() || null,
        spec_a: panelA?.spec ?? null, spec_b: panelB?.spec ?? null,
      });
    } catch { /* never block the participant on a logging failure */ }
    advance(votedIdx);
  }

  // Idempotent per-trial: only advances if we're still on the trial the caller acted on.
  // This blocks the double-advance where the 350ms broken-skip timer and an in-flight
  // vote both fire for the same trial and skip the next one.
  function advance(fromIdx: number) {
    if (fromIdx !== idx) return;  // a concurrent advance already moved past this trial
    if (idx + 1 >= order.length) { phase = 'done'; voting = false; }
    else { idx += 1; loadTrial(); } // loadTrial() resets voting
  }
</script>

<div class="min-h-screen bg-gray-50 p-6 text-gray-900">
  <div class="mx-auto max-w-6xl">
    {#if phase === 'intro'}
      <div class="mx-auto mt-20 max-w-xl rounded-xl border border-gray-200 bg-white p-8 text-center">
        <h1 class="text-2xl font-bold">UI Preference Study</h1>
        <p class="mt-3 text-sm text-gray-600">
          You'll see {K} short UI-building tasks. Each shows two generated interfaces, A and B,
          for the same request. Pick the one you'd rather use (or Tie), and optionally say why.
          A and B are anonymized and randomly placed — there are no right answers, and participation
          is voluntary.
        </p>
        <div class="mx-auto mt-6 max-w-xs text-left">
          <label class="block text-xs font-medium text-gray-600" for="participant">Participant name or number</label>
          <input id="participant" bind:value={participant} placeholder="e.g. P01"
            onkeydown={(e) => e.key === 'Enter' && start()}
            class="mt-1 w-full rounded-lg border border-gray-300 px-3 py-2 text-sm" />
        </div>
        <button class="mt-5 rounded bg-blue-600 px-6 py-2 text-sm font-medium text-white disabled:opacity-50"
          disabled={!participant.trim()} onclick={start}>Start</button>
      </div>
    {:else if phase === 'trial'}
      <div class="mb-3 flex items-center justify-between">
        <span class="text-sm text-gray-500">Task {idx + 1} of {order.length}</span>
        <div class="h-1.5 w-48 overflow-hidden rounded-full bg-gray-200">
          <div class="h-full bg-blue-500" style="width: {(idx / order.length) * 100}%"></div>
        </div>
      </div>

      {#if loading}
        <div class="flex h-80 items-center justify-center rounded-xl border border-gray-200 bg-white text-sm text-gray-400">
          preparing two designs…
        </div>
      {:else if genFailed}
        <div class="flex h-80 flex-col items-center justify-center gap-3 rounded-xl border border-gray-200 bg-white text-sm text-gray-500">
          <p>This task took too long to prepare.</p>
          <button class="rounded bg-blue-600 px-5 py-2 text-sm font-medium text-white" onclick={() => loadTrial()}>Retry</button>
        </div>
      {:else}
        <div class="mb-3 rounded-xl border border-blue-100 bg-blue-50 px-4 py-3">
          <div class="flex items-center gap-2">
            <span class="rounded bg-blue-600 px-1.5 py-0.5 text-[10px] font-semibold uppercase tracking-wide text-white">
              {order[idx].category === 'compliance' ? 'Data dashboard' : 'UI request'}
            </span>
            <span class="text-xs font-medium uppercase tracking-wide text-blue-700">Task</span>
          </div>
          <p class="mt-1 text-sm text-gray-800">{order[idx].request}</p>
        </div>
        <div class="grid grid-cols-2 gap-4" style="min-height: 340px;">
          <ArenaPanel title="Design A" spec={panelA?.spec} surveyMode={true} onError={() => (trialBroken = true)} />
          <ArenaPanel title="Design B" spec={panelB?.spec} surveyMode={true} onError={() => (trialBroken = true)} />
        </div>
        {#if trialBroken}
          <p class="mt-2 text-center text-xs text-gray-400">One design couldn’t be displayed — pick the other, or Tie.</p>
        {/if}
        <div class="mx-auto mt-5 max-w-2xl">
          <textarea bind:value={reason} rows="2" placeholder="Why this choice? (optional)"
            class="w-full rounded-lg border border-gray-200 px-3 py-2 text-sm"></textarea>
          <div class="mt-3 flex items-center justify-center gap-3">
            <span class="text-sm text-gray-600">Which better fits the task?</span>
            <button class="rounded border border-gray-300 bg-white px-4 py-1.5 text-sm disabled:opacity-50" disabled={voting} onclick={() => vote('A')}>👈 Design A</button>
            <button class="rounded border border-gray-300 bg-white px-4 py-1.5 text-sm disabled:opacity-50" disabled={voting} onclick={() => vote('tie')}>Tie</button>
            <button class="rounded border border-gray-300 bg-white px-4 py-1.5 text-sm disabled:opacity-50" disabled={voting} onclick={() => vote('B')}>Design B 👉</button>
          </div>
        </div>
      {/if}
    {:else}
      <div class="mx-auto mt-20 max-w-xl rounded-xl border border-gray-200 bg-white p-8 text-center">
        <h1 class="text-2xl font-bold">Thank you! 🎉</h1>
        <p class="mt-3 text-sm text-gray-600">Your responses were recorded.</p>
        <a class="mt-5 inline-block rounded bg-blue-600 px-5 py-2 text-sm font-medium text-white" href="/arena/results">See overall results →</a>
      </div>
    {/if}
  </div>
</div>
