<script lang="ts">
  export let label: string = "Date";
  export let value: string = "";
</script>

<div class="field">
  {#if label}<label>{label}</label>{/if}
  <input type="date" bind:value />
</div>

<style>
  .field {
    --accent: #2563eb;
    display: flex;
    flex-direction: column;
    gap: 6px;
  }
  label { font-size: 13px; color: #374151; font-weight: 600; }
  input {
    padding: 10px 12px;
    border: 1px solid #d1d5db;
    border-radius: 8px;
    font-size: 14px;
    color: #111827;
    transition: border-color 0.15s, box-shadow 0.15s;
  }
  input:focus-visible {
    outline: none;
    border-color: var(--accent);
    box-shadow: 0 0 0 3px rgba(37, 99, 235, 0.15);
  }
</style>
