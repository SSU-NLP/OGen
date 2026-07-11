<script lang="ts">
  // Generic screen-level container for the flowbite-real regime. Many authored organism
  // ids (LoginForm, AdminDashboard, ...) all map to this one component: distinct blueprint
  // NAMES in the registry, one shared renderer. It renders an optional title + its slotted
  // children (the engine fills the organism's hasPart skeleton with real flowbite leaves),
  // so an organism-rooted spec renders with 0 Fallback while still giving the planner a
  // composite blueprint head.
  export let label: string = "";
  export let text: string = "";
  export let style: string = "";
  // When the organism carries an authored ogen:layout, the layout owns the SCREEN TITLE (its
  // own Heading). The engine stamps hideChrome=true on that root so the section keeps its card
  // frame (centered, padded) but DROPS the title block — otherwise it renders a duplicate
  // heading above the layout's Heading.
  export let hideChrome: boolean = false;
</script>

<section class="flowbite-section w-full max-w-5xl mx-auto p-6 flex flex-col gap-4 rounded-lg border border-gray-200 bg-white shadow-sm" {style}>
  {#if !hideChrome && label}
    <h2 class="text-xl font-semibold text-gray-900">{label}</h2>
  {/if}
  {#if !hideChrome && text}
    <p class="text-sm text-gray-500">{text}</p>
  {/if}
  <div class="flex flex-col gap-3">
    <slot />
  </div>
</section>
