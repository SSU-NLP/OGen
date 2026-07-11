<script lang="ts">
  export let title: string = "";
  export let open: boolean = true;
</script>

{#if open}
  <div class="backdrop">
    <div class="modal" role="dialog" aria-modal="true">
      <div class="modal-head">
        {#if title}<h3>{title}</h3>{/if}
        <button class="close" on:click={() => (open = false)} aria-label="Close">✕</button>
      </div>
      <div class="content"><slot /></div>
    </div>
  </div>
{:else}
  <button class="reopen" on:click={() => (open = true)}>Show modal</button>
{/if}

<style>
  .backdrop {
    --accent: #2563eb;
    position: relative;
    padding: 24px 16px;
    background: rgba(17, 24, 39, 0.06);
    border-radius: 12px;
  }
  .modal {
    max-width: 420px;
    margin: 0 auto;
    background: #fff;
    border-radius: 14px;
    padding: 18px;
    border: 1px solid #e5e7eb;
    box-shadow: 0 20px 50px rgba(0, 0, 0, 0.18);
  }
  .modal-head {
    display: flex;
    align-items: center;
    justify-content: space-between;
    margin-bottom: 10px;
  }
  h3 { margin: 0; font-size: 16px; }
  .close {
    border: none;
    background: transparent;
    color: #9ca3af;
    font-size: 16px;
    cursor: pointer;
    padding: 4px 6px;
    border-radius: 6px;
  }
  .close:hover { color: #111827; background: #f3f4f6; }
  .reopen {
    padding: 9px 14px;
    border-radius: 8px;
    border: 1px solid #e5e7eb;
    background: #fff;
    color: #374151;
    font-weight: 500;
    cursor: pointer;
  }
  .reopen:hover { border-color: var(--accent); color: var(--accent); }
</style>
