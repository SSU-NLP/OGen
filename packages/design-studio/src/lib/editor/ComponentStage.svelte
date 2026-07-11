<script lang="ts">
  import { createEventDispatcher } from 'svelte';
  import type { ComponentMetadata, StoryVariant } from '../types';
  import ComponentPreview from './ComponentPreview.svelte';

  export let componentName: string | null = null;
  export let component: any = null;
  export let metadata: ComponentMetadata | null = null;
  export let variants: StoryVariant[] = [];
  export let props: Record<string, unknown> | null = null;
  export let slotText: string | null = null;
  export let aliasNote: string | null = null;
  export let viewport: 'desktop' | 'tablet' | 'mobile' = 'desktop';

  const dispatch = createEventDispatcher<{ viewportchange: 'desktop' | 'tablet' | 'mobile' }>();

  type Background = 'light' | 'dark' | 'checkerboard' | 'grid';
  let background: Background = 'light';

  const BACKGROUNDS: { id: Background; label: string }[] = [
    { id: 'light', label: 'Light' },
    { id: 'dark', label: 'Dark' },
    { id: 'checkerboard', label: 'Checker' },
    { id: 'grid', label: 'Grid' }
  ];

  function frameWidth(v: 'desktop' | 'tablet' | 'mobile') {
    if (v === 'mobile') return '375px';
    if (v === 'tablet') return '768px';
    return '100%';
  }
</script>

<div class="stage-root">
  <div class="stage-toolbar">
    <div class="seg" role="group" aria-label="Background">
      {#each BACKGROUNDS as bg}
        <button
          class:active={background === bg.id}
          on:click={() => (background = bg.id)}
        >{bg.label}</button>
      {/each}
    </div>

    <div class="seg" role="group" aria-label="Viewport">
      {#each ['desktop', 'tablet', 'mobile'] as const as vp}
        <button
          class:active={viewport === vp}
          on:click={() => dispatch('viewportchange', vp)}
        >{vp[0].toUpperCase() + vp.slice(1)}</button>
      {/each}
    </div>
  </div>

  <div class="stage-canvas" data-bg={background}>
    {#if component}
      <div class="stage-frame" style:width={frameWidth(viewport)}>
        <ComponentPreview
          {componentName}
          {component}
          {metadata}
          {props}
          externalSlotText={slotText}
          {aliasNote}
          showHeader={false}
          showControls={false}
          showProps={false}
        />
      </div>
    {:else}
      <div class="stage-empty">Select a component to preview it here.</div>
    {/if}
  </div>

  {#if variants.length > 0}
    <div class="stage-variants">
      <div class="variants-title">Variants</div>
      <div class="variants-row">
        {#each variants as v (v.name)}
          <figure class="variant">
            <div class="variant-canvas" data-bg={background}>
              <ComponentPreview
                {componentName}
                {component}
                {metadata}
                props={v.props}
                externalSlotText={v.slotText ?? null}
                showHeader={false}
                showControls={false}
                showProps={false}
              />
            </div>
            <figcaption>{v.name}</figcaption>
          </figure>
        {/each}
      </div>
    </div>
  {/if}
</div>

<style>
  .stage-root {
    display: flex;
    flex-direction: column;
    height: 100%;
    overflow: auto;
  }

  .stage-toolbar {
    display: flex;
    align-items: center;
    gap: 12px;
    padding: 10px 12px;
    border-bottom: 1px solid var(--ds-border-soft);
    background: var(--ds-panel-2);
    flex: none;
  }

  .seg {
    display: inline-flex;
    border: 1px solid var(--ds-border);
    border-radius: 8px;
    overflow: hidden;
  }

  .seg button {
    background: var(--ds-surface-2);
    border: none;
    border-right: 1px solid var(--ds-border);
    color: var(--ds-muted);
    padding: 5px 10px;
    font-size: 12px;
    cursor: pointer;
  }
  .seg button:last-child {
    border-right: none;
  }
  .seg button.active {
    background: var(--ds-accent, #10a37f);
    color: #fff;
  }

  .stage-canvas {
    flex: 1;
    min-height: 280px;
    display: flex;
    align-items: flex-start;
    justify-content: center;
    padding: 24px;
    overflow: auto;
  }

  .stage-frame {
    max-width: 100%;
    border-radius: 12px;
    border: 1px solid var(--ds-border);
    overflow: hidden;
    box-shadow: 0 8px 30px rgba(0, 0, 0, 0.18);
    background: #fff;
  }

  /* Background patterns for the stage + variant canvases */
  [data-bg='light'] {
    background: #ffffff;
    --ds-preview-bg: #ffffff;
    --ds-preview-text: #111;
  }
  [data-bg='dark'] {
    background: #0f111a;
    --ds-preview-bg: #0f111a;
    --ds-preview-text: #e6e6ec;
  }
  [data-bg='checkerboard'] {
    background-color: #fff;
    background-image:
      conic-gradient(#e9e9ee 25%, transparent 0 50%, #e9e9ee 0 75%, transparent 0);
    background-size: 20px 20px;
    --ds-preview-bg: transparent;
    --ds-preview-text: #111;
  }
  [data-bg='grid'] {
    background-color: #fff;
    background-image:
      linear-gradient(to right, #ececf1 1px, transparent 1px),
      linear-gradient(to bottom, #ececf1 1px, transparent 1px);
    background-size: 20px 20px;
    --ds-preview-bg: transparent;
    --ds-preview-text: #111;
  }

  .stage-empty {
    margin: auto;
    font-size: 13px;
    color: var(--ds-muted);
  }

  .stage-variants {
    flex: none;
    padding: 12px 16px 20px;
    border-top: 1px solid var(--ds-border-soft);
  }

  .variants-title {
    font-size: 12px;
    text-transform: uppercase;
    letter-spacing: 0.06em;
    color: var(--ds-muted);
    margin-bottom: 10px;
  }

  .variants-row {
    display: flex;
    flex-wrap: wrap;
    gap: 14px;
  }

  .variant {
    margin: 0;
    width: 240px;
    border-radius: 10px;
    border: 1px solid var(--ds-border);
    overflow: hidden;
    background: var(--ds-surface);
  }

  .variant-canvas {
    min-height: 120px;
    max-height: 200px;
    overflow: hidden;
  }

  .variant figcaption {
    padding: 8px 10px;
    font-size: 12px;
    color: var(--ds-text);
    border-top: 1px solid var(--ds-border-soft);
    background: var(--ds-panel-2);
  }
</style>
