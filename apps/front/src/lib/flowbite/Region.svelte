<script lang="ts">
  // Layout primitive: a semantic screen region (sidebar / header / main / footer / aside).
  // With a width it is a fixed rail (sidebar); without, it flex-grows (main content).
  // gap/padding use the same spacing scale as Stack/Grid (4 -> 1rem) and are stamped
  // deterministically by the ontology's layout blueprints (never the LLM).
  export let area: 'sidebar' | 'header' | 'main' | 'footer' | 'aside' = 'main';
  export let width: string = '';
  export let gap: number = 4;
  export let padding: number = 0;
  export let style: string = '';

  $: sizing = width ? `flex:0 0 ${width};max-width:${width};` : 'flex:1 1 0;min-width:0;';
</script>

<!-- transform creates a containing block, so fixed/absolute-positioned DS components
     (e.g. flowbite Sidebar) stay INSIDE the region rail instead of escaping to the viewport. -->
<div
  class={`ogen-region ogen-region-${area}`}
  style={`${sizing}display:flex;flex-direction:column;gap:${gap * 0.25}rem;padding:${padding * 0.25}rem;transform:translate(0,0);${style}`}
>
  <slot />
</div>
