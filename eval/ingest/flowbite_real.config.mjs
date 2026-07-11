/**
 * Human-authored config for build_flowbite_real.mjs — the curated bits the generator
 * merges with the auto-enumerated flowbite-svelte/dist component list.
 *
 * Keep this file small and reviewable; everything mechanical lives in the generator.
 */

// Components NOT to register as standalone renderable ids. Populated empirically from the
// render sweep (build_flowbite_real.mjs --check): a name lands here if rendering it in
// isolation CRASHES (e.g. a context child that hard-throws without its parent provider).
// Context children that merely render empty are fine to keep (0 Fallback still holds).
export const DROP = new Set([
  // (was: TableHead/TableHeadCell — they hard-throw when rendered in ISOLATION without a
  // Table ancestor. Now registered: the engine only ever emits them NESTED inside a Table
  // (via Table's ogen:itemTemplate), where flowbite provides the required context, so the
  // isolation crash never occurs in generated trees. Do not render them as standalone roots.)
]);

// Components whose primary content is text rendered via a `children` snippet. They get a
// `text` propSchema entry (default = humanized name) so UIRenderer's props.text path shows
// visible text. Others keep empty propSchema (membership-first; enums aren't extractable).
export const TEXT_BEARING = new Set([
  "A", "Alert", "Badge", "Banner", "Blockquote", "Button", "ButtonToggle",
  "Card", "Heading", "Helper", "Hr", "Kbd", "Label", "Mark", "P", "Caption",
  "Toast", "Tooltip", "Popover", "NavLi", "FooterLink", "ListgroupItem",
  "BreadcrumbItem", "DropdownItem", "AccordionItem",
  "TimelineItem", "DescriptionList", "CloseButton",
  // Table cells carry per-cell content the model fills (column headers + body values).
  "TableHeadCell", "TableBodyCell",
  // NOTE: SidebarItem (renders `label`) and TabItem (renders `title`) are NOT here — they
  // render a named prop, not slot text, so they get their real content key via PROP_OVERRIDES.
]);

// Layout primitives: local components (apps/front/src/lib/flowbite/*.svelte) the ontology's
// layout blueprints compose screens from. uiRole=Container makes the engine's role
// derivation explicit (rule 1) so the validator lets them hold children.
export const PRIMITIVES = {
  Stack: {
    type: "Stack", label: "Stack", category: "Atom", uiRole: "Container",
    comment: "Layout primitive: flex stack (row or column) with a gap.",
    keywords: ["stack", "layout", "flex", "row", "column"],
    propSchema: {
      direction: { type: "string", enum: ["row", "column"], default: "column", description: "Flex direction" },
      gap: { type: "number", default: 4, description: "Spacing scale (4 = 1rem)" },
      padding: { type: "number", default: 0, description: "Container inset, same scale" },
      align: { type: "string", default: "stretch", description: "align-items" },
    },
  },
  Grid: {
    type: "Grid", label: "Grid", category: "Atom", uiRole: "Container",
    comment: "Layout primitive: CSS grid with a fixed column count.",
    keywords: ["grid", "layout", "columns", "cards"],
    propSchema: {
      cols: { type: "number", default: 3, description: "Column count" },
      gap: { type: "number", default: 4, description: "Spacing scale (4 = 1rem)" },
      padding: { type: "number", default: 0, description: "Container inset, same scale" },
    },
  },
  Region: {
    type: "Region", label: "Region", category: "Atom", uiRole: "Container",
    comment: "Layout primitive: semantic screen region (sidebar/header/main/footer/aside).",
    keywords: ["region", "layout", "sidebar", "main", "area"],
    propSchema: {
      area: { type: "string", enum: ["sidebar", "header", "main", "footer", "aside"], default: "main", description: "Semantic area" },
      width: { type: "string", default: "", description: "Fixed width (empty = flex-grow)" },
      gap: { type: "number", default: 4, description: "Spacing scale (4 = 1rem)" },
      padding: { type: "number", default: 0, description: "Container inset, same scale" },
    },
  },
};

// Layout blueprints for the 8 hard-task screens — the ontology's DESIGN knowledge.
// Shape: a layout node {type: Stack|Grid|Region, props, children}; children items are
// either a part reference (string component id, or {part, repeat:[min,max], optional})
// or a nested layout node. The engine expands this DETERMINISTICALLY into the skeleton
// (fixed_type + fixed_props slots) and stamps the authored props after fill — the LLM
// never chooses arrangement. Part ids must appear in the organism's hasPart.
export const LAYOUT = {
  AdminDashboard: {
    // gap 6 separates the sidebar rail from main; main gap 6 gives the
    // header / KPI grid / tabs / table sections breathing room (was cramped).
    type: "Stack", props: { direction: "row", gap: 6 },
    children: [
      { type: "Region", props: { area: "sidebar", width: "15rem" }, children: ["Sidebar"] },
      { type: "Region", props: { area: "main", gap: 6, padding: 2 }, children: [
        // Search capped to a fixed rail so the Heading keeps one line.
        { type: "Stack", props: { direction: "row", gap: 6, align: "center" }, children: [
          "Heading",
          { type: "Region", props: { area: "aside", width: "20rem" }, children: ["Search"] },
        ] },
        { type: "Grid", props: { cols: 3, gap: 4 }, children: [{ part: "Card", repeat: [3, 4] }] },
        "Tabs", "Table", "Pagination",
      ] },
    ],
  },
  SettingsPage: {
    type: "Stack", props: { direction: "column", gap: 4 },
    children: [
      "Breadcrumb", "Heading",
      { type: "Stack", props: { direction: "column", gap: 3 }, children: [{ part: "Input", repeat: [2, 3] }] },
      { type: "Stack", props: { direction: "row", gap: 6, align: "center" }, children: ["Toggle", "Select"] },
      { type: "Stack", props: { direction: "row", gap: 2 }, children: ["Button"] },
    ],
  },
  CheckoutPage: {
    type: "Stack", props: { direction: "column", gap: 4 },
    children: [
      "Heading",
      { type: "Stack", props: { direction: "row", gap: 6 }, children: [
        { type: "Region", props: { area: "main" }, children: [{ part: "Input", repeat: [2, 4] }, "Select"] },
        { type: "Region", props: { area: "aside", width: "18rem" }, children: ["Card", "Button"] },
      ] },
    ],
  },
  SignupForm: {
    type: "Stack", props: { direction: "column", gap: 3 },
    children: ["Label", { part: "Input", repeat: [2, 3] }, "Helper", "Checkbox", "Button"],
  },
  DataExplorer: {
    type: "Stack", props: { direction: "column", gap: 4 },
    children: [
      { type: "Stack", props: { direction: "row", gap: 3, align: "center" }, children: ["Search", { part: "Select", repeat: [1, 2] }] },
      "Table", "Pagination",
    ],
  },
  ProductDetail: {
    type: "Stack", props: { direction: "column", gap: 6 },
    children: [
      { type: "Stack", props: { direction: "row", gap: 6 }, children: [
        { type: "Region", props: { area: "main" }, children: ["Carousel"] },
        { type: "Region", props: { area: "aside", width: "22rem" }, children: [
          { type: "Stack", props: { direction: "column", gap: 3 }, children: ["Heading", "Badge", "Rating", "Input", "Button"] },
        ] },
      ] },
      "Tabs",
    ],
  },
  ProfilePage: {
    type: "Stack", props: { direction: "column", gap: 4 },
    children: [
      { type: "Stack", props: { direction: "row", gap: 4, align: "center" }, children: ["Avatar", "Heading", "Badge"] },
      "Textarea",
      { type: "Stack", props: { direction: "row", gap: 6, align: "center" }, children: ["Toggle", "Button"] },
    ],
  },
  NotificationsCenter: {
    type: "Stack", props: { direction: "column", gap: 4 },
    children: [
      { type: "Stack", props: { direction: "row", gap: 3, align: "center" }, children: ["Badge", "Button"] },
      "Tabs", "Listgroup",
      { part: "Card", repeat: [0, 2] },
    ],
  },
  // --- added so the remaining survey archetypes render on-request instead of Fallback shells ---
  LoginForm: {
    type: "Stack", props: { direction: "column", gap: 3 },
    children: ["Heading", { part: "Input", repeat: [2, 2] }, "Button"],
  },
  ContactForm: {
    type: "Stack", props: { direction: "column", gap: 3 },
    children: ["Heading", { part: "Input", repeat: [2, 2] }, "Textarea", "Button"],
  },
  PricingSection: {
    type: "Stack", props: { direction: "column", gap: 6 },
    children: [
      "Heading",
      { type: "Grid", props: { cols: 3, gap: 4 }, children: [{ part: "Card", repeat: [3, 3] }] },
      "Button",
    ],
  },
  SearchResults: {
    type: "Stack", props: { direction: "column", gap: 4 },
    children: ["Heading", "Search", "Listgroup", "Pagination"],
  },
  DataTableView: {
    type: "Stack", props: { direction: "column", gap: 4 },
    children: ["Heading", "Table", "Pagination"],
  },
  OrderHistory: {
    type: "Stack", props: { direction: "column", gap: 4 },
    children: ["Heading", "Table", "Pagination"],
  },
  ProfileCard: {
    type: "Stack", props: { direction: "column", gap: 4 },
    children: [
      { type: "Stack", props: { direction: "row", gap: 4, align: "center" }, children: ["Avatar", "Heading", "Badge"] },
      "Textarea", "Button",
    ],
  },
  FAQ: {
    type: "Stack", props: { direction: "column", gap: 4 },
    children: ["Heading", "Search", "Accordion"],
  },
  TeamMembers: {
    type: "Stack", props: { direction: "column", gap: 4 },
    children: ["Heading", "Listgroup"],
  },
  PricingTable: {
    type: "Stack", props: { direction: "column", gap: 4 },
    children: [
      "Heading", "Table",
      { type: "Stack", props: { direction: "row", gap: 3 }, children: [{ part: "Button", repeat: [3, 3] }] },
    ],
  },
  SettingsTabs: {
    type: "Stack", props: { direction: "column", gap: 4 },
    children: ["Heading", "Tabs"],
  },
};

// Extra propSchema entries for specific leaf components. Merged on top of the auto-generated
// (TEXT_BEARING) schema — values set "default" to control UIRenderer.applyDefaults behaviour.
// Used primarily to override flowbite-svelte component defaults that are wrong for demo/eval
// rendering (e.g. Sidebar defaults position:"fixed" which overlay-traps inside Region).
// `dsControlled: true` marks a prop as DESIGN-SYSTEM owned: the engine applies its
// default deterministically and HIDES it from the scaffold content-fill, so the neural
// model can never clobber presentation/structure (Card padding, Sidebar position) — the
// ontology guarantees layout/style, the model only writes content. (engine._fill_layout_scaffold)
export const PROP_OVERRIDES = {
  Sidebar: {
    position: { type: "string", enum: ["static", "fixed", "absolute"], default: "static", dsControlled: true },
    alwaysOpen: { type: "boolean", default: true, dsControlled: true },
    disableBreakpoints: { type: "boolean", default: true, dsControlled: true },
  },
  // flowbite Heading defaults to h1 (text-5xl) — far too large inside a screen
  // section; h2 keeps section titles on one line in a content column.
  Heading: {
    tag: { type: "string", enum: ["h1", "h2", "h3", "h4", "h5", "h6"], default: "h2", description: "Heading level", dsControlled: true },
  },
  // flowbite-svelte v1.x Card.base carries NO padding (only border/rounded/bg) — slot
  // content sits flush against the edge. flowbite's own examples wrap card bodies in a
  // padded div; we express that inset as a DS default class so KPI/content cards breathe.
  Card: {
    class: { type: "string", default: "p-4", description: "Container inset (Tailwind padding)", dsControlled: true },
  },
  // SidebarItem renders a `label` prop (not slot text); TabItem renders `title`. These are
  // CONTENT keys (not dsControlled) — the small model fills them per repeated item instance.
  SidebarItem: {
    label: { type: "string", default: "Menu item", description: "Nav item label" },
  },
  TabItem: {
    title: { type: "string", default: "Tab", description: "Tab title" },
  },
  // flowbite Carousel reads images[0] and CRASHES (not just empty) without an `images`
  // array — "executable" by the static metric but a render-truthfulness gap. DS-owned
  // default = network-free gray placeholder slides so it renders deterministically.
  Carousel: {
    images: {
      type: "array", dsControlled: true,
      default: [
        { src: "data:image/svg+xml,%3Csvg xmlns='http://www.w3.org/2000/svg' width='800' height='400'%3E%3Crect width='100%25' height='100%25' fill='%23e5e7eb'/%3E%3C/svg%3E", alt: "Slide 1" },
        { src: "data:image/svg+xml,%3Csvg xmlns='http://www.w3.org/2000/svg' width='800' height='400'%3E%3Crect width='100%25' height='100%25' fill='%23d1d5db'/%3E%3C/svg%3E", alt: "Slide 2" },
        { src: "data:image/svg+xml,%3Csvg xmlns='http://www.w3.org/2000/svg' width='800' height='400'%3E%3Crect width='100%25' height='100%25' fill='%239ca3af'/%3E%3C/svg%3E", alt: "Slide 3" },
      ],
      description: "Carousel slides",
    },
  },
  // flowbite Pagination iterates a `pages` array ({name,href}). Authored as a DS-owned
  // default so it renders page controls deterministically (the model adds no structure).
  Pagination: {
    // flowbite keys the each-block by href — each page needs a UNIQUE href or it throws
    // each_key_duplicate. dsControlled: structure is the DS's, never the model's.
    pages: {
      type: "array", dsControlled: true,
      default: [
        { name: "1", href: "#page-1" }, { name: "2", href: "#page-2" }, { name: "3", href: "#page-3" },
      ],
      description: "Page items",
    },
  },
};

// Composite internal structure (ogen:itemTemplate). Mirrors HASPART: wherever a composite is
// placed, the engine expands these repeated items DETERMINISTICALLY (structure/types/counts),
// and the small model only fills each item's content prop — so a tiny model composes the
// component with zero structural hallucination. Format == LAYOUT (Stack/Grid/{part,repeat,children}).
export const ITEM_TEMPLATES = {
  Sidebar: { children: [
    { type: "SidebarGroup", children: [{ part: "SidebarItem", repeat: [3, 6] }] },
  ] },
  Tabs: { children: [{ part: "TabItem", repeat: [2, 4] }] },
  Accordion: { children: [{ part: "AccordionItem", repeat: [2, 4] }] },
  Dropdown: { children: [{ part: "DropdownItem", repeat: [3, 6] }] },
  Listgroup: { children: [{ part: "ListgroupItem", repeat: [3, 6] }] },
  Breadcrumb: { children: [{ part: "BreadcrumbItem", repeat: [2, 4] }] },
  BottomNav: { children: [{ part: "BottomNavItem", repeat: [3, 5] }] },
  Navbar: { children: [{ part: "NavUl", children: [{ part: "NavLi", repeat: [3, 5] }] }] },
  // Table: fixed 4 columns so header count == per-row cell count; 4-6 body rows. `purpose`
  // hints (indexed per repeat) let the model align body cells to their column header.
  Table: { children: [
    { type: "TableHead", children: [
      { part: "TableHeadCell", repeat: [4, 4], purpose: "table column header — a short data field name, column" },
    ] },
    { type: "TableBody", children: [
      { part: "TableBodyRow", repeat: [4, 6], children: [
        { part: "TableBodyCell", repeat: [4, 4], purpose: "table cell value under column" },
      ] },
    ] },
  ] },
};

// Atomic-Design level heuristic (ported from flowbite.mjs). Only needs to be a valid
// level; for leaves it is cosmetic, for blueprint gating only Organism-with-hasPart matters.
const ORGANISM_RE = /Navbar|Sidebar|Modal|Drawer|Table$|Footer|BottomNav|Datepicker|Carousel|Gallery|Mockup|ScrollSpy|Banner|MegaMenu|Timeline|Toolbar|CommandPalette/;
const MOLECULE_RE = /Card|Alert|Breadcrumb|Pagination|Dropdown|Tabs?$|Accordion|Rating|ButtonGroup|Listgroup|Popover|Tooltip|Toast|Stepper|SpeedDial|Indicator|Form|Group$|Activity|Clipboard|DarkMode|Dialog/;
export function category(name) {
  if (ORGANISM_RE.test(name)) return "Organism";
  if (MOLECULE_RE.test(name)) return "Molecule";
  return "Atom";
}
