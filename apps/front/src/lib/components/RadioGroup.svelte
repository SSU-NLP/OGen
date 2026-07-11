<script lang="ts">
  export let options: string[] = [];
  export let group: string = "";

  // Self-contained selection seeded from `group` (or first option); re-sync only
  // when the `group` prop itself changes, so user selections aren't clobbered.
  let selected = group || options[0] || "";
  let lastGroup = group;
  $: if (group !== lastGroup) {
    lastGroup = group;
    selected = group || options[0] || "";
  }

  // Stable name so the radios form one group even across instances.
  const name = `rg-${Math.random().toString(36).slice(2, 8)}`;
</script>

<div class="group" role="radiogroup">
  {#each options as opt}
    <label class:checked={selected === opt}>
      <input type="radio" {name} value={opt} bind:group={selected} />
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
