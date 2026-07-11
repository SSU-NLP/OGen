/**
 * Generate the render-truthful flowbite-real regime from the INSTALLED flowbite-svelte.
 *
 * One in-memory metadata object drives all three artifacts, so the registry-consistency
 * guard's `set(metadata) == set(registry)` can never drift:
 *   1. apps/front/src/lib/flowbite.ds.ts            (the renderable registry + metadata)
 *   2. eval/datasets/ds/flowbite-real.metadata.json (the eval DS oracle)
 *   3. eval/datasets/ds_maps/flowbite-real.json     (capability -> component map)
 *
 * Leaves are direct re-exports of real flowbite-svelte components. Screen-level organisms
 * (reused from flowbite-app.metadata.json) all map to one generic FlowbiteSection and carry
 * an authored hasPart over registered leaves, giving the planner blueprint heads.
 *
 * Usage:  node eval/ingest/build_flowbite_real.mjs
 */
import fs from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";
import { DROP, TEXT_BEARING, PRIMITIVES, LAYOUT, PROP_OVERRIDES, ITEM_TEMPLATES, category } from "./flowbite_real.config.mjs";

const HERE = path.dirname(fileURLToPath(import.meta.url));
const ROOT = path.resolve(HERE, "../.."); // eval/ingest -> repo root
const DIST = path.join(ROOT, "apps/front/node_modules/flowbite-svelte/dist");
const APP_META = path.join(ROOT, "eval/datasets/ds/flowbite-app.metadata.json");
const APP_DSMAP = path.join(ROOT, "eval/datasets/ds_maps/flowbite-app.json");
const OUT_DS_TS = path.join(ROOT, "apps/front/src/lib/flowbite.ds.ts");
const OUT_META = path.join(ROOT, "eval/datasets/ds/flowbite-real.metadata.json");
const OUT_DSMAP = path.join(ROOT, "eval/datasets/ds_maps/flowbite-real.json");

const humanize = (n) => n.replace(/([a-z0-9])([A-Z])/g, "$1 $2");

// --- 1. enumerate real component exports from dist (export { default as X }) ----------
// Also records the top-level dist folder each export lives in ("forms", "buttons", ...):
// flowbite's own package taxonomy, reused as the semantic group (ogen:inCategory).
const exportGroup = {};
function enumerateExports(dir) {
  const names = new Set();
  const re = /export\s*\{\s*default as ([A-Z][A-Za-z0-9]*)\s*\}/g;
  const walk = (d, top) => {
    for (const e of fs.readdirSync(d, { withFileTypes: true })) {
      const p = path.join(d, e.name);
      if (e.isDirectory()) walk(p, top ?? e.name);
      else if (e.name === "index.js") {
        const text = fs.readFileSync(p, "utf8");
        let m;
        while ((m = re.exec(text))) {
          names.add(m[1]);
          if (top && !exportGroup[m[1]]) exportGroup[m[1]] = top;
        }
      }
    }
  };
  walk(dir, undefined);
  return [...names].sort();
}

const allExports = enumerateExports(DIST);
const leaves = allExports.filter((n) => !DROP.has(n));
const leafSet = new Set(leaves);

// Container-compound leaves: real flowbite-svelte components that nest child items.
// Without an authored hasPart the engine's _derive_role classifies them as leaves and
// the validator forbids their (correct) children, so the fill/repair loop fails. Each
// listed child is filtered to the registered set before emission (mirrors the organism
// path below); a parent left with no registered child simply stays a leaf.
const HASPART = {
  Accordion: ["AccordionItem"],
  Tabs: ["TabItem"],
  Breadcrumb: ["BreadcrumbItem"],
  BottomNav: ["BottomNavItem", "BottomNavHeader"],
  ButtonGroup: ["Button", "GradientButton"],
  Listgroup: ["ListgroupItem"],
  Carousel: ["Slide", "Thumbnails", "Controls", "CarouselIndicators"],
  Table: ["TableHead", "TableHeadCell", "TableBody", "TableBodyRow", "TableBodyCell"],
  Sidebar: ["SidebarGroup", "SidebarItem", "SidebarDropdownWrapper"],
  Navbar: ["NavLi", "NavUl", "NavBrand", "NavHamburger"],
  Dropdown: ["DropdownItem", "DropdownHeader", "DropdownDivider", "DropdownGroup"],
};

// --- 2. reuse authored app-screen organisms (Organism category, type not a real export) -
const appMeta = JSON.parse(fs.readFileSync(APP_META, "utf8"));
const organisms = Object.values(appMeta).filter(
  (c) => c.category === "Organism" && !leafSet.has(c.type) && Array.isArray(c.hasPart) && c.hasPart.length,
);
const registeredIds = new Set([
  ...leaves,
  ...organisms.map((o) => o.type),
  ...Object.keys(PRIMITIVES),
]);

// --- layout validation: every part id referenced by a LAYOUT blueprint must be a
// registered renderable component AND appear in that organism's hasPart (typo guard).
function layoutPartIds(node, acc = []) {
  for (const c of node.children || []) {
    if (typeof c === "string") acc.push(c);
    else if (c.part) { acc.push(c.part); layoutPartIds(c, acc); } // recurse nested item children
    else if (c.type) layoutPartIds(c, acc);
  }
  return acc;
}

// --- 3. build the single metadata object ---------------------------------------------
const metadata = {};
for (const name of leaves) {
  const propSchema = {};
  if (TEXT_BEARING.has(name)) {
    propSchema.text = { type: "string", default: humanize(name), description: "Text content" };
  }
  if (PROP_OVERRIDES[name]) Object.assign(propSchema, PROP_OVERRIDES[name]);
  const hasPart = (HASPART[name] || []).filter((id) => leafSet.has(id));
  const itemTemplate = ITEM_TEMPLATES[name];
  if (itemTemplate) {
    // Every part referenced by the item template must be a registered renderable id AND
    // appear in this component's hasPart (typo / un-registered-part guard, mirrors LAYOUT).
    const bad = layoutPartIds(itemTemplate).filter((id) => !hasPart.includes(id));
    if (bad.length) throw new Error(`ITEM_TEMPLATES[${name}] references non-hasPart ids: ${bad.join(", ")}`);
  }
  metadata[name] = {
    type: name,
    label: humanize(name),
    comment: `Flowbite-Svelte ${humanize(name)} component.`,
    keywords: [name.toLowerCase()],
    category: category(name),
    // Semantic group = flowbite's own dist folder taxonomy (forms, buttons, navbar, ...).
    // Classification only (ogen:inCategory) — never used for assembly (hasPart).
    ...(exportGroup[name] ? { group: exportGroup[name] } : {}),
    propSchema,
    ...(hasPart.length ? { hasPart } : {}),
    ...(itemTemplate ? { itemTemplate } : {}),
  };
}
for (const o of organisms) {
  const hasPart = o.hasPart.filter((id) => registeredIds.has(id)); // keep only renderable parts
  const layout = LAYOUT[o.type];
  if (layout) {
    const bad = layoutPartIds(layout).filter((id) => !hasPart.includes(id));
    if (bad.length) throw new Error(`LAYOUT[${o.type}] references non-hasPart ids: ${bad.join(", ")}`);
  }
  metadata[o.type] = {
    type: o.type,
    label: humanize(o.type),
    comment: `Application screen: ${humanize(o.type)}. Composed from ${hasPart.join(", ")}.`,
    keywords: [o.type.toLowerCase(), "screen", "page"],
    category: "Organism",
    group: "screens",
    hasPart,
    propSchema: {},
    ...(layout ? { layout } : {}),
  };
}

// --- layout primitives: local renderable containers the layout blueprints compose with.
for (const [name, meta] of Object.entries(PRIMITIVES)) {
  metadata[name] = { group: "layout", ...meta };
}

// --- 4. capability ds_map: reuse flowbite-app, filter to registered ids ----------------
const srcMap = JSON.parse(fs.readFileSync(APP_DSMAP, "utf8"));
const dsMap = {};
for (const [cap, val] of Object.entries(srcMap)) {
  if (cap === "_comment") {
    dsMap._comment =
      "flowbite-real (DS-B, render-truthful). GENERATED by build_flowbite_real.mjs from the " +
      "installed flowbite-svelte — every id is a real renderable frontend component. " +
      "Empty = unsupported by Flowbite (=> out_of_catalog).";
    continue;
  }
  dsMap[cap] = (val || []).filter((id) => registeredIds.has(id));
}

// --- 5. emit flowbite.ds.ts -----------------------------------------------------------
const importList = leaves.map((n) => `  ${n}`).join(",\n");
const registryLines = [
  ...leaves.map((n) => `  ${n},`),
  ...organisms.map((o) => `  ${o.type}: FlowbiteSection,`),
  ...Object.keys(PRIMITIVES).map((n) => `  ${n}: ${n}Primitive,`),
  "  default: Container",
].join("\n");

const dsTs = `// GENERATED by eval/ingest/build_flowbite_real.mjs — do not edit by hand.
//
// The render-truthful flowbite-real registry: ${leaves.length} real flowbite-svelte leaves
// + ${organisms.length} authored screen organisms (-> FlowbiteSection). Kept SEPARATE from the
// demo-ds \`designSystem\` (ds.ts) to avoid name collisions. \`eval/registry.py\` parses the
// keys of \`flowbiteDesignSystem\`; \`/render?ds=flowbite\` renders against it.
import {
${importList}
} from 'flowbite-svelte';
import FlowbiteSection from './flowbite/FlowbiteSection.svelte';
${Object.keys(PRIMITIVES).map((n) => `import ${n}Primitive from './flowbite/${n}.svelte';`).join("\n")}
import Container from './components/Container.svelte';

export const flowbiteDesignSystem: Record<string, any> = {
${registryLines}
};

export const flowbiteDesignSystemMetadata: Record<string, any> = ${JSON.stringify(metadata, null, 2)};
`;

fs.writeFileSync(OUT_DS_TS, dsTs);
fs.writeFileSync(OUT_META, JSON.stringify(metadata, null, 2) + "\n");
fs.writeFileSync(OUT_DSMAP, JSON.stringify(dsMap, null, 2) + "\n");

const supportedCaps = Object.entries(dsMap).filter(([k, v]) => k !== "_comment" && v.length).length;
console.log(`flowbite-real generated:`);
console.log(`  leaves:    ${leaves.length}  (dropped ${allExports.length - leaves.length})`);
console.log(`  organisms: ${organisms.length}`);
console.log(`  registry:  ${registeredIds.size} ids  -> ${path.relative(ROOT, OUT_DS_TS)}`);
console.log(`  metadata:  ${Object.keys(metadata).length} ids -> ${path.relative(ROOT, OUT_META)}`);
console.log(`  ds_map:    ${supportedCaps}/${Object.keys(dsMap).length - 1} capabilities supported -> ${path.relative(ROOT, OUT_DSMAP)}`);
