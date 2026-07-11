<script lang="ts">
  // Layout primitive: flex stack. The ontology's layout blueprints compose screens from
  // Stack/Grid/Region; the engine stamps these props deterministically (never the LLM).
  // Inline styles (not Tailwind classes) so dynamic values need no JIT safelist.
  export let direction: 'row' | 'column' = 'column';
  export let gap: number = 4; // spacing scale: 4 -> 1rem
  export let padding: number = 0; // same scale; container inset
  export let align: string = 'stretch';
  export let style: string = '';
</script>

<div
  class="ogen-stack"
  style={`display:flex;flex-direction:${direction};gap:${gap * 0.25}rem;padding:${padding * 0.25}rem;align-items:${align};width:100%;min-width:0;${style}`}
>
  <slot />
</div>
