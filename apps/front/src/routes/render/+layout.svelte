<script lang="ts">
  // Load Tailwind (and thus flowbite-svelte styling) ONLY on the /render route.
  // SvelteKit code-splits this CSS into the route chunk, so the global preflight
  // reset never reaches the demo-ds chat (/) or design-studio (/design-studio) pages.
  import '../../app.css';

  let { children } = $props();
</script>

{@render children()}
