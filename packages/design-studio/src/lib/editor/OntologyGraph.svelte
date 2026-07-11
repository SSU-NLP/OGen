<script lang="ts">
  import { createEventDispatcher, onMount, onDestroy } from 'svelte';
  import type cytoscape from 'cytoscape';
  import type { ComponentMetadata } from '../types';

export let metadata: Record<string, ComponentMetadata> = {};
export let registryKeys: string[] = [];
export let theme: 'light' | 'dark' = 'dark';
export let selected: string | null = null;

  const dispatch = createEventDispatcher<{ select: string }>();

  let containerEl: HTMLDivElement | null = null;
  let cy: cytoscape.Core | null = null;
  let lastGraphSignature: string = '';

  // Handle to the live physics simulation so we can stop/restart it.
  let physicsLayout: cytoscape.Layouts | null = null;
  let physicsOn = true;
  let didInitialFit = false;
  let showPhysicsPanel = false;

  // Tunable physics knobs (cytoscape-d3-force). Each maps to an independent
  // d3-force force, so the graph re-settles live as you drag the sliders:
  //  - linkDistance   : ideal edge length (low = tight/cohesive, high = spread)
  //  - repulsion      : many-body charge magnitude (higher = nodes push apart)
  //  - collideRadius  : hard minimum spacing (overlap avoidance)
  let linkDistance = 120;
  let repulsion = 350;
  let collideRadius = 28;

  // Membership view: optionally draw classification edges so isolated leaves attach
  // to a parent. 'level' = Atomic-Design category (Atom/Molecule/Organism) hubs;
  // 'group' = semantic group hubs (metadata.group, e.g. flowbite folder taxonomy).
  // Classification only — distinct styling so it never reads as assembly (hasPart).
  type MembershipMode = 'none' | 'level' | 'group';
  let membershipMode: MembershipMode = 'none';
  const HUB_PREFIX = '__hub__';

  // Continuous force-directed physics. `infinite: true` keeps the simulation
  // alive (it cools to rest, then reheats when you drag a node or change a
  // knob); `fixedAfterDragging: false` lets a released node rejoin the forces,
  // so dragging one node tugs its neighbours.
  function forceOptions(): cytoscape.LayoutOptions {
    return {
      name: 'd3-force',
      animate: true,
      infinite: true,
      fixedAfterDragging: false,
      fit: false,
      padding: 30,
      // d3-force's link force defaults to resolving edge endpoints by numeric
      // node index; our edges reference string ids, so key nodes by their id
      // (otherwise forceLink throws "node not found").
      linkId: (n: { id: string }) => n.id,
      linkDistance,
      manyBodyStrength: -repulsion,
      collideRadius
    } as unknown as cytoscape.LayoutOptions;
  }

  function startPhysics() {
    if (!cy) return;
    physicsLayout?.stop();
    physicsLayout = cy.layout(forceOptions());
    physicsLayout.run();
    physicsOn = true;
  }

  function stopPhysics() {
    physicsLayout?.stop();
    physicsOn = false;
  }

  function togglePhysics() {
    if (physicsOn) stopPhysics();
    else startPhysics();
  }

  // Re-apply knobs to the running simulation, debounced so dragging a slider
  // doesn't thrash. No-op while physics is paused.
  let knobTimer: ReturnType<typeof setTimeout> | null = null;
  function onKnobChange() {
    if (!physicsOn) return;
    if (knobTimer) clearTimeout(knobTimer);
    knobTimer = setTimeout(() => startPhysics(), 120);
  }

  function computeGraphSignature(meta: Record<string, ComponentMetadata>): string {
    const registry = [...registryKeys].sort();
    const keys = Object.keys(meta).sort();
    const rel = keys.map((k) => {
      const m = meta[k];
      return [
        k,
        m?.label ?? '',
        [...(m?.hasPart ?? [])].sort(),
        [...(m?.requires ?? [])].sort(),
        [...(m?.recommends ?? [])].sort(),
        [...(m?.conflictsWith ?? [])].sort(),
        [...(m?.dependsOn ?? [])].sort()
      ];
    });
    return JSON.stringify({ registry, rel, membershipMode });
  }

  function buildElements(meta: Record<string, ComponentMetadata>) {
    const elements: cytoscape.ElementDefinition[] = [];

    const registryIdSet = new Set<string>(registryKeys);
    const nodeIds = new Set<string>([...Object.keys(meta), ...registryKeys]);

    // Also include missing targets referenced by relations so edges remain visible
    const missingTargets = new Set<string>();

    for (const [name, m] of Object.entries(meta)) {
      // Collect missing targets
      for (const relList of [m.hasPart, m.requires, m.recommends, m.conflictsWith, m.dependsOn]) {
        for (const t of relList ?? []) {
          if (t && !nodeIds.has(t)) missingTargets.add(t);
        }
      }
    }

    for (const t of missingTargets) {
      nodeIds.add(t);
    }

    // Degree = number of relation edges touching a node (in + out), used to
    // size nodes so more-connected components read as bigger/heavier.
    const degree = new Map<string, number>();
    const bump = (id: string) => degree.set(id, (degree.get(id) ?? 0) + 1);
    for (const [name, m] of Object.entries(meta)) {
      for (const relList of [m.hasPart, m.requires, m.recommends, m.conflictsWith, m.dependsOn]) {
        for (const t of relList ?? []) {
          if (!t || !nodeIds.has(t)) continue;
          bump(name);
          bump(t);
        }
      }
    }

    // Nodes: union(registryKeys, metadata keys, missing targets)
    for (const id of nodeIds) {
      const hasMeta = Object.prototype.hasOwnProperty.call(meta, id);
      const isInRegistry = registryIdSet.has(id);
      const status = hasMeta && isInRegistry ? 'green' : isInRegistry ? 'gray' : 'red';
      const label = hasMeta ? (meta[id]?.label ?? id) : id;

      elements.push({
        data: {
          id,
          label,
          status,
          degree: degree.get(id) ?? 0
        }
      });
    }

    const addEdges = (from: string, rel: string, targets?: string[]) => {
      if (!targets) return;
      for (const t of targets) {
        if (!t) continue;

        // This view is "component graph only". Skip edges to nodes
        // that are not present in the component metadata set.
        if (!nodeIds.has(t)) {
          continue;
        }
        const edgeId = `${from}__${rel}__${t}`;
        elements.push({ data: { id: edgeId, source: from, target: t, rel } });
      }
    };

    for (const [name, m] of Object.entries(meta)) {
      addEdges(name, 'hasPart', m.hasPart);
      addEdges(name, 'requires', m.requires);
      addEdges(name, 'recommends', m.recommends);
      addEdges(name, 'conflictsWith', m.conflictsWith);
      addEdges(name, 'dependsOn', m.dependsOn);
    }

    // Membership (classification) layer: hub node per category/group + dashed edges.
    if (membershipMode !== 'none') {
      const hubMembers = new Map<string, number>();
      for (const [name, m] of Object.entries(meta)) {
        const key =
          membershipMode === 'level'
            ? (m.category as string | undefined)
            : ((m as { group?: string }).group ?? undefined);
        if (!key) continue;
        const hubId = `${HUB_PREFIX}:${membershipMode}:${key}`;
        hubMembers.set(hubId, (hubMembers.get(hubId) ?? 0) + 1);
        elements.push({
          data: { id: `${name}__in__${hubId}`, source: name, target: hubId, rel: 'in' }
        });
      }
      for (const [hubId, count] of hubMembers) {
        elements.push({
          data: {
            id: hubId,
            label: `${hubId.split(':').pop()} (${count})`,
            status: 'hub',
            degree: count
          }
        });
      }
    }

    return elements;
  }

  function applySelection(id: string | null) {
    if (!cy) return;
    cy.nodes().removeClass('selected');
    if (id && cy.getElementById(id).length) {
      cy.getElementById(id).addClass('selected');
    }
  }

  function applyHoverFocus(id: string | null) {
    if (!cy) return;
    cy.elements().removeClass('faded').removeClass('highlight');
    if (!id || !cy.getElementById(id).length) return;
    cy.elements().addClass('faded');
    const focus = cy.getElementById(id).closedNeighborhood();
    focus.removeClass('faded').addClass('highlight');
  }

  function applyThemeStyles(): void {
    if (!cy) return;
    const nodeText = theme === 'dark' ? '#cdd6f4' : '#111827';
    const edgeText = theme === 'dark' ? '#a6adc8' : '#374151';
    const edgeLine = theme === 'dark' ? '#6c7086' : '#9ca3af';

    cy.style()
      .selector('node')
      .style('color', nodeText)
      .style('text-outline-color', theme === 'dark' ? '#0f111a' : '#ffffff')
      .update();
    cy.style()
      .selector('edge')
      .style('line-color', edgeLine)
      .style('target-arrow-color', edgeLine)
      .style('color', edgeText)
      .update();
  }

  onMount(async () => {
    if (!containerEl) return;
    // Lazy import to avoid SSR/runtime issues
    const cytoscapeModule = await import('cytoscape');
    const cytoscapeImpl = cytoscapeModule.default;

    // Register the continuous-physics (d3-force) layout extension. Lazy-imported
    // here (client-only) so it never runs during SSR, and guarded so repeated
    // mounts / Vite HMR don't throw "extension already registered".
    // @ts-expect-error - cytoscape-d3-force ships no type declarations
    const d3Force = (await import('cytoscape-d3-force')).default;
    if (!(cytoscapeImpl as unknown as { __d3ForceRegistered?: boolean }).__d3ForceRegistered) {
      cytoscapeImpl.use(d3Force);
      (cytoscapeImpl as unknown as { __d3ForceRegistered?: boolean }).__d3ForceRegistered = true;
    }

    const nodeText = theme === 'dark' ? '#cdd6f4' : '#111827';
    const edgeText = theme === 'dark' ? '#a6adc8' : '#374151';
    const edgeLine = theme === 'dark' ? '#6c7086' : '#9ca3af';

    cy = cytoscapeImpl({
      container: containerEl,
      elements: buildElements(metadata),
      // Quick deterministic seed; continuous physics takes over below.
      layout: { name: 'grid' },
      style: [
        {
          selector: 'node',
          style: {
            label: 'data(label)',
            color: nodeText,
            'font-size': '11px',
            'text-wrap': 'wrap',
            'text-max-width': '120px',
            'text-valign': 'bottom',
            'text-halign': 'center',
            'text-margin-y': 6,
            // Outline keeps labels legible over edges/background.
            'text-outline-width': 2,
            'text-outline-color': theme === 'dark' ? '#0f111a' : '#ffffff',
            // Size by connection count (degree); falls back to ~40px at degree 0.
            width: 'mapData(degree, 0, 8, 36, 72)',
            height: 'mapData(degree, 0, 8, 36, 72)',
            'border-width': 2,
            'border-color': 'rgba(255,255,255,0.10)'
          }
        },
        {
          selector: 'node[status = "green"]',
          style: {
            'background-color': '#10a37f'
          }
        },
        {
          selector: 'node[status = "gray"]',
          style: {
            'background-color': '#6c7086'
          }
        },
        {
          selector: 'node[status = "red"]',
          style: {
            'background-color': '#b91c1c'
          }
        },
        {
          // Classification hubs (membership view): visually distinct from components.
          selector: 'node[status = "hub"]',
          style: {
            'background-color': '#7c3aed',
            shape: 'diamond',
            'font-size': '13px',
            'font-weight': 'bold',
            'border-color': 'rgba(255,255,255,0.35)'
          }
        },
        {
          selector: 'node.selected',
          style: {
            'border-width': 4,
            'border-color': '#b7f4df'
          }
        },
        {
          selector: 'node.highlight',
          style: {
            'border-width': 3,
            'border-color': '#7dd3fc'
          }
        },
        {
          selector: 'node.faded',
          style: {
            opacity: 0.15
          }
        },
        {
          selector: 'edge',
          style: {
            width: 2,
            'line-color': edgeLine,
            'target-arrow-color': edgeLine,
            'target-arrow-shape': 'triangle',
            'curve-style': 'bezier',
            label: 'data(rel)',
            'font-size': '8px',
            color: edgeText,
            'text-rotation': 'autorotate'
          }
        },
        {
          // Membership edges: dashed + faint + unlabeled, so classification never
          // reads as assembly (hasPart keeps the solid arrow style).
          selector: 'edge[rel = "in"]',
          style: {
            width: 1,
            'line-style': 'dashed',
            opacity: 0.45,
            'target-arrow-shape': 'none',
            label: ''
          }
        },
        {
          selector: 'edge.highlight',
          style: {
            width: 2.6,
            'line-color': theme === 'dark' ? '#7dd3fc' : '#0284c7',
            'target-arrow-color': theme === 'dark' ? '#7dd3fc' : '#0284c7'
          }
        },
        {
          selector: 'edge.faded',
          style: {
            opacity: 0.12
          }
        }
      ]
    });

    cy.on('tap', 'node', (evt: cytoscape.EventObject) => {
      const id = evt.target.id();
      dispatch('select', id);
    });

    cy.on('mouseover', 'node', (evt: cytoscape.EventObject) => {
      const id = evt.target.id();
      applyHoverFocus(id);
    });

    cy.on('mouseout', 'node', () => {
      applyHoverFocus(null);
    });

    lastGraphSignature = computeGraphSignature(metadata);
    applySelection(selected);
    applyThemeStyles();

    // Kick off continuous physics, then fit once after it has had a moment to
    // spread the nodes (an infinite layout never emits 'layoutstop').
    startPhysics();
    setTimeout(() => {
      if (cy && !didInitialFit) {
        cy.fit(undefined, 30);
        didInitialFit = true;
      }
    }, 1200);
  });

  // Only rebuild elements when the underlying graph changes. Clicking a node
  // updates `selected` and should NOT rebuild (prevents zoom/viewport jumps).
  $: if (cy) {
    const sig = computeGraphSignature(metadata);
    if (sig !== lastGraphSignature) {
      const zoom = cy.zoom();
      const pan = cy.pan();
      cy.json({ elements: buildElements(metadata) });
      // Re-activate physics so new nodes get placed and the graph re-settles.
      startPhysics();
      cy.zoom(zoom);
      cy.pan(pan);
      lastGraphSignature = sig;
    }
  }

  $: if (cy) {
    applySelection(selected);
  }

  $: if (cy) {
    applyThemeStyles();
  }

  // Reshuffle node positions and let physics re-settle them from scratch.
  function relayout() {
    if (!cy) return;
    const w = containerEl?.clientWidth ?? 800;
    const h = containerEl?.clientHeight ?? 600;
    cy.nodes().forEach((n) => {
      n.position({ x: Math.random() * w, y: Math.random() * h });
    });
    startPhysics();
    setTimeout(() => cy?.fit(undefined, 30), 900);
  }

  onDestroy(() => {
    physicsLayout?.stop();
    physicsLayout = null;
    cy?.destroy();
    cy = null;
  });
</script>

<div class="graph-root">
  <div class="graph-header">
    <h2>Ontology Graph</h2>
    <div class="graph-actions">
      <div class="membership-toggle" role="group" aria-label="Membership edges">
        <button on:click={() => (membershipMode = 'none')} class:active={membershipMode === 'none'}>
          Rel only
        </button>
        <button on:click={() => (membershipMode = 'level')} class:active={membershipMode === 'level'}>
          Level
        </button>
        <button on:click={() => (membershipMode = 'group')} class:active={membershipMode === 'group'}>
          Group
        </button>
      </div>
      <button on:click={() => (showPhysicsPanel = !showPhysicsPanel)} class:active={showPhysicsPanel}>
        ⚙ Physics
      </button>
      <button on:click={togglePhysics} class:active={physicsOn}>
        {physicsOn ? '⏸ Pause' : '▶ Resume'}
      </button>
      <button on:click={() => cy?.fit(undefined, 20)}>Fit</button>
      <button on:click={relayout}>Re-layout</button>
    </div>
  </div>
  <div class="graph-stage">
    <div class="graph-canvas" bind:this={containerEl}></div>

    {#if showPhysicsPanel}
      <div class="physics-panel">
        <div class="physics-title">Physics</div>

        <div class="physics-row">
          <label for="knob-link">Link distance</label>
          <input
            id="knob-link"
            type="range"
            min="20"
            max="400"
            step="5"
            bind:value={linkDistance}
            on:input={onKnobChange}
          />
          <span class="physics-val">{linkDistance}</span>
        </div>

        <div class="physics-row">
          <label for="knob-charge">Repulsion</label>
          <input
            id="knob-charge"
            type="range"
            min="0"
            max="1500"
            step="25"
            bind:value={repulsion}
            on:input={onKnobChange}
          />
          <span class="physics-val">{repulsion}</span>
        </div>

        <div class="physics-row">
          <label for="knob-collide">Collision</label>
          <input
            id="knob-collide"
            type="range"
            min="0"
            max="120"
            step="2"
            bind:value={collideRadius}
            on:input={onKnobChange}
          />
          <span class="physics-val">{collideRadius}</span>
        </div>
      </div>
    {/if}
  </div>
</div>

<style>
  .graph-root {
    display: flex;
    flex-direction: column;
    height: 100%;
  }

  .graph-header {
    display: flex;
    align-items: center;
    justify-content: space-between;
    padding: 12px 16px;
    border-bottom: 1px solid var(--ds-border-soft);
    background: var(--ds-panel-2);
  }

  h2 {
    margin: 0;
    font-size: 14px;
    text-transform: uppercase;
    letter-spacing: 0.06em;
    color: var(--ds-muted);
  }

  .graph-actions {
    display: flex;
    gap: 8px;
  }

  .membership-toggle {
    display: flex;
    gap: 0;
    border: 1px solid var(--ds-border);
    border-radius: 8px;
    overflow: hidden;
  }

  .membership-toggle button {
    border: none;
    border-radius: 0;
    border-right: 1px solid var(--ds-border);
  }

  .membership-toggle button:last-child {
    border-right: none;
  }

  button {
    background: var(--ds-surface-2);
    border: 1px solid var(--ds-border);
    color: var(--ds-text);
    padding: 6px 10px;
    border-radius: 8px;
    font-size: 13px;
    cursor: pointer;
  }

  button.active {
    border-color: #10a37f;
    color: #10a37f;
  }

  .graph-stage {
    position: relative;
    flex: 1;
    display: flex;
    min-height: 0;
  }

  .graph-canvas {
    flex: 1;
    min-height: 320px;
    background: radial-gradient(1200px 600px at 20% 10%, rgba(203, 166, 247, 0.10), transparent 50%),
      radial-gradient(900px 500px at 80% 30%, rgba(16, 163, 127, 0.10), transparent 55%),
      var(--ds-bg);
  }

  .physics-panel {
    position: absolute;
    top: 12px;
    right: 12px;
    width: 232px;
    padding: 12px 14px;
    border-radius: 12px;
    border: 1px solid var(--ds-border);
    background: var(--ds-panel);
    box-shadow: 0 8px 30px rgba(0, 0, 0, 0.22);
    z-index: 5;
  }

  .physics-title {
    font-size: 12px;
    text-transform: uppercase;
    letter-spacing: 0.06em;
    color: var(--ds-muted);
    margin-bottom: 10px;
  }

  .physics-row {
    display: grid;
    grid-template-columns: 84px 1fr 34px;
    align-items: center;
    gap: 8px;
    margin-bottom: 8px;
  }

  .physics-row label {
    font-size: 12px;
    color: var(--ds-text);
  }

  .physics-row input[type='range'] {
    width: 100%;
    accent-color: #10a37f;
  }

  .physics-val {
    font-size: 12px;
    color: var(--ds-muted);
    text-align: right;
    font-variant-numeric: tabular-nums;
  }

</style>
