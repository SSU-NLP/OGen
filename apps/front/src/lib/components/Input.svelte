<script lang="ts">
  export let label: string = "";
  export let type: string = "text";
  export let placeholder: string = "";
  export let id: string = "";
  export let value: string = "";
</script>

<div class="input-group">
  {#if label}
    <label for={id}>{label}</label>
  {/if}
  <input {type} {placeholder} {id} bind:value />
</div>

<style>
  .input-group {
    --accent: #2563eb;
    display: flex;
    flex-direction: column;
    gap: 6px;
  }
  label {
    font-size: 13px;
    font-weight: 600;
    color: #374151;
  }
  input {
    padding: 10px 12px;
    border: 1px solid #d1d5db;
    border-radius: 8px;
    font-size: 14px;
    transition: border-color 0.15s, box-shadow 0.15s;
  }
  input:hover { border-color: #9ca3af; }
  input:focus {
    border-color: var(--accent);
    outline: none;
    box-shadow: 0 0 0 3px rgba(37, 99, 235, 0.15);
  }
</style>
