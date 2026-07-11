<script lang="ts">
  export let label: string = "Board";
  export let style: string = "";

  type Card = { id: number; text: string; col: number };

  const columns = ["To Do", "In Progress", "Done"];
  let seq = 0;
  let cards: Card[] = [
    { id: seq++, text: "Research users", col: 0 },
    { id: seq++, text: "Draft wireframes", col: 0 },
    { id: seq++, text: "Build prototype", col: 1 },
    { id: seq++, text: "Ship v1", col: 2 }
  ];

  function move(id: number, delta: number) {
    cards = cards.map((c) =>
      c.id === id ? { ...c, col: Math.min(columns.length - 1, Math.max(0, c.col + delta)) } : c
    );
  }

  $: byColumn = columns.map((_, i) => cards.filter((c) => c.col === i));
</script>

<section class="kanban" {style}>
  <h3>{label}</h3>
  <div class="cols">
    {#each columns as col, ci}
      <div class="col">
        <div class="col-head">
          <span>{col}</span>
          <span class="badge">{byColumn[ci].length}</span>
        </div>
        <div class="col-body">
          {#each byColumn[ci] as card (card.id)}
            <div class="card">
              <span class="card-text">{card.text}</span>
              <div class="card-actions">
                <button on:click={() => move(card.id, -1)} disabled={ci === 0} aria-label="Move left">◀</button>
                <button on:click={() => move(card.id, 1)} disabled={ci === columns.length - 1} aria-label="Move right">▶</button>
              </div>
            </div>
          {/each}
        </div>
      </div>
    {/each}
  </div>
</section>

<style>
  .kanban {
    --accent: #2563eb;
    border: 1px solid #e5e7eb;
    border-radius: 14px;
    padding: 16px;
    background: #fff;
    box-shadow: 0 2px 10px rgba(0, 0, 0, 0.05);
  }
  h3 { margin: 0 0 12px; font-size: 16px; color: #111827; }
  .cols { display: grid; grid-template-columns: repeat(3, 1fr); gap: 10px; }
  .col { background: #f8f9fb; border: 1px solid #eef0f3; border-radius: 10px; padding: 8px; min-height: 120px; }
  .col-head {
    display: flex;
    align-items: center;
    justify-content: space-between;
    font-size: 12px;
    font-weight: 600;
    color: #6b7280;
    text-transform: uppercase;
    letter-spacing: 0.04em;
    padding: 2px 4px 8px;
  }
  .badge { background: #e5e7eb; color: #374151; border-radius: 999px; padding: 1px 7px; font-size: 11px; }
  .col-body { display: grid; gap: 6px; }
  .card {
    background: #fff;
    border: 1px solid #e5e7eb;
    border-radius: 8px;
    padding: 8px 10px;
    font-size: 13px;
    color: #111827;
    box-shadow: 0 1px 3px rgba(0, 0, 0, 0.04);
  }
  .card-text { display: block; margin-bottom: 6px; }
  .card-actions { display: flex; justify-content: flex-end; gap: 4px; }
  .card-actions button {
    border: 1px solid #e5e7eb;
    background: #fff;
    border-radius: 6px;
    padding: 2px 7px;
    font-size: 11px;
    color: #6b7280;
    cursor: pointer;
  }
  .card-actions button:hover:not(:disabled) { border-color: var(--accent); color: var(--accent); }
  .card-actions button:disabled { opacity: 0.35; cursor: not-allowed; }
</style>
