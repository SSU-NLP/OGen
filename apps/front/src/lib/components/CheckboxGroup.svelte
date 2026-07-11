<script lang="ts">
  export let options: string[] = [];

  // Self-contained checked state, one flag per option.
  let checked: Record<string, boolean> = {};

  function toggle(opt: string) {
    checked = { ...checked, [opt]: !checked[opt] };
  }
</script>

<div class="group">
  {#each options as opt}
    <label class:checked={checked[opt]}>
      <input type="checkbox" checked={!!checked[opt]} on:change={() => toggle(opt)} />
      <span>{opt}</span>
    </label>
  {/each}
</div>

<style>
  .group {
    --accent: #2563eb;
    display: grid;
    gap: 6px;
    font-size: 14px;
    color: #374151;
  }
  label {
    display: flex;
    gap: 10px;
    align-items: center;
    padding: 8px 10px;
    border: 1px solid #e5e7eb;
    border-radius: 8px;
    cursor: pointer;
    transition: border-color 0.15s, background 0.15s;
  }
  label:hover { border-color: #cbd5e1; }
  label.checked {
    border-color: var(--accent);
    background: rgba(37, 99, 235, 0.06);
  }
  input { width: 16px; height: 16px; accent-color: var(--accent); }
</style>
