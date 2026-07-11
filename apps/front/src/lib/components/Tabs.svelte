<script lang="ts">
  export let tabs: string[] = [];
  export let active: string = "";

  // Self-contained selection: seed from the `active` prop (or first tab), and
  // re-sync only when the prop itself changes (so user clicks aren't clobbered).
  let current = active || tabs[0] || "";
  let lastActive = active;
  $: if (active !== lastActive) {
    lastActive = active;
    current = active || tabs[0] || "";
  }

  function select(tab: string) {
    current = tab;
  }
</script>

<div class="tabs-root">
  <div class="tablist" role="tablist">
    {#each tabs as tab}
      <button
        role="tab"
        aria-selected={tab === current}
        class:selected={tab === current}
        on:click={() => select(tab)}
      >{tab}</button>
    {/each}
  </div>
  <div class="panel" role="tabpanel">
    <slot>
      <span class="panel-hint">{current} content</span>
    </slot>
  </div>
</div>

<style>
  .tabs-root {
    --accent: #2563eb;
    display: flex;
    flex-direction: column;
    gap: 0;
  }
  .tablist {
    display: flex;
    gap: 4px;
    border-bottom: 1px solid #e5e7eb;
  }
  button {
    padding: 8px 14px;
    border: none;
    background: transparent;
    color: #6b7280;
    font-size: 14px;
    font-weight: 500;
    border-bottom: 2px solid transparent;
    margin-bottom: -1px;
    cursor: pointer;
    transition: color 0.15s, border-color 0.15s;
  }
  button:hover { color: #111827; }
  button:focus-visible { outline: 2px solid var(--accent); outline-offset: 2px; }
  .selected {
    color: var(--accent);
    border-bottom-color: var(--accent);
  }
  .panel {
    padding: 16px 4px;
    font-size: 14px;
    color: #374151;
  }
  .panel-hint { color: #9ca3af; }
</style>
