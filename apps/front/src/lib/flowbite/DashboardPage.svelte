<script lang="ts">
  // Demo-only layout: a dashboard shell (filter bar above a data table).
  export let label: string = "";
</script>

<div class="flex w-full flex-col gap-4">
  {#if label}
    <h2 class="text-lg font-semibold text-gray-900">{label}</h2>
  {/if}
  <slot />
</div>
