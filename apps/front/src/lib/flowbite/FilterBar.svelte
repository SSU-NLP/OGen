<script lang="ts">
  // Demo-only layout: a horizontal bar holding one filter control per field.
  // Registered into the Arena's augmented registry (not the generated flowbite.ds.ts).
  export let label: string = "";
</script>

<div class="flex flex-col gap-2">
  {#if label}
    <span class="text-xs font-medium uppercase tracking-wide text-gray-500">{label}</span>
  {/if}
  <div class="flex flex-wrap items-end gap-3 rounded-lg border border-gray-200 bg-gray-50 p-3">
    <slot />
  </div>
</div>
