<script lang="ts">
  // Reserved placeholder the engine substitutes for any component it could not
  // supply from the closed-world catalog. `requested` carries the original type
  // the LLM asked for, so the gap is visible rather than silently dropped.
  export let requested: string | null = null;
</script>

<div class="ogen-fallback" role="note" aria-label={`Unsupported component${requested ? `: ${requested}` : ''}`}>
  <span class="badge">unsupported</span>
  {#if requested}<code>{requested}</code>{/if}
  <slot />
</div>

<style>
  .ogen-fallback {
    border: 1px dashed #d0a0a0;
    border-radius: 8px;
    padding: 12px 14px;
    background: repeating-linear-gradient(45deg, #fbf3f3, #fbf3f3 8px, #f6e9e9 8px, #f6e9e9 16px);
    color: #7a5050;
    display: flex;
    flex-direction: column;
    gap: 8px;
    margin-bottom: 10px;
  }
  .badge {
    align-self: flex-start;
    font-size: 11px;
    text-transform: uppercase;
    letter-spacing: 1px;
    background: #d0a0a0;
    color: #fff;
    border-radius: 4px;
    padding: 2px 6px;
  }
  code { font-size: 13px; color: #5a3030; }
</style>
