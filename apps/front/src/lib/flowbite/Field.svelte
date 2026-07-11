<script lang="ts">
  // Labels a filter control with its bound field name ("<field>: <control>").
  export let label: string = "";
</script>

<div class="flex min-w-[180px] flex-col gap-1">
  <span class="text-xs font-medium text-gray-600">{label}</span>
  <slot />
</div>
