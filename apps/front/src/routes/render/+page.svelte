<script lang="ts">
  // Dev/eval-only: render an arbitrary UI spec with the real DS-A registry so the
  // eval harness can (1) check executability (renders without missing/crash) and
  // (2) screenshot the actual rendered UI for vision-judged quality.
  // Spec is passed as a base64-encoded JSON tree in the `spec` query param.
  import { page } from '$app/stores';
  import { UIRenderer } from '@ogen/svelte';
  import { designSystem, designSystemMetadata } from '$lib/ds';
  import { flowbiteDesignSystem, flowbiteDesignSystemMetadata } from '$lib/flowbite.ds';

  let spec: any = null;
  let parseError: string | null = null;

  // ?ds=flowbite selects the flowbite-real registry; default is demo-ds.
  $: useFlowbite = $page.url.searchParams.get('ds') === 'flowbite';
  $: registry = useFlowbite ? flowbiteDesignSystem : designSystem;
  $: registryMetadata = useFlowbite ? flowbiteDesignSystemMetadata : designSystemMetadata;

  function decode(raw: string): any {
    // try base64(JSON) first, then raw JSON
    try {
      const json = decodeURIComponent(escape(atob(raw)));
      return JSON.parse(json);
    } catch {
      return JSON.parse(raw);
    }
  }

  $: {
    const raw = $page.url.searchParams.get('spec');
    spec = null;
    parseError = null;
    if (raw) {
      try {
        spec = decode(raw);
      } catch (e) {
        parseError = e instanceof Error ? e.message : String(e);
      }
    }
  }
</script>

<div id="render-root" data-state={parseError ? 'parse-error' : spec ? 'rendered' : 'empty'}>
  {#if parseError}
    <div class="render-status render-parse-error">PARSE_ERROR: {parseError}</div>
  {:else if spec}
    <svelte:boundary>
      <UIRenderer node={spec} components={registry} metadata={registryMetadata} />
      {#snippet failed(error)}
        <div class="render-status render-crash">RENDER_CRASH: {error instanceof Error ? error.message : String(error)}</div>
      {/snippet}
    </svelte:boundary>
  {:else}
    <div class="render-status render-empty">NO_SPEC</div>
  {/if}
</div>

<style>
  /* Force light color-scheme so Tailwind v4's dark: media-query variants never activate
     in the render/screenshot viewport (Mac dark mode would otherwise apply dark:bg-gray-800
     to the Sidebar without generating dark:text-white, causing dark-on-dark). */
  :global(html) { color-scheme: light; }
  :global(body) { margin: 0; background: #fff; }
  #render-root { padding: 24px; min-height: 100vh; box-sizing: border-box; }
  .render-status { font-family: monospace; font-size: 13px; padding: 8px; }
  .render-crash, .render-parse-error { color: #b91c1c; }
</style>
