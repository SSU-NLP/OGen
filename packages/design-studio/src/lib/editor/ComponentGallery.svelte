<script lang="ts">
  import { createEventDispatcher } from 'svelte';
  import type { ComponentMetadata, ComponentRegistry, StoryMap } from '../types';
  import ComponentPreview from './ComponentPreview.svelte';

  export let registry: ComponentRegistry = {};
  export let metadata: Record<string, ComponentMetadata> = {};
  export let stories: StoryMap = {};
  export let componentNames: string[] = [];
  export let theme: 'light' | 'dark' = 'dark';
  export let selected: string | null = null;

  const dispatch = createEventDispatcher<{ select: string }>();

  let query = '';

  $: filtered = componentNames.filter((name) =>
    name.toLowerCase().includes(query.toLowerCase())
  );

  function statusOf(name: string): 'green' | 'gray' | 'red' {
    const inRegistry = componentNames.includes(name);
    if (inRegistry && metadata[name]) return 'green';
    if (inRegistry) return 'gray';
    return 'red';
  }

  // Lazy-mount: render the live preview only once a cell scrolls near the
  // viewport, so we never mount ~60 live components at once. Each cell toggles
  // its own `visible` flag and unobserves after first intersection.
  function inView(node: HTMLElement, onEnter: () => void) {
    if (typeof IntersectionObserver === 'undefined') {
      onEnter();
      return {};
    }
    const observer = new IntersectionObserver(
      (entries) => {
        for (const entry of entries) {
          if (entry.isIntersecting) {
            onEnter();
            observer.disconnect();
          }
        }
      },
      { rootMargin: '200px' }
    );
    observer.observe(node);
    return {
      destroy() {
        observer.disconnect();
      }
    };
  }

  let visible: Record<string, boolean> = {};
  function reveal(name: string) {
    if (!visible[name]) visible = { ...visible, [name]: true };
  }
</script>

<div class="gallery-root" data-theme={theme}>
  <div class="gallery-header">
    <h2>Component Gallery</h2>
    <input
      class="gallery-search"
      type="text"
      placeholder="Filter components"
      bind:value={query}
    />
    <span class="gallery-count">{filtered.length} components</span>
  </div>

  <ul class="gallery-grid">
    {#each filtered as name (name)}
      <li>
        <button
          class="cell"
          class:selected={selected === name}
          on:click={() => dispatch('select', name)}
          use:inView={() => reveal(name)}
        >
          <div class="cell-head">
            <span class="cell-dot" data-status={statusOf(name)}></span>
            <span class="cell-name">{name}</span>
            {#if metadata[name]?.category}
              <span class="cell-chip">{metadata[name].category}</span>
            {/if}
          </div>

          <div class="cell-preview">
            {#if visible[name]}
              <ComponentPreview
                componentName={name}
                component={registry[name] ?? null}
                metadata={metadata[name] ?? null}
                variants={stories[name] ?? []}
                showHeader={false}
                showControls={false}
                showProps={false}
              />
            {:else}
              <div class="cell-skeleton"></div>
            {/if}
          </div>
        </button>
      </li>
    {/each}
  </ul>
</div>

<style>
  .gallery-root {
    display: flex;
    flex-direction: column;
    height: 100%;
    overflow: hidden;
  }

  .gallery-header {
    display: flex;
    align-items: center;
    gap: 12px;
    padding: 12px 16px;
    border-bottom: 1px solid var(--ds-border-soft);
    background: var(--ds-panel-2);
  }

  .gallery-header h2 {
    margin: 0;
    font-size: 14px;
    text-transform: uppercase;
    letter-spacing: 0.06em;
    color: var(--ds-muted);
  }

  .gallery-search {
    flex: 1;
    max-width: 320px;
    font-size: 13px;
    padding: 6px 10px;
    border-radius: 8px;
    border: 1px solid var(--ds-border);
    background: var(--ds-surface-2);
    color: var(--ds-text);
  }

  .gallery-count {
    margin-left: auto;
    font-size: 12px;
    color: var(--ds-muted);
  }

  .gallery-grid {
    list-style: none;
    margin: 0;
    padding: 16px;
    display: grid;
    grid-template-columns: repeat(auto-fill, minmax(220px, 1fr));
    gap: 16px;
    overflow: auto;
    flex: 1;
  }

  .cell {
    display: flex;
    flex-direction: column;
    width: 100%;
    text-align: left;
    padding: 0;
    border-radius: 12px;
    border: 1px solid var(--ds-border);
    background: var(--ds-surface);
    color: var(--ds-text);
    overflow: hidden;
    cursor: pointer;
    transition: border-color 0.15s ease, transform 0.15s ease;
  }

  .cell:hover {
    border-color: var(--ds-accent, #7dd3fc);
    transform: translateY(-2px);
  }

  .cell.selected {
    border-color: #10a37f;
    box-shadow: 0 0 0 1px #10a37f inset;
  }

  .cell-head {
    display: flex;
    align-items: center;
    gap: 8px;
    padding: 10px 12px;
    border-bottom: 1px solid var(--ds-border-soft);
    background: var(--ds-panel-2);
  }

  .cell-dot {
    width: 8px;
    height: 8px;
    border-radius: 999px;
    flex: none;
  }
  .cell-dot[data-status='green'] {
    background: #10a37f;
  }
  .cell-dot[data-status='gray'] {
    background: #6c7086;
  }
  .cell-dot[data-status='red'] {
    background: #b91c1c;
  }

  .cell-name {
    font-size: 13px;
    font-weight: 600;
    white-space: nowrap;
    overflow: hidden;
    text-overflow: ellipsis;
  }

  .cell-chip {
    margin-left: auto;
    font-size: 10px;
    padding: 2px 8px;
    border-radius: 999px;
    border: 1px solid var(--ds-border);
    color: var(--ds-muted);
    white-space: nowrap;
  }

  .cell-preview {
    min-height: 160px;
    max-height: 220px;
    overflow: hidden;
    background: var(--ds-preview-bg, linear-gradient(180deg, #ffffff 0%, #f6f6f9 100%));
  }

  .cell-skeleton {
    width: 100%;
    height: 160px;
    background: linear-gradient(
      90deg,
      var(--ds-surface-2) 25%,
      var(--ds-surface) 50%,
      var(--ds-surface-2) 75%
    );
    background-size: 200% 100%;
    animation: shimmer 1.4s ease-in-out infinite;
  }

  @keyframes shimmer {
    0% {
      background-position: 200% 0;
    }
    100% {
      background-position: -200% 0;
    }
  }
</style>
