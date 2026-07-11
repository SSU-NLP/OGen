<script lang="ts">
  export let placeholder: string = "Search";
  export let value: string = "";
</script>

<div class="field">
  <input type="text" bind:value {placeholder} />
  {#if value}
    <button class="clear" on:click={() => (value = "")} aria-label="Clear">✕</button>
  {/if}
  <button class="go">Go</button>
</div>

<style>
  .field {
    --accent: #2563eb;
    display: flex;
    gap: 8px;
    align-items: center;
  }
  input {
    flex: 1;
    padding: 10px 12px;
    border: 1px solid #d1d5db;
    border-radius: 8px;
    font-size: 14px;
    transition: border-color 0.15s, box-shadow 0.15s;
  }
  input:focus-visible {
    outline: none;
    border-color: var(--accent);
    box-shadow: 0 0 0 3px rgba(37, 99, 235, 0.15);
  }
  .go {
    padding: 10px 14px;
    border-radius: 8px;
    border: none;
    background: var(--accent);
    color: #fff;
    font-weight: 500;
    cursor: pointer;
  }
  .go:hover { background: #1d4ed8; }
  .clear {
    padding: 8px 10px;
    border-radius: 8px;
    border: 1px solid #e5e7eb;
    background: #fff;
    color: #6b7280;
    cursor: pointer;
  }
</style>
