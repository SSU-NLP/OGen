<script lang="ts">
  export let page: number = 1;
  export let total: number = 10;

  // Re-sync only when the `page` prop itself changes, so Prev/Next aren't clobbered.
  let current = page;
  let lastPage = page;
  $: if (page !== lastPage) {
    lastPage = page;
    current = page;
  }

  function go(delta: number) {
    current = Math.min(total, Math.max(1, current + delta));
  }
</script>

<div class="pagination">
  <button on:click={() => go(-1)} disabled={current === 1} aria-label="Previous page">‹ Prev</button>
  <span class="indicator">{current} <span class="of">/ {total}</span></span>
  <button on:click={() => go(1)} disabled={current === total} aria-label="Next page">Next ›</button>
</div>

<style>
  .pagination {
    --accent: #2563eb;
    display: inline-flex;
    align-items: center;
    gap: 6px;
  }
  button {
    padding: 7px 12px;
    border-radius: 8px;
    border: 1px solid #e5e7eb;
    background: #fff;
    color: #374151;
    font-size: 13px;
    font-weight: 500;
    cursor: pointer;
    transition: background 0.15s, border-color 0.15s;
  }
  button:hover:not(:disabled) { border-color: var(--accent); color: var(--accent); }
  button:disabled { opacity: 0.45; cursor: not-allowed; }
  button:focus-visible { outline: 2px solid var(--accent); outline-offset: 2px; }
  .indicator { font-size: 13px; color: #111827; font-variant-numeric: tabular-nums; padding: 0 6px; }
  .of { color: #9ca3af; }
</style>
