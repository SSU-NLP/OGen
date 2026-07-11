<script lang="ts">
  export let label: string = "";
  export let options: string[] = [];
  export let value: string = "";

  $: if (!value && options.length) value = options[0];
</script>

<div class="field">
  {#if label}<label>{label}</label>{/if}
  <select bind:value>
    {#each options as opt}
      <option value={opt}>{opt}</option>
    {/each}
  </select>
</div>

<style>
  .field {
    --accent: #2563eb;
    display: flex;
    flex-direction: column;
    gap: 6px;
  }
  label { font-size: 13px; color: #374151; font-weight: 600; }
  select {
    padding: 10px 12px;
    border: 1px solid #d1d5db;
    border-radius: 8px;
    font-size: 14px;
    background: #fff;
    color: #111827;
    cursor: pointer;
    transition: border-color 0.15s, box-shadow 0.15s;
  }
  select:hover { border-color: #9ca3af; }
  select:focus-visible {
    outline: none;
    border-color: var(--accent);
    box-shadow: 0 0 0 3px rgba(37, 99, 235, 0.15);
  }
</style>
