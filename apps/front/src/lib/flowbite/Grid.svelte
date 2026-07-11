<script lang="ts">
  // Layout primitive: CSS grid with a fixed column count (e.g. KPI card rows).
  export let cols: number = 3;
  export let gap: number = 4; // spacing scale: 4 -> 1rem
  export let padding: number = 0; // same scale; container inset
  export let style: string = '';
</script>

<div
  class="ogen-grid"
  style={`display:grid;grid-template-columns:repeat(${cols},minmax(0,1fr));gap:${gap * 0.25}rem;padding:${padding * 0.25}rem;width:100%;${style}`}
>
  <slot />
</div>
