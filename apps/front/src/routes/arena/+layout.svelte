<script lang="ts">
  // Load Tailwind (and flowbite-svelte styling) ONLY on the /arena route, same as /render.
  import '../../app.css';
  let { children } = $props();
</script>

{@render children()}
