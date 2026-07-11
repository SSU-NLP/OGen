/**
 * Ingest Flowbite-Svelte into our metadata.json shape (membership-first).
 *
 * Why membership-first: the spike showed prop ENUMS (color/size/...) are not reliably
 * extractable — they live behind tailwind-variants `tv()` configs + svelte/elements
 * intersections that the type checker erases to `any`/`string`. The reliable,
 * high-value signal is the COMPONENT LIST (membership): a big, confusable real catalog
 * (~180 names) to stress "does the model invent / mis-name components?". Enums for a few
 * key components can be curated later (CURATED_ENUMS).
 *
 * Membership source = the package's component declaration files: every
 * `*.svelte.d.ts` under dist is one component (filename = component name). No type
 * resolution needed, so this runs with plain Node.
 *
 * Usage:  node eval/ingest/flowbite.mjs <path-to-flowbite-svelte/dist> <out.json>
 */
import fs from "node:fs";
import path from "node:path";

const distDir = path.resolve(process.argv[2]);
const outPath = path.resolve(process.argv[3] || "flowbite.metadata.json");

function walk(dir) {
  const out = [];
  for (const e of fs.readdirSync(dir, { withFileTypes: true })) {
    const p = path.join(dir, e.name);
    if (e.isDirectory()) out.push(...walk(p));
    else if (e.name.endsWith(".svelte.d.ts")) out.push(e.name.replace(/\.svelte\.d\.ts$/, ""));
  }
  return out;
}

// Heuristic Atomic-Design level (only needs to be a valid ex:UIElement subclass;
// does NOT affect membership/enum scoring).
const ORGANISM = /Navbar|Sidebar|Modal|Drawer|Table$|Footer|BottomNav|Datepicker|Carousel|Gallery|Mockup|ScrollSpy|Banner|MegaMenu|Timeline|Toolbar/;
const MOLECULE = /Card|Alert|Breadcrumb|Pagination|Dropdown|Tabs?$|Accordion|Rating|ButtonGroup|Listgroup|Popover|Tooltip|Toast|Stepper|Speeddial|Indicator|Form|Group$|Item$/;
function category(name) {
  if (ORGANISM.test(name)) return "Organism";
  if (MOLECULE.test(name)) return "Molecule";
  return "Atom";
}

// Curated compound families → hasPart (structural metric stays limited for a flat lib).
const HASPART = {
  Accordion: ["AccordionItem"],
  Tabs: ["TabItem"],
  Breadcrumb: ["BreadcrumbItem"],
  BottomNav: ["BottomNavItem", "BottomNavHeader"],
  ButtonGroup: ["Button", "GradientButton"],
  Listgroup: ["ListgroupItem"],
  Carousel: ["Slide", "Thumbnails", "Controls", "CarouselIndicators"],
  Table: ["TableHead", "TableBody", "TableHeadCell", "TableBodyRow", "TableBodyCell"],
  Sidebar: ["SidebarGroup", "SidebarItem", "SidebarDropdownWrapper"],
  Navbar: ["NavLi", "NavUl", "NavBrand", "NavHamburger"],
};

// Optional hand-curated enums for a few high-use components (from docs). Empty for now.
const CURATED_ENUMS = {
  // Button: { color: ["primary","alternative","dark","light","green","red","yellow","purple"], size: ["xs","sm","md","lg","xl"] },
};

// Non-component helper modules to skip.
const SKIP = new Set(["uiHelpers"]);

const names = [...new Set(walk(distDir))].filter((n) => !SKIP.has(n)).sort();

const metadata = {};
for (const name of names) {
  const propSchema = {};
  const enums = CURATED_ENUMS[name];
  if (enums) for (const [k, vals] of Object.entries(enums)) propSchema[k] = { type: "string", enum: vals };
  metadata[name] = {
    type: name,
    label: name.replace(/([a-z])([A-Z])/g, "$1 $2"),
    comment: `Flowbite-Svelte ${name} component.`,
    keywords: [name.toLowerCase()],
    category: category(name),
    ...(HASPART[name] ? { hasPart: HASPART[name] } : {}),
    propSchema,
  };
}

fs.writeFileSync(outPath, JSON.stringify(metadata, null, 2));
console.log(`Wrote ${names.length} components → ${outPath}`);
console.log("sample:", names.slice(0, 30).join(", "));
