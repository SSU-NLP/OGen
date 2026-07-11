import pyoxigraph
from pyoxigraph import Store, RdfFormat
from sentence_transformers import SentenceTransformer
from sklearn.metrics.pairwise import cosine_similarity
from jsonschema import Draft7Validator
import numpy as np
import openai
import json
import os
import re
from collections import deque
from pathlib import Path

_JSON_FENCE = re.compile(r"```(?:json)?\s*(.*?)```", re.DOTALL)


def _loads_lenient(text):
    """Parse JSON from an LLM completion that may wrap it in markdown fences or prose.
    On-device backends (mlx_lm.server, some llama.cpp builds) accept but IGNORE
    response_format=json_object, so small models routinely emit ```json ... ``` or a
    leading sentence. Try strict parse → fenced block → first balanced {…}/[…] span.
    Raises json.JSONDecodeError on total failure (mirrors json.loads)."""
    text = (text or "").strip()
    if not text:
        return {}
    try:
        return json.loads(text)
    except json.JSONDecodeError:
        pass
    m = _JSON_FENCE.search(text)
    if m:
        try:
            return json.loads(m.group(1).strip())
        except json.JSONDecodeError:
            pass
    for open_ch, close_ch in (("{", "}"), ("[", "]")):
        start = text.find(open_ch)
        if start == -1:
            continue
        depth = 0
        for i in range(start, len(text)):
            if text[i] == open_ch:
                depth += 1
            elif text[i] == close_ch:
                depth -= 1
                if depth == 0:
                    try:
                        return json.loads(text[start:i + 1])
                    except json.JSONDecodeError:
                        break
    raise json.JSONDecodeError("no parseable JSON in completion", text, 0)


def build_tree_schema(allowed_ids, max_depth: int = 4, max_children: int = 8) -> dict:
    """Bounded JSON schema for a UI tree constrained to the closed-world catalog: every
    node's ``type`` ∈ ``allowed_ids`` (Fallback excluded → force a real component), shape
    {type, props, children}. Explicit depth-bounded expansion (NOT recursive ``$ref``) with
    ``maxItems`` per level so a weak model can't ramble within the grammar past the token cap
    → truncated invalid JSON (the failure mode that made an unbounded $ref schema collapse).
    Used for the engine's flat fallback and the constrained baseline."""
    enum = sorted(i for i in allowed_ids if i != FALLBACK_COMPONENT_ID) or sorted(allowed_ids)

    def node(depth: int) -> dict:
        n = {"type": "object",
             "properties": {"type": {"type": "string", "enum": enum},
                            "props": {"type": "object"}},
             "required": ["type"],
             "additionalProperties": False}
        if depth < max_depth:
            n["properties"]["children"] = {"type": "array", "items": node(depth + 1),
                                           "maxItems": max_children}
        return n

    return node(0)


def _slot_props_schema(slot: dict, enum: list, prop_schemas: dict | None) -> dict:
    """Bound the per-node ``props`` object — the open object is an escape hatch a weak
    model rambles inside (legal-but-unbounded junk → blows the token cap → truncation).
    Layout slots admit only {} (the engine stamps the authored props after fill); a
    single-candidate part slot is constrained to that component's declared propSchema
    keys with primitive types; multi-candidate slots stay open (no single schema)."""
    if slot.get("fixed_props") is not None:
        return {"type": "object", "additionalProperties": False}
    if prop_schemas and len(enum) == 1:
        ps = prop_schemas.get(enum[0])
        if isinstance(ps, dict):
            props = {}
            for k, v in ps.items():
                if isinstance(v, dict) and isinstance(v.get("enum"), list):
                    props[k] = {"type": "string", "enum": [str(x) for x in v["enum"]]}
                else:
                    t = v.get("type", "string") if isinstance(v, dict) else "string"
                    props[k] = {"type": t if t in ("string", "number", "integer", "boolean") else "string"}
            return {"type": "object", "properties": props, "additionalProperties": False}
    return {"type": "object"}


def build_skeleton_schema(skeleton: dict, allowed_ids, max_depth: int = 6,
                          prop_schemas: dict | None = None) -> dict:
    """Explicit (non-recursive) JSON schema mirroring the derived skeleton: each slot's
    ``type`` is constrained to its own candidate ids, and a parent whose skeleton has
    *required* (non-optional) child slots must emit a ``children`` array with
    ``minItems = #required`` — so a structured-output backend cannot collapse to a
    degenerate 1-node tree (the failure mode observed on weak models: the flat type-enum
    schema is satisfied by a lone ``{type: X}``). Terminates at leaves, so minItems never
    forces infinite depth. Fallback is excluded from every enum (force real components).
    Falls back to the flat ``build_tree_schema`` when the skeleton is absent or too large
    (grammar-compile guard)."""
    full = sorted({i for i in allowed_ids if i != FALLBACK_COMPONENT_ID}) or sorted(allowed_ids)

    def enum_for(slot):
        cands = list(slot.get("candidate_ids") or [])
        if slot.get("fixed_type"):
            cands.append(slot["fixed_type"])
        cands = sorted({c for c in cands if c and c != FALLBACK_COMPONENT_ID})
        return cands or full

    def conv(slot, depth):
        enum = enum_for(slot)
        node = {
            "type": "object",
            "properties": {"type": {"type": "string", "enum": enum},
                           "props": _slot_props_schema(slot, enum, prop_schemas)},
            "required": ["type"],
            "additionalProperties": False,
        }
        kids = [] if slot.get("selfContained") else list(slot.get("children") or [])
        if kids and depth < max_depth:
            n_required = sum(1 for c in kids if not c.get("optional"))
            child_schemas = [conv(c, depth + 1) for c in kids]
            # POSITIONAL enforcement via prefixItems (verified supported by xgrammar):
            # the i-th child must match the i-th slot — so sibling slots of the same type
            # (two Regions with different layout props) cannot be confused, and the
            # post-fill stamp's positional pairing is exact. items:false forbids extras
            # (bounds width). NO minItems/anyOf: minItems fails to COMPILE in xgrammar's
            # structural-tag mode (hybrid-reasoning models, e.g. Qwen3 on oMLX) → the
            # server silently falls back to prompt injection, losing the whole grammar
            # incl. the type enum; anyOf is per-item/order-free, so a weak model legally
            # repeats one branch (verified by feature bisect 2026-06-12). Trailing slots
            # may still be omitted (no minItems) — the completeness check repairs that.
            node["properties"]["children"] = {"type": "array",
                                              "prefixItems": child_schemas,
                                              "items": False}
            if n_required:
                node["required"].append("children")
        return node

    root = (skeleton or {}).get("root") or {}

    def count(slot):
        return 1 + sum(count(c) for c in (slot.get("children") or []))

    if not root or count(root) > 60:
        return build_tree_schema(allowed_ids)
    return conv(root, 0)


def _normalize_requirement_analysis(raw):
    """Coerce a (possibly malformed) analyze_requirement parse into the canonical shape:
    ``{required_components: [{type, keywords:[...], ...}], user_intent, suggested_anchor,
    required_features:[...]}``. Capable models match the schema; weak on-device models emit a
    bare top-level array, or required_components as plain strings — both break downstream
    (multi_seed_retrieve does ``analysis.get`` and ``isinstance(req, dict)``). Normalise at the
    source so every consumer sees the canonical shape."""
    if isinstance(raw, list):                      # bare array → the components list
        raw = {"required_components": raw}
    if not isinstance(raw, dict):
        raw = {}
    comps = raw.get("required_components")
    if not isinstance(comps, list):
        comps = raw.get("components") if isinstance(raw.get("components"), list) else []
    norm_comps = []
    for c in comps:
        if isinstance(c, str):
            norm_comps.append({"type": c, "keywords": []})
        elif isinstance(c, dict):
            t = (c.get("type") or c.get("name") or c.get("component")
                 or c.get("label") or c.get("purpose") or "")
            kw = c.get("keywords")
            norm_comps.append({**c, "type": str(t),
                               "keywords": list(kw) if isinstance(kw, list) else []})
    rf = raw.get("required_features")
    return {
        "required_components": norm_comps,
        "user_intent": str(raw.get("user_intent") or ""),
        "suggested_anchor": raw.get("suggested_anchor"),
        "required_features": rf if isinstance(rf, list) else [],
    }


# Reserved universal component the engine substitutes for any node it cannot place
# in the closed-world catalog. It is always renderable (the frontend registry maps it
# to a labelled placeholder) so the engine never emits an out-of-catalog `type`.
FALLBACK_COMPONENT_ID = "Fallback"


# ---------------------------------------------------------------------------
# Hardcoded composition rules (Phase 2b, "source A").
#
# These are the symbolic theory the planner reasons over: a node's structural
# *role* (orthogonal to its Atomic-Design level) and the containment law that
# only Container-role nodes may hold children. v1 keeps them as plain Python so
# we can iterate fast; once stable they migrate to ogen-core.ttl triples
# (`_derive_role` already prefers an explicit ogen:uiRole, so that move is
# purely additive). See docs/superpowers/specs/2026-06-02-bottom-up-ontology-design.md.
# ---------------------------------------------------------------------------
ROLE_CONTAINER = "Container"
ROLE_ACTION = "Action"
ROLE_INPUT = "Input"
ROLE_DISPLAY = "Display"

# Leaf roles may NOT hold children (the containment law). Container is the only
# role that nests; selfContained nodes are leaves regardless of role.
LEAF_ROLES = {ROLE_ACTION, ROLE_INPUT, ROLE_DISPLAY}

# Keyword cues for deriving a role from a component's id/label/keywords or a
# requirement's type/keywords. Scanned in Action > Input > Container precedence.
ROLE_KEYWORDS = {
    ROLE_ACTION: [
        "button", "submit", "link", "cta", "action", "trigger", "menu-item",
    ],
    ROLE_INPUT: [
        "input", "field", "select", "checkbox", "radio", "textarea", "picker",
        "search", "toggle", "switch", "slider", "form-control", "dropdown",
    ],
    ROLE_CONTAINER: [
        "container", "layout", "grid", "stack", "section", "card", "panel",
        "wrapper", "list", "table", "group", "row", "column", "form", "nav",
    ],
}

# Atomic-Design levels that are inherently compositional (default to Container).
_COMPOSITE_LEVELS = {"Organism", "Template", "Page"}

# Min cosine (all-MiniLM-L6-v2) for the semantic blueprint fallback to accept a match.
# Above it: a loosely-named anchor ('Registration' ~ 'Signup Form') resolves the right start
# node; below it a genuinely novel screen ('kanban board') stays unresolved (no false scaffold).
# Tunable via OGEN_BLUEPRINT_EMBED_THRESHOLD; default chosen on the 30-scenario sweep.
_BLUEPRINT_EMBED_THRESHOLD = float(os.getenv("OGEN_BLUEPRINT_EMBED_THRESHOLD", "0.30"))

# --- Constraint-compliant data binding (symbolic, authoritative) ---
# Field types a filter control can be bound to (id is display-only → table column, no filter).
_FILTERABLE_FIELD_TYPES = {"categorical", "numeric", "date", "boolean", "text"}
# Deterministic preference when several controls are type-compatible (tie-break before id sort).
_BINDING_CONTROL_PRIORITY = [
    "Select", "Range", "Datepicker", "Toggle", "Search",
    "MultiSelect", "Radio", "Checkbox", "Input",
]


_SCALAR_TYPES = {
    "string": "string",
    "number": "number",
    "integer": "integer",
    "int": "integer",
    "boolean": "boolean",
    "bool": "boolean",
    "object": "object",
    "array": "array",
}


def propschema_to_jsonschema(prop_schema: dict) -> dict:
    """Convert an Ogen propSchema into a real Draft7 JSON Schema.

    Ogen stores propSchema as ``{propName: {type, enum, default, description}}``,
    which is NOT a JSON Schema — fed directly to Draft7 its top-level keys are
    unknown keywords and get ignored, so prop types/enums are never enforced.
    This wraps it as ``{"type": "object", "properties": {...}}`` so declared
    props are actually validated (type + enum).

    Idempotent: if ``prop_schema`` already looks like a JSON Schema (object
    ``type`` and/or a ``properties`` dict) it is returned unchanged.
    ``additionalProperties`` is left open on purpose — the generation prompt
    legitimately sets cross-cutting style/a11y props (variant, ariaLabel, …)
    that are not declared per-component, so rejecting extras here would flag
    valid output. (Hallucinated-prop rejection needs a global allow-list — TODO.)
    """
    if not isinstance(prop_schema, dict):
        return {}
    # Already a JSON Schema → pass through unchanged.
    if isinstance(prop_schema.get("properties"), dict) or prop_schema.get("type") == "object":
        return prop_schema

    properties: dict = {}
    for name, spec in prop_schema.items():
        if not isinstance(spec, dict):
            continue
        prop: dict = {}
        raw_type = spec.get("type")
        if isinstance(raw_type, str):
            t = raw_type.strip()
            if t.endswith("[]"):
                prop["type"] = "array"
                base = t[:-2]
                if base in _SCALAR_TYPES:
                    prop["items"] = {"type": _SCALAR_TYPES[base]}
            elif t in _SCALAR_TYPES:
                prop["type"] = _SCALAR_TYPES[t]
            # unknown type → leave unconstrained
        if isinstance(spec.get("enum"), list) and spec["enum"]:
            prop["enum"] = spec["enum"]
        properties[name] = prop
    return {"type": "object", "properties": properties}


class OgenEngine:
    def __init__(
        self,
        openai_api_key: str,
        persistence_dir: str = "./ogen_data",
        openai_base_url: str | None = None,
        temperature: float | None = None,
        seed: int | None = None,
        reasoning_model: str | None = None,
        reasoning_api_key: str | None = None,
        reasoning_base_url: str | None = None,
    ):
        self.client = openai.OpenAI(api_key=openai_api_key, base_url=openai_base_url)
        self.model = os.getenv("OGEN_MODEL", "gpt-5")
        # 2-model split: a separate (typically larger) model for the REASONING stages
        # (requirement analysis / anchor selection / agentic pruning) while self.model keeps
        # the on-device FILL stage. Structure stays ontology-guaranteed; only the request
        # *understanding* gets the bigger model. Configured explicitly or via OGEN_REASONING_*;
        # absent → reuse self.client/self.model (single-model behaviour unchanged).
        _r_model = reasoning_model or os.getenv("OGEN_REASONING_MODEL")
        self.has_reasoning_model = bool(_r_model)
        if self.has_reasoning_model:
            _r_key = reasoning_api_key or os.getenv("OGEN_REASONING_API_KEY") or openai_api_key
            _r_base = reasoning_base_url or os.getenv("OGEN_REASONING_BASE_URL") or openai_base_url
            self.reasoning_client = openai.OpenAI(api_key=_r_key, base_url=_r_base)
            self.reasoning_model = _r_model
            print(f"🧠 Reasoning model (analyze/anchor/prune): {self.reasoning_model}")
        else:
            self.reasoning_client = self.client
            self.reasoning_model = self.model
        # Sampling config, applied uniformly to every engine LLM call via _complete so
        # C1 generation is symmetric with the baseline and reproducible across runs.
        self.temperature = (
            temperature if temperature is not None
            else float(os.getenv("OGEN_TEMPERATURE", "0.7"))
        )
        _env_seed = os.getenv("OGEN_SEED")
        self.seed = seed if seed is not None else (int(_env_seed) if _env_seed else None)
        # Bound each LLM call so a single hung/runaway generation can't monopolise the
        # backend (observed: one stuck request pegged the GPU for 25+ min). On timeout the
        # OpenAI client raises → caught upstream → that attempt fails and we retry/Fallback.
        self.request_timeout = float(os.getenv("OGEN_REQUEST_TIMEOUT", "120"))
        # Cap output length so a degenerate loop can't generate indefinitely.
        self.max_tokens = int(os.getenv("OGEN_MAX_TOKENS", "3072"))
        # On-device backends (oMLX/MLX, some llama.cpp builds) may reject the OpenAI
        # extensions `response_format=json_object` and `seed`. Start enabled; if a call
        # 400s on them, _complete strips them and latches the flag off for the rest of the
        # run (the pipeline already tolerates malformed JSON → retry → Fallback). Force off
        # ahead of time with OGEN_JSON_MODE=0 / OGEN_USE_SEED=0.
        self.json_mode = os.getenv("OGEN_JSON_MODE", "1") != "0"
        self.use_seed = os.getenv("OGEN_USE_SEED", "1") != "0"
        # Fill-step latency controls. A small on-device model rambles to max_tokens on every
        # fill attempt (finish_reason=length) and repair retries don't converge, so the fill
        # dominates wall time. A UI tree needs far fewer tokens than the global cap → use a
        # tighter fill budget, and stop the repair loop early when errors stop improving.
        self.fill_max_tokens = int(os.getenv("OGEN_FILL_MAX_TOKENS", "1536"))
        self.fill_max_attempts = int(os.getenv("OGEN_FILL_MAX_ATTEMPTS", "3"))
        # Grammar-constrained fill: send the closed-world tree schema as response_format
        # json_schema so a backend with structured-output support (oMLX/xgrammar, vLLM)
        # forces `type` ∈ allowed-ids and well-formed JSON at the decoder — the closed-world
        # membership guarantee realised during generation, not by post-hoc coercion. Off by
        # default (needs a json_schema-capable backend); enable with OGEN_CONSTRAINED_FILL=1.
        self.constrained_fill = os.getenv("OGEN_CONSTRAINED_FILL", "0") == "1"
        # Hybrid-reasoning models (Qwen3) think by default; thinking + json_schema is a
        # known-broken combo (the reasoning channel eats the token budget and the grammar
        # is not applied to it). vLLM-compatible servers (oMLX) accept
        # chat_template_kwargs.enable_thinking=false to turn it off per request.
        self.disable_thinking = os.getenv("OGEN_DISABLE_THINKING", "0") == "1"
        # Independent capability latch for the reasoning backend (a 400 on one backend must
        # not disable caps on the other). Big servers (vLLM) support json; Qwen3 needs
        # thinking off for clean JSON — default on for the reasoning model.
        self.reasoning_json_mode = self.json_mode
        self.reasoning_disable_thinking = os.getenv("OGEN_REASONING_DISABLE_THINKING", "1") == "1"
        # Group-sibling expansion (retrieval-recall lever): admit the ogen:inCategory
        # siblings of every retrieved candidate into the candidate set, widening the
        # closed-world allowed-set structurally (related components only) instead of
        # blindly raising per_seed_k. Off by default; enable with OGEN_GROUP_EXPANSION=1.
        self.group_expansion = os.getenv("OGEN_GROUP_EXPANSION", "0") == "1"
        self.persistence_dir = Path(persistence_dir)
        self.persistence_dir.mkdir(exist_ok=True)

        self._store_lock = None

        # Try to load existing graph from disk (dataset formats)
        graph_file_trig = self.persistence_dir / "user_graph.trig"
        graph_file_legacy_ttl = self.persistence_dir / "user_graph.ttl"

        self.store = Store()
        self.user_data_loaded = False

        # Load persisted user graph (preferred: TriG). Fallback: legacy Turtle if present.
        if graph_file_trig.exists() and graph_file_trig.stat().st_size > 0:
            try:
                with open(graph_file_trig, "rb") as f:
                    self.store.load(f, RdfFormat.TRIG, base_iri="http://myapp.com/ui/")
                print("✅ Loaded persisted graph from disk (TriG)")
                self.user_data_loaded = True
            except Exception as e:
                print(f"⚠️ Failed to load persisted TriG graph, ignoring: {e}")
                self.store = Store()
                self.user_data_loaded = False
        elif (
            graph_file_legacy_ttl.exists() and graph_file_legacy_ttl.stat().st_size > 0
        ):
            try:
                with open(graph_file_legacy_ttl, "rb") as f:
                    self.store.load(f, "text/turtle", base_iri="http://myapp.com/ui/")
                print("✅ Loaded persisted graph from disk (legacy Turtle)")
                self.user_data_loaded = True
            except Exception as e:
                print(f"⚠️ Failed to load legacy Turtle graph, ignoring: {e}")
                self.store = Store()
                self.user_data_loaded = False

        # Ontology file path (inside package)
        current_dir = Path(__file__).parent
        ontology_path = current_dir / "ogen-core.ttl"

        try:
            with open(ontology_path, "rb") as f:
                # pyoxigraph's load loads into the default graph by default
                # To use Named Graphs, use FROM clause in queries
                self.store.load(f, "text/turtle", base_iri="http://ogen.ai/ontology/")
            print("✅ Ontology Loaded from package!")
        except FileNotFoundError:
            print(f"❌ Error: {ontology_path} not found")
            raise

        self.embedder = SentenceTransformer("all-MiniLM-L6-v2")
        self.nodes = []
        self.node_embeddings = []

        self._build_index()

        # Initialize lock lazily (avoid importing asyncio in all contexts)
        try:
            import threading

            self._store_lock = threading.Lock()
        except Exception:
            self._store_lock = None

    def _build_index(self):
        """Embed UI component nodes for anchor search.

        Only nodes typed as ex:UIElement (or a subclass: Atom/Molecule/Organism/
        Template/Action/Container) are indexed. This deliberately excludes the
        ontology's own property/class definitions, which also carry rdfs:label
        but are schema vocabulary, not selectable components.
        """

        query = """
    PREFIX ex: <http://ogen.ai/ontology/>
    PREFIX rdfs: <http://www.w3.org/2000/01/rdf-schema#>

    SELECT DISTINCT ?s ?label ?comment ?keywords WHERE {
      ?s rdfs:label ?label .
      ?s a/rdfs:subClassOf* ex:UIElement .
      OPTIONAL { ?s rdfs:comment ?comment }
      OPTIONAL { ?s ex:keywords ?keywords }
    }
    """

        # Reset existing index
        self.nodes = []

        results = self.store.query(query)

        for binding in results:
            uri = binding["s"].value
            label = binding["label"].value
            search_text = f"{label}"
            if "keywords" in binding:
                search_text += f" {binding['keywords'].value}"
            if "comment" in binding:
                search_text += f" {binding['comment'].value}"

            self.nodes.append({"uri": uri, "label": label, "search_text": search_text})

        if self.nodes:
            # Embed the full search_text (label + keywords + comment), not just the
            # bare label — the richer text gives the anchor retrieval more semantic
            # signal to match a query against.
            search_texts = [n["search_text"] for n in self.nodes]
            self.node_embeddings = self.embedder.encode(search_texts)
            print(f"📊 Index rebuilt: {len(self.nodes)} nodes")

    def get_subgraph_context(
        self,
        anchor_uri: str,
        user_query: str = "",
        requirement_analysis: dict | None = None,
        max_depth: int = 2,
    ):
        """
        [Graph Traversal Step]
        Dynamically traverse Subgraph Context using BFS/DFS.
        Removes hardcoded properties (Layout_intents) and retrieves all properties from the knowledge graph.

        [Agentic Pruning]
        When user_query and requirement_analysis are provided,
        prunes irrelevant child nodes via LLM.
        """
        visited = set()
        queue = deque([(anchor_uri, 0)])  # (uri, depth)
        subgraph = {}

        # Pruning Threshold: LLM intervenes only when children exceed this count (saves tokens)
        pruning_threshold = 3

        while queue:
            current_uri, depth = queue.popleft()  # BFS

            if current_uri in visited:
                continue
            visited.add(current_uri)

            # Retrieve node basic information
            node_info = self._get_node_properties(current_uri)
            subgraph[current_uri] = node_info

            # Pruning & Depth Limit
            if depth >= max_depth:
                continue

            # Self-contained units render themselves; do not expand their hasPart.
            sc = node_info.get("selfContained")
            if sc is True or (isinstance(sc, str) and sc.lower() == "true"):
                continue

            # Traverse child nodes (e.g., hasPart relations)
            # Retrieve all children
            children = self._get_children(current_uri)

            # [Agentic Pruning Implementation]
            # Perform LLM filtering when depth is 0 (i.e., direct children of anchor) or when there are too many children
            if (
                user_query
                and children
                and (len(children) >= pruning_threshold or depth == 0)
            ):
                print(
                    f"🤖 Agentic Pruning triggered for {current_uri} ({len(children)} children)"
                )
                filtered_children = self._agentic_filter_children(
                    current_uri, children, user_query, requirement_analysis
                )
                print(f"✂️ Pruned: {len(children)} -> {len(filtered_children)} nodes")
                children = filtered_children
            for child_uri in children:
                if child_uri not in visited:
                    queue.append((child_uri, depth + 1))

        # Format results (convert to list)
        return list(subgraph.values())

    def _agentic_filter_children(
        self,
        parent_uri: str,
        children_uris: list,
        user_query: str,
        requirement_analysis: dict | None,
    ) -> list:
        """
        [Agentic Pruning Core]
        Shows the list of child nodes to LLM and selects only those matching user intent.
        """
        if not children_uris:
            return []

        # Pre-fetch label information for child nodes (LLM may struggle to judge from URIs alone)
        candidates = []
        for uri in children_uris:
            props = self._get_node_properties(uri)
            candidates.append(
                {
                    "uri": uri,
                    "label": props.get("label", uri.split("/")[-1]),
                    "description": props.get("comment", ""),
                }
            )

        analysis_context = ""
        if requirement_analysis:
            analysis_context = f"""
    User Intent: {requirement_analysis.get("user_intent", "N/A")}
    Required Features: {json.dumps(requirement_analysis.get("required_features", []), ensure_ascii=False)}
    """

        system_prompt = """
    You are a Knowledge Graph Pruning Agent.
    Your task is to filter a list of child components and keep ONLY those that are relevant to the user's request.

    [Rules]
    1. Select components that are necessary to fulfill the user's intent.
    2. If a component is a container or structural element (like 'Wrapper', 'Section'), keep it to maintain layout.
    3. Remove components that are clearly irrelevant (e.g., 'MarketingBanner' when user asks for 'Settings').
    4. Return the list of selected URIs in JSON format.

    Output Schema: {"selected_uris": ["uri1", "uri2"]}
    """

        user_prompt = f"""
    User Query: "{user_query}"
    {analysis_context}

    Parent Component: {parent_uri}

    Candidates (Children):
    {json.dumps(candidates, ensure_ascii=False, indent=2)}

    Select relevant children URIs.
    """

        try:
            response = self._complete(system_prompt, user_prompt, reasoning=True)

            result = _loads_lenient(response.choices[0].message.content)
            selected = result.get("selected_uris", [])

            # Filter to only URIs that actually exist in the input (sanity check)
            valid_selected = [uri for uri in selected if uri in children_uris]

            # If LLM selected nothing, it could mean overly aggressive pruning.
            # Options: return original list (conservative) or empty list (aggressive).
            # Here we assume LLM judged nothing as essential, so empty list is valid,
            # but as a fallback at least 1 item might be kept for safety.
            # For now, return as-is.
            return valid_selected

        except Exception as e:
            print(f"⚠️ Agentic pruning failed: {e}. Returning all children.")
            return children_uris

    def _get_node_properties(self, uri: str) -> dict:
        """Dynamically retrieve all properties of a single node (no hardcoding)"""
        sparql_ref = f"<{uri}>" if not uri.startswith("<") else uri

        query = f"""
        SELECT ?p ?o WHERE {{
            {sparql_ref} ?p ?o .
        }}
        """
        results = self.store.query(query)
        # Provide a stable component id for UI compilation.
        # This should match the frontend registry key (e.g., "LoginCard").
        raw_uri = uri[1:-1] if uri.startswith("<") and uri.endswith(">") else uri
        component_id = raw_uri.split("#")[-1].split("/")[-1]
        properties = {"uri": uri, "id": component_id}

        for binding in results:
            p_val = binding["p"].value
            o_val = binding["o"].value

            # Extract property name (last part of URI)
            prop_name = p_val.split("/")[-1].split("#")[-1]

            # Attempt JSON parsing (for complex data like Schema or Rules)
            try:
                parsed_value = json.loads(o_val)
            except:
                parsed_value = o_val

            properties[prop_name] = parsed_value

        return properties

    def _get_children(self, parent_uri: str) -> list:
        """Retrieve child node URIs (hasPart, etc.)"""
        sparql_ref = f"<{parent_uri}>" if not parent_uri.startswith("<") else parent_uri

        query = f"""
        PREFIX ex: <http://ogen.ai/ontology/>
        SELECT ?child WHERE {{
            {sparql_ref} ex:hasPart ?child .
        }}
        """
        results = self.store.query(query)
        return [binding["child"].value for binding in results]

    @staticmethod
    def _truthy(value) -> bool:
        """Normalise an RDF-or-python boolean (True / "true") to a bool."""
        return value is True or (isinstance(value, str) and value.strip().lower() == "true")

    @staticmethod
    def _frag(value) -> str:
        """Last path/fragment segment of a URI-ish string (ex:ActionRole -> ActionRole)."""
        return str(value).split("#")[-1].split("/")[-1]

    def _derive_role(self, node_info: dict) -> str:
        """Infer a node's UI structural role (Container / Action / Input / Display).

        Source priority so the later TTL migration ("source B") is purely additive:
        1. an explicit ogen:uiRole, 2. selfContained -> leaf, 3. keyword scan over
        id/label/keywords (Action > Input > Container), 4. composite level -> Container,
        5. default Display. Pure / deterministic (no network)."""
        if not isinstance(node_info, dict):
            return ROLE_DISPLAY

        # 1. explicit uiRole wins (e.g. ex:ActionRole) — forward-compat for source B.
        raw = node_info.get("uiRole")
        if raw:
            frag = self._frag(raw)
            for role in (ROLE_CONTAINER, ROLE_ACTION, ROLE_INPUT, ROLE_DISPLAY):
                if frag.startswith(role):
                    return role

        # 2. self-contained units are placed whole — treat as a leaf.
        if self._truthy(node_info.get("selfContained")):
            return ROLE_DISPLAY

        # 2.5 authored hasPart => structural container. A component that declares
        # child parts holds children regardless of its Atomic-Design level or a
        # leaf-leaning keyword (e.g. "dropdown"); the engine fills those children.
        if node_info.get("hasPart"):
            return ROLE_CONTAINER

        # 3. keyword cues over id/label/keywords.
        hay = " ".join(
            str(node_info.get(k, "")) for k in ("id", "label", "keywords")
        ).lower()
        for role in (ROLE_ACTION, ROLE_INPUT, ROLE_CONTAINER):
            if any(kw in hay for kw in ROLE_KEYWORDS[role]):
                return role

        # 4. composite Atomic-Design levels (and the Container primitive) hold children.
        category = self._frag(node_info.get("type", ""))
        if category in _COMPOSITE_LEVELS or category == ROLE_CONTAINER:
            return ROLE_CONTAINER

        # 5. default: a presentational leaf.
        return ROLE_DISPLAY

    def _role_kind_for_requirement(self, req: dict) -> str:
        """Map an analyze_requirement component {type, keywords} to a target role."""
        if not isinstance(req, dict):
            return ROLE_DISPLAY
        hay = (
            str(req.get("type", ""))
            + " "
            + " ".join(map(str, req.get("keywords", []) or []))
        ).lower()
        for role in (ROLE_ACTION, ROLE_INPUT, ROLE_CONTAINER):
            if any(kw in hay for kw in ROLE_KEYWORDS[role]):
                return role
        return ROLE_DISPLAY

    def analyze_requirement(self, user_query: str) -> dict:
        """
        [Requirement Analysis Step]
        Analyze user request to identify required UI components and features

        Returns:
            dict: {
                "required_components": [{"type": str, "purpose": str, "keywords": [str]}],
                "user_intent": str,
                "suggested_anchor": str or None,
                "required_features": [str]
            }
        """

        system_prompt = """
    You are a UI requirement analyzer. Your job is to analyze user requests and determine what UI components and features are needed.
    
    Analyze the user's request and extract:
    1. What UI components are needed (e.g., login form, search bar, button)
    2. The user's intent (what they want to accomplish)
    3. Suggested component names that might match the Knowledge Graph
    4. Required features (validation, accessibility, etc.)
    
    IMPORTANT: You must return the result in pure JSON format.
    Output Schema: {
        "required_components": [{"type": "string", "purpose": "string", "keywords": ["string"]}],
        "user_intent": "string",
        "suggested_anchor": "string or null",
        "required_features": ["string"]
    }
    """

        user_prompt = f"""
    User Query: "{user_query}"
    
    Analyze this request and determine:
    1. What UI components are needed to fulfill this request
    2. The user's intent
    3. A suggested component name that might exist in the Knowledge Graph (e.g., "LoginCard", "SearchBar")
    4. Required features (e.g., "email validation", "password strength", "accessibility")
    
    Return the analysis in JSON format.
    """

        response = self._complete(system_prompt, user_prompt, reasoning=True)

        analysis = _normalize_requirement_analysis(_loads_lenient(response.choices[0].message.content))
        print(
            f"📋 Requirement Analysis: {json.dumps(analysis, ensure_ascii=False, indent=2)}"
        )

        return analysis

    def find_anchor_node_with_llm(
        self, user_query: str, requirement_analysis: dict | None = None, top_k: int = 5
    ):
        """
        [Agentic Selection Step]
        1. Narrow candidates via Vector Search (Pre-filtering)
        2. LLM selects the most suitable anchor from candidates based on user intent (Reasoning)

        Args:
            user_query: User request
            requirement_analysis: Result of analyze_requirement (optional, enables more accurate search)
            top_k: Number of candidates to search
        """
        if not self.nodes:
            return None

        # If requirement analysis result exists, use suggested_anchor as keyword
        search_query = user_query
        if requirement_analysis and requirement_analysis.get("suggested_anchor"):
            search_query = f"{user_query} {requirement_analysis['suggested_anchor']}"
            # Also add keywords from required_components
            for comp in requirement_analysis.get("required_components", []):
                if comp.get("keywords"):
                    search_query += " " + " ".join(comp["keywords"])

        query_vec = self.embedder.encode([search_query])
        similarities = cosine_similarity(query_vec, self.node_embeddings)[0]

        top_k_indices = np.argsort(similarities)[::-1][:top_k]

        candidates = []
        for idx in top_k_indices:
            node = self.nodes[idx]
            score = similarities[idx]
            candidates.append(
                {"uri": node["uri"], "label": node["label"], "score": float(score)}
            )

        print(f"🕵️ Candidates found: {[c['label'] for c in candidates]}")

        # Include requirement analysis result in prompt
        analysis_context = ""
        if requirement_analysis:
            analysis_context = f"""
            [Requirement Analysis]
            User Intent: {requirement_analysis.get("user_intent", "N/A")}
            Required Components: {json.dumps(requirement_analysis.get("required_components", []), ensure_ascii=False)}
            Suggested Anchor: {requirement_analysis.get("suggested_anchor", "N/A")}
            """

        system_prompt = """
            You are a semantic router for a UI Knowledge Graph.
            Select the most appropriate 'Target Component' URI from the candidates based on the user's intent.
            If none of the candidates are suitable, return null.
            
            IMPORTANT: You must return the result in pure JSON format.
            Output Schema: {"selected_uri": "string" or null, "reason": "string"}
            """

        user_prompt = f"""
            User Query: "{user_query}"
            {analysis_context}
            Candidates:
            {json.dumps(candidates, ensure_ascii=False, indent=2)}
            
            Select the best anchor node and return JSON.
            """

        response = self._complete(system_prompt, user_prompt, reasoning=True)

        decision = _loads_lenient(response.choices[0].message.content)

        selected_uri = decision.get("selected_uri")
        print(f"🎯 LLM Selected: {selected_uri} (Reason: {decision.get('reason')})")

        return selected_uri

    # -----------------------------------------------------------------------
    # Phase 2b — neuro-symbolic composition planning
    #
    #   multi_seed_retrieve   (neural)   propose candidates per requirement
    #   derive_composition_plan (symbolic) typed assembly -> slot skeleton
    #   _fill_plan_with_llm   (neural)    fill slots within the derived space
    #
    # Single-anchor retrieval (find_anchor_node_with_llm) becomes the blueprint
    # head-start special case rather than the only path.
    # -----------------------------------------------------------------------

    def multi_seed_retrieve(
        self, requirement_analysis: dict, per_seed_k: int = 8
    ) -> list:
        """Neural proposer: for each required component, embed ``type + keywords`` and
        take the top-k catalog nodes by cosine similarity, then UNION across all
        requirements. Each survivor is annotated with its derived role / selfContained /
        level so the symbolic planner can type-assemble. Generalises the single-anchor
        retrieval (find_anchor_node_with_llm) to many seeds so the long tail — components
        outside any one anchor's authored hasPart — becomes reachable.

        Returns a list of candidate dicts sorted by score (desc):
            {uri, id, label, role, selfContained, level, score, seed_for, propSchema}
        """
        if self.node_embeddings is None or len(self.nodes) == 0:
            return []

        reqs = (requirement_analysis or {}).get("required_components") or []
        # Always retrieve for at least the raw intent so a vague request still yields candidates.
        if not reqs:
            intent = (requirement_analysis or {}).get("user_intent") or ""
            reqs = [{"type": intent, "keywords": []}] if intent.strip() else []
        if not reqs:
            return []

        merged: dict = {}  # uri -> candidate dict
        for req in reqs:
            if not isinstance(req, dict):
                continue
            text = (
                str(req.get("type", ""))
                + " "
                + " ".join(map(str, req.get("keywords", []) or []))
            ).strip()
            if not text:
                continue
            qvec = self.embedder.encode([text])
            sims = cosine_similarity(qvec, self.node_embeddings)[0]
            for idx in np.argsort(sims)[::-1][:per_seed_k]:
                node = self.nodes[idx]
                uri = node["uri"]
                score = float(sims[idx])
                entry = merged.get(uri)
                if entry is None:
                    props = self._get_node_properties(uri)
                    entry = {
                        "uri": uri,
                        "id": props.get("id"),
                        "label": props.get("label", node["label"]),
                        "role": self._derive_role(props),
                        "selfContained": self._truthy(props.get("selfContained")),
                        "level": self._frag(props.get("type", "")),
                        "score": score,
                        "seed_for": [],
                        # Kept (heavy fields dropped) so the fill step can validate props.
                        "propSchema": props.get("propSchema"),
                    }
                    merged[uri] = entry
                else:
                    entry["score"] = max(entry["score"], score)
                req_type = str(req.get("type", "")).strip()
                if req_type and req_type not in entry["seed_for"]:
                    entry["seed_for"].append(req_type)

        if self.group_expansion and merged:
            self._expand_group_siblings(merged)

        candidates = sorted(merged.values(), key=lambda c: c["score"], reverse=True)
        print(
            f"🔎 Multi-seed retrieval: {len(candidates)} candidate(s) across "
            f"{len(reqs)} requirement(s)"
        )
        return candidates

    # Expansion entries score below their puller so expansion widens recall without
    # reordering the embedding ranking.
    _GROUP_EXPANSION_DISCOUNT = 0.5

    def _group_index(self) -> tuple:
        """uri -> group and group -> [uri] maps from ogen:inCategory triples."""
        query = """
        PREFIX ogen: <http://ogen.ai/ontology/>
        SELECT ?s ?g WHERE { ?s ogen:inCategory ?g }
        """
        group_of: dict = {}
        members: dict = {}
        for binding in self.store.query(query):
            uri, group = binding["s"].value, binding["g"].value
            group_of[uri] = group
            members.setdefault(group, []).append(uri)
        return group_of, members

    def _expand_group_siblings(self, merged: dict) -> None:
        """Admit every ogen:inCategory sibling of each retrieved candidate (in place).

        Siblings inherit the puller's ``seed_for`` (so composition-plan slots accept
        them) at a discounted score, and are marked ``group_expanded`` for provenance.
        Candidates without a group neither expand nor get expanded."""
        group_of, members = self._group_index()
        for uri, entry in list(merged.items()):
            group = group_of.get(uri)
            if not group:
                continue
            for sib_uri in members.get(group, []):
                if sib_uri in merged:
                    continue
                props = self._get_node_properties(sib_uri)
                merged[sib_uri] = {
                    "uri": sib_uri,
                    "id": props.get("id"),
                    "label": props.get("label", props.get("id")),
                    "role": self._derive_role(props),
                    "selfContained": self._truthy(props.get("selfContained")),
                    "level": self._frag(props.get("type", "")),
                    "score": entry["score"] * self._GROUP_EXPANSION_DISCOUNT,
                    "seed_for": list(entry["seed_for"]),
                    "propSchema": props.get("propSchema"),
                    "group_expanded": True,
                }

    @staticmethod
    def _norm(s) -> str:
        """Normalise a name for matching: lowercase, drop all non-alphanumerics
        ('Product Detail' / 'product-detail' / 'ProductDetail' all collapse equal)."""
        return "".join(ch for ch in str(s).lower() if ch.isalnum())

    def _resolve_blueprint(self, suggested_anchor, intent: str | None = None) -> str | None:
        """Deterministically (no LLM) resolve a suggested anchor name to a composite
        *blueprint* URI: an Organism/Template/Page node that is NOT selfContained and
        has authored hasPart children. Used as a head-start skeleton — the only place
        single-anchor traversal survives.

        Two stages, both gated to composite-level blueprints with hasPart so a leaf/molecule
        name collision can't masquerade as one:
        1. STRING match (precise): normalized exact > prefix ('ProductDetailPage' ->
           'ProductDetail') > containment ('Dashboard' -> 'AdminDashboard'). Ties break to
           the longest (most specific) candidate name.
        2. EMBEDDING fallback (semantic): when string matching finds nothing, pick the
           nearest blueprint by meaning so a weak model's loose naming ('Registration' for
           'Signup Form') still resolves the right start node. Reuses the same node_embeddings
           the retrieval stage uses; gated by a cosine threshold so a genuinely novel screen
           ('kanban board') stays unresolved (closed-world: no false scaffold)."""
        target = self._norm(suggested_anchor)
        best = None  # (score, specificity, uri); higher wins
        # Embedding-fallback candidates: only LAYOUT-bearing screens (the scaffold targets) —
        # the semantic stage answers "which screen archetype is this?", so a non-screen
        # composite (Navbar) can't win it; a novel screen with no close archetype stays None.
        bp_rows: list = []  # (index into self.nodes, uri) for layout-bearing blueprints
        for i, node in enumerate(self.nodes):
            props = self._get_node_properties(node["uri"])
            category = self._frag(props.get("type", ""))
            if category not in _COMPOSITE_LEVELS or self._truthy(
                props.get("selfContained")
            ):
                continue
            if not self._get_children(node["uri"]):
                continue
            if isinstance(props.get("layout"), dict):
                bp_rows.append((i, node["uri"]))
            if len(target) < 3:
                continue
            for name in (self._frag(node["uri"]), node.get("label", "")):
                cand = self._norm(name)
                if not cand:
                    continue
                if cand == target:
                    score = 3
                elif (
                    len(cand) >= 4
                    and len(target) >= 4
                    and (target.startswith(cand) or cand.startswith(target))
                ):
                    score = 2  # 'productdetailpage' vs 'productdetail'
                elif (
                    min(len(cand), len(target)) >= 5
                    and (target in cand or cand in target)
                ):
                    # Containment (suffix/infix): a weak LLM abbreviates the anchor —
                    # 'Dashboard' for 'AdminDashboard', 'Explorer' for 'DataExplorer' — which
                    # prefix matching misses. Gated to >=5 chars so 'tab'/'nav' can't false-hit.
                    score = 1
                else:
                    continue
                key = (score, len(cand), node["uri"])
                if best is None or key > best:
                    best = key
        if best:
            return best[2]

        # Stage 2 — semantic fallback (no string match found).
        query = " ".join(x for x in (str(suggested_anchor or ""), str(intent or "")) if x).strip()
        if bp_rows and query and self.node_embeddings is not None and len(self.nodes):
            import numpy as _np
            qvec = self.embedder.encode([query])
            rows = [i for i, _ in bp_rows]
            sims = cosine_similarity(qvec, _np.asarray(self.node_embeddings)[rows])[0]
            j = int(sims.argmax())
            if sims[j] >= _BLUEPRINT_EMBED_THRESHOLD:
                return bp_rows[j][1]
        return None

    def derive_composition_plan(
        self, requirement_analysis: dict, candidates: list
    ) -> dict:
        """Symbolic, deterministic (LLM-free) typed assembly — the reasoning core.

        Produces a *composition skeleton*: a tree of slots, each
            {role, candidate_ids, fixed_type, optional, selfContained, children}
        Enforces the hardcoded containment law (only Container-role slots hold children;
        leaf-role and selfContained slots are leaves). If ``suggested_anchor`` resolves to
        a composite blueprint, its authored hasPart is expanded as a head-start and any
        still-uncovered requirements are appended as optional slots; otherwise a generic
        Container root is allocated one slot per requirement. Pure / no network."""
        candidates = candidates or []
        reqs = (requirement_analysis or {}).get("required_components") or []
        suggested = (requirement_analysis or {}).get("suggested_anchor")
        intent = (requirement_analysis or {}).get("user_intent")

        blueprint_uri = self._resolve_blueprint(suggested, intent=intent)
        covered: set = set()
        root_children: list = []

        if blueprint_uri:
            bp_id = self._frag(blueprint_uri)
            bp_info = self._get_node_properties(blueprint_uri)
            layout = bp_info.get("layout")
            if isinstance(layout, dict) and layout.get("type"):
                # Layout-aware blueprint: expand the authored layout tree (Stack/Grid/
                # Region + part refs) into the skeleton DETERMINISTICALLY. Arrangement
                # comes from the ontology; the LLM only fills the part slots.
                id_to_uri = {self._frag(n["uri"]): n["uri"] for n in self.nodes}
                seen_parts: list = []
                root_children.append(self._layout_to_slot(layout, id_to_uri, seen_parts))
                for req in reqs:
                    rt = str(req.get("type", "")).strip().lower()
                    for cid in seen_parts:
                        if rt and (rt in cid.lower() or cid.lower() in rt):
                            covered.add(str(req.get("type", "")))
            else:
                for child_uri in self._get_children(blueprint_uri):
                    props = self._get_node_properties(child_uri)
                    cid = props.get("id")
                    root_children.append(
                        {
                            "role": self._derive_role(props),
                            "candidate_ids": [cid] if cid else [],
                            "fixed_type": cid,
                            "optional": False,
                            "selfContained": self._truthy(props.get("selfContained")),
                            "children": [],
                        }
                    )
                    # Mark requirements an authored child already satisfies (simple id match).
                    for req in reqs:
                        rt = str(req.get("type", "")).strip().lower()
                        if cid and rt and (rt in cid.lower() or cid.lower() in rt):
                            covered.add(str(req.get("type", "")))
            root = {
                "role": ROLE_CONTAINER,
                "candidate_ids": [bp_id],
                "fixed_type": bp_id,
                "optional": False,
                "selfContained": False,
                "children": root_children,
            }
        else:
            container_ids = [
                c["id"]
                for c in candidates
                if c.get("role") == ROLE_CONTAINER and c.get("id")
            ]
            root = {
                "role": ROLE_CONTAINER,
                # Container primitive is a registered renderable fallback root.
                "candidate_ids": container_ids + [ROLE_CONTAINER],
                "fixed_type": None,
                "optional": False,
                "selfContained": False,
                "children": root_children,
            }

        # Allocate one slot per still-uncovered required component.
        for req in reqs:
            rt = str(req.get("type", "")).strip()
            if not rt or rt in covered:
                continue
            slot_cands = sorted(
                (c for c in candidates if rt in c.get("seed_for", [])),
                key=lambda c: c["score"],
                reverse=True,
            )
            root["children"].append(
                {
                    "role": self._role_kind_for_requirement(req),
                    "candidate_ids": [c["id"] for c in slot_cands if c.get("id")],
                    "fixed_type": None,
                    # Extras beyond a blueprint are optional (LLM may omit).
                    "optional": bool(blueprint_uri),
                    "selfContained": any(c.get("selfContained") for c in slot_cands),
                    # Carry the requirement's semantic intent so the fill LLM knows WHAT the
                    # slot is for (not just a bare role+candidates) — without this the model
                    # picks a legal-but-wrong candidate (filter slot -> Checkbox not Select).
                    "purpose": (str(req.get("purpose") or "").strip() or None),
                    "intent_type": rt or None,
                    "children": [],
                }
            )

        self._enforce_leaf_rules(root)
        return {"root": root}

    def _enforce_leaf_rules(self, slot: dict):
        """Containment law: a leaf-role or selfContained slot carries no children."""
        if slot.get("selfContained") or slot.get("role") in LEAF_ROLES:
            slot["children"] = []
            return
        for child in slot.get("children", []) or []:
            self._enforce_leaf_rules(child)

    # ------------------------------------------------------------------
    # Layout-aware blueprints (ontology-guaranteed arrangement)
    # ------------------------------------------------------------------
    def _part_slot(self, cid: str, id_to_uri: dict, seen_parts: list,
                   optional: bool = False, children_tmpl: list | None = None,
                   purpose: str | None = None) -> dict:
        """A component slot for a layout/template part reference. Its children come from an
        explicit ``children_tmpl`` (authored in the enclosing template) if given, else from
        the component's OWN ``ogen:itemTemplate`` — so placing a composite (Sidebar, Table,
        Tabs) deterministically expands its repeated items (SidebarItem*N, rows*cols). A
        selfContained leaf never gets children. The neural step only fills each item's content.

        ``purpose`` is an authored content hint (e.g. "table column header") propagated to the
        fill prompt so a small model writes coherent values without any structural decision."""
        uri = id_to_uri.get(cid)
        props = self._get_node_properties(uri) if uri else {"id": cid}
        seen_parts.append(cid)
        slot = {
            "role": self._derive_role(props),
            "candidate_ids": [cid],
            "fixed_type": cid,
            "optional": optional,
            "selfContained": self._truthy(props.get("selfContained")),
            "children": [],
        }
        if purpose:
            slot["purpose"] = purpose
        if slot["selfContained"]:
            return slot
        tmpl_children = children_tmpl
        if tmpl_children is None:
            it = props.get("itemTemplate")
            if isinstance(it, dict):
                tmpl_children = it.get("children")
        if tmpl_children:
            slot["role"] = ROLE_CONTAINER  # has authored items -> may hold children
            for c in tmpl_children:
                slot["children"].extend(self._expand_template_child(c, id_to_uri, seen_parts))
        return slot

    def _expand_template_child(self, c, id_to_uri: dict, seen_parts: list) -> list:
        """Expand one layout/itemTemplate child node into a list of skeleton slots:
        a part id string, a {part, repeat:[min,max], optional, children} item (each repeated
        instance carrying its nested children template), or a nested {type, props, children}
        layout container."""
        if isinstance(c, str):
            return [self._part_slot(c, id_to_uri, seen_parts)]
        if isinstance(c, dict) and c.get("part"):
            rep = c.get("repeat") or [1, 1]
            mn, mx = int(rep[0]), int(rep[1] if len(rep) > 1 else rep[0])
            base_purpose = c.get("purpose")
            out = []
            for i in range(max(mx, 1)):
                # Index the authored purpose so repeated leaves are distinguishable (e.g.
                # "table column header 1..4"), letting the model align cells to columns.
                p = f"{base_purpose} {i + 1}" if base_purpose else None
                out.append(self._part_slot(
                    c["part"], id_to_uri, seen_parts,
                    optional=(i >= mn) or bool(c.get("optional")),
                    children_tmpl=c.get("children"), purpose=p))
            return out
        if isinstance(c, dict) and c.get("type"):
            return [self._layout_to_slot(c, id_to_uri, seen_parts)]
        return []

    def _layout_to_slot(self, node: dict, id_to_uri: dict, seen_parts: list) -> dict:
        """Expand an authored layout node into a skeleton slot tree. Layout containers
        become fixed_type slots carrying ``fixed_props`` (the ontology's arrangement,
        stamped onto the generated tree after fill); children items are either nested
        layout nodes, a part id string, or {part, repeat:[min,max], optional, children}."""
        children: list = []
        for c in node.get("children") or []:
            children.extend(self._expand_template_child(c, id_to_uri, seen_parts))
        return {
            "role": ROLE_CONTAINER,
            "candidate_ids": [node["type"]],
            "fixed_type": node["type"],
            "fixed_props": dict(node.get("props") or {}),
            "optional": False,
            "selfContained": False,
            "children": children,
        }

    def _skeleton_has_layout(self, slot) -> bool:
        if not isinstance(slot, dict):
            return False
        if slot.get("fixed_props") is not None:
            return True
        return any(self._skeleton_has_layout(c) for c in slot.get("children") or [])

    def _scaffold_from_skeleton(self, slot: dict) -> dict | None:
        """Deterministically materialise a slot tree into a UI tree (no LLM): each slot
        becomes its fixed type (or best candidate) with the ontology's fixed_props;
        optional slots are dropped. The neural step then only fills leaf CONTENT props —
        arrangement, membership and completeness hold by construction."""
        t = slot.get("fixed_type") or next(iter(slot.get("candidate_ids") or []), None)
        if not t:
            return None
        kids = []
        for c in slot.get("children") or []:
            if c.get("optional"):
                continue
            built = self._scaffold_from_skeleton(c)
            if built:
                kids.append(built)
        node = {"type": t, "props": dict(slot.get("fixed_props") or {}), "children": kids}
        # Transient content hint for the fill prompt (stripped before the spec is returned).
        if slot.get("purpose"):
            node["_fill_purpose"] = slot["purpose"]
        return node

    def _fill_layout_scaffold(self, skeleton, requirement_analysis, components, mode):
        """Scaffold fill for layout-bearing blueprints: the engine BUILDS the tree from the
        skeleton (deterministic); one flat constrained LLM call fills the content props of
        leaves that declare a propSchema. A flat object schema compiles on every grammar
        backend (no nesting — nested prefixItems/minItems fail to compile in xgrammar's
        structural-tag mode and silently drop the whole grammar). LLM garbage degrades to
        default props — the tree itself can never be wrong."""
        scaffold = self._scaffold_from_skeleton(skeleton.get("root") or {})
        # The authored layout owns the screen title + frame (its own Heading + Region/Stack),
        # so tell the organism wrapper (FlowbiteSection) to drop its title/card chrome —
        # otherwise it renders a duplicate heading + double border around the layout.
        if isinstance(scaffold, dict):
            scaffold.setdefault("props", {})["hideChrome"] = True
        prop_schemas = {c.get("id"): c.get("propSchema") for c in components
                        if isinstance(c, dict) and c.get("id")}

        # Collect content slots: leaf nodes whose component declares CONTENT prop keys.
        # dsControlled props (presentation/structure the DS owns — e.g. Card padding,
        # Sidebar position) are hidden from the fill so the neural model can only write
        # content; a node with no content props is skipped entirely. Their DS defaults are
        # applied deterministically by the renderer (UIRenderer.applyDefaults).
        targets: list = []   # (key, node, content propSchema)
        counter: dict = {}

        def _content_props(ps: dict) -> dict:
            return {k: v for k, v in ps.items()
                    if not (isinstance(v, dict) and v.get("dsControlled"))}

        def collect(n):
            ps = _content_props(prop_schemas.get(n.get("type")) or {})
            if ps and not n.get("children"):
                i = counter.get(n["type"], 0) + 1
                counter[n["type"]] = i
                targets.append((f"{n['type']}_{i}", n, ps))
            for k in n.get("children") or []:
                collect(k)
        if scaffold:
            collect(scaffold)

        attempts = 0
        if targets:
            flat_props = {}
            for key, _n, ps in targets:
                slot_schema = _slot_props_schema({}, [key], {key: ps})
                flat_props[key] = slot_schema
            flat_schema = {"type": "object", "properties": flat_props,
                           "required": [k for k, _, _ in targets],
                           "additionalProperties": False}
            intent = (requirement_analysis or {}).get("user_intent") or ""
            sysp = ("You write the text content for a UI screen. Given the request, return "
                    "ONLY a JSON object with one entry per listed slot, each holding that "
                    "component's props (realistic, concise values).")
            def _slot_line(key, n, ps):
                hint = n.get("_fill_purpose")
                return (f"- {key}: {n['type']} (props: {list(ps)})"
                        + (f" — {hint}" if hint else ""))
            usrp = (f"Request: {intent}\n\nSlots (component instances needing content):\n"
                    + "\n".join(_slot_line(key, n, ps) for key, n, ps in targets)
                    + "\n\nReturn ONLY the JSON object keyed by slot name.")
            attempts = 1
            try:
                resp = self._complete(sysp, usrp, max_tokens=self.fill_max_tokens,
                                      json_schema=flat_schema if self.constrained_fill else None)
                filled = _loads_lenient(resp.choices[0].message.content)
                for key, n, _ps in targets:
                    v = filled.get(key)
                    if isinstance(v, dict):
                        # Keep only the content keys we exposed — a lenient backend may echo
                        # dsControlled/unknown keys that would clobber DS-owned presentation.
                        v = {k: val for k, val in v.items() if k in _ps}
                        n["props"] = {**v, **n["props"]}  # fixed_props still win
            except Exception as e:
                print(f"⚠️ scaffold content fill failed ({type(e).__name__}) — defaults kept")

        # Strip the transient fill hints so they never leak into the rendered spec.
        def _strip(n):
            if isinstance(n, dict):
                n.pop("_fill_purpose", None)
                for k in n.get("children") or []:
                    _strip(k)
        if scaffold:
            _strip(scaffold)

        return {
            "source_anchor": (skeleton.get("root") or {}).get("fixed_type"),
            "reasoning_mode": f"{mode}+layout_scaffold",
            "generated_spec": scaffold or {"type": FALLBACK_COMPONENT_ID,
                                           "props": {"requested": None}, "children": []},
            "requirement_analysis": requirement_analysis,
            "skeleton": skeleton,
            "allowed_ids": sorted({t for t in self._collect_skeleton_components(skeleton)[0]}),
            "validated": scaffold is not None,
            "degraded": scaffold is None,
            "fallback_count": 0 if scaffold else 1,
            "validation_attempts": attempts,
        }

    def _stamp_layout_props(self, node, slot):
        """Overwrite generated nodes' props with the ontology's ``fixed_props`` wherever a
        layout slot pins them — arrangement is guaranteed by construction regardless of
        what the LLM emitted. Children are paired to child slots positionally (greedy
        in-order), so e.g. the first Region in a row IS the sidebar."""
        if not isinstance(node, dict) or not isinstance(slot, dict):
            return
        if slot.get("fixed_props") and node.get("type") == slot.get("fixed_type"):
            node["props"] = {**(node.get("props") or {}), **slot["fixed_props"]}
        kids = [k for k in (node.get("children") or []) if isinstance(k, dict)]
        slots = list(slot.get("children") or [])
        si = 0
        for kid in kids:
            for j in range(si, len(slots)):
                s = slots[j]
                allowed = set(s.get("candidate_ids") or [])
                if s.get("fixed_type"):
                    allowed.add(s["fixed_type"])
                if kid.get("type") in allowed:
                    self._stamp_layout_props(kid, s)
                    si = j + 1
                    break

    # ------------------------------------------------------------------
    # Constraint-compliant data binding (symbolic, authoritative)
    # ------------------------------------------------------------------
    def _get_binding_controls(self) -> dict:
        """Read every control that declares a typed binding compatibility from the KG.

        Returns ``{control_id: {"compat": set[str], "deprecated": bool}}``. Uses the loaded
        graph directly, so authored ``ogen:compatibleFieldType`` / ``ogen:deprecated`` triples
        drive selection with no hardcoding — change a triple, the binder's choices change."""
        query = """
        PREFIX ogen: <http://ogen.ai/ontology/>
        SELECT ?s ?cft (GROUP_CONCAT(STR(?dep)) AS ?deps) WHERE {
            ?s ogen:compatibleFieldType ?cft .
            OPTIONAL { ?s ogen:deprecated ?dep }
        } GROUP BY ?s ?cft
        """
        controls: dict = {}
        for b in self.store.query(query):
            cid = b["s"].value.split("#")[-1].split("/")[-1]
            compat = {t.strip() for t in b["cft"].value.split(",") if t.strip()}
            deprecated = "true" in (b["deps"].value.lower() if b["deps"] else "")
            controls[cid] = {"compat": compat, "deprecated": deprecated}
        return controls

    def _select_control(self, candidates: list[str]) -> str:
        """Deterministically pick one control among type-compatible candidates."""
        for pref in _BINDING_CONTROL_PRIORITY:
            if pref in candidates:
                return pref
        return sorted(candidates)[0]

    def derive_binding_plan(self, data_schema: dict, policy_ctx: dict | None = None) -> dict:
        """Symbolically derive a constraint-valid dashboard for a data schema.

        For every field: a table column is emitted (if policy-allowed); every *filterable*
        field is bound to a type-compatible, non-deprecated control, chosen deterministically.
        Policy (``mask_pii`` on PII fields, ``role`` vs a field's ``requiresRole``) drops a
        field entirely. The binding is AUTHORITATIVE — the result is valid by construction
        (0 violations), no LLM in the guaranteed path. Returns ``{spec, audit, bound_fields}``.
        """
        policy_ctx = policy_ctx or {}
        role = policy_ctx.get("role")
        mask_pii = bool(policy_ctx.get("mask_pii", False))
        controls = self._get_binding_controls()

        audit: list[dict] = []
        filters: list[dict] = []
        columns: list[dict] = []
        for field, spec in data_schema.items():
            ftype = spec.get("type")
            # Policy-as-data: PII masking or role gating removes the field outright.
            if spec.get("pii") and mask_pii:
                audit.append({"field": field, "action": "dropped", "reason": "pii"})
                continue
            req_role = spec.get("requiresRole")
            if req_role and req_role != role:
                audit.append({"field": field, "action": "dropped", "reason": "role"})
                continue
            columns.append({"field": field})
            if ftype not in _FILTERABLE_FIELD_TYPES:
                audit.append({"field": field, "action": "column_only", "reason": ftype})
                continue
            cands = [cid for cid, info in controls.items()
                     if ftype in info["compat"] and not info["deprecated"]]
            if not cands:
                audit.append({"field": field, "action": "no_control", "reason": ftype})
                continue
            chosen = self._select_control(cands)
            # Wrap each control in a labeled Field so the rendered dashboard reads as
            # "<field>: <control>". The control node still carries props.field, so the
            # (recursive) binding scorer is unaffected.
            control = {"type": chosen, "props": {
                "field": field, "fieldType": ftype, "label": field}, "children": []}
            filters.append({"type": "Field", "props": {"label": field}, "children": [control]})
            audit.append({"field": field, "action": "bound", "control": chosen, "fieldType": ftype})

        spec = {"type": "DashboardPage", "props": {}, "children": [
            {"type": "FilterBar", "props": {}, "children": filters},
            {"type": "Table", "props": {"columns": columns}, "children": []},
        ]}
        return {"spec": spec, "audit": audit,
                "bound_fields": [f["children"][0]["props"]["field"] for f in filters]}

    # ------------------------------------------------------------------
    # Zero-UI: policy-as-data response-surface routing
    # ------------------------------------------------------------------
    def _get_action_policy(self) -> dict:
        """Read the declarative Zero-UI action registry from the KG (policy-as-data).

        Returns ``{action_id: {authority, requiresConsent, reversible, riskLevel, control,
        effect, surface, label}}``. Mirrors ``_get_binding_controls`` — the surface decision
        is driven entirely by authored ``ogen:`` triples; change a triple, the routing changes."""
        query = """
        PREFIX ogen: <http://ogen.ai/ontology/>
        PREFIX rdfs: <http://www.w3.org/2000/01/rdf-schema#>
        SELECT ?s ?label ?authority ?consent ?reversible ?risk ?control ?effect ?surface ?dataset WHERE {
            ?s a ogen:Action .
            OPTIONAL { ?s rdfs:label ?label }
            OPTIONAL { ?s ogen:authority ?authority }
            OPTIONAL { ?s ogen:requiresConsent ?consent }
            OPTIONAL { ?s ogen:reversible ?reversible }
            OPTIONAL { ?s ogen:riskLevel ?risk }
            OPTIONAL { ?s ogen:controlComponent ?control }
            OPTIONAL { ?s ogen:effectKey ?effect }
            OPTIONAL { ?s ogen:surface ?surface }
            OPTIONAL { ?s ogen:dataset ?dataset }
        }
        """
        def _b(v) -> bool:
            return v is not None and str(v.value).strip().lower() in ("true", "1")
        def _s(v):
            return v.value if v is not None else None
        actions: dict = {}
        for r in self.store.query(query):
            aid = r["s"].value.split("#")[-1].split("/")[-1]
            actions[aid] = {
                "id": aid,
                "label": _s(r["label"]) or aid,
                "authority": _s(r["authority"]) or "user",
                "requiresConsent": _b(r["consent"]),
                "reversible": _s(r["reversible"]) is None or _b(r["reversible"]),
                "riskLevel": _s(r["risk"]) or "low",
                "control": _s(r["control"]),
                "effect": _s(r["effect"]),
                "surface": _s(r["surface"]),
                "dataset": _s(r["dataset"]),
            }
        return actions

    def derive_surface_plan(self, action_id: str, params: dict | None = None,
                            policy_ctx: dict | None = None) -> dict:
        """Zero-UI surface router (policy-as-data, LLM-free).

        Given the action the (big) assistant decided the user wants, choose the MINIMAL
        response surface from the action's registry triples and return
        ``{surface, effect?, spec?, audit, message_hint}``. The decision is symbolic and
        auditable — the model never decides whether consent is required.

        surface ∈ {direct_act, consent_ui, data_ui, answer}."""
        params = params or {}
        actions = self._get_action_policy()
        a = actions.get(action_id)
        if not a:
            # Closed-world: never act on an action outside the registry.
            return {"surface": "answer", "spec": None, "effect": None,
                    "audit": [{"action": action_id, "surface": "answer",
                               "reason": "unknown action — not in the closed-world registry"}],
                    "message_hint": f"'{action_id}'은(는) 처리 가능한 작업 목록에 없습니다."}

        label = a["label"]
        if a["surface"]:                                # explicit override (e.g. data query)
            surface, reason = a["surface"], f"declared surface '{a['surface']}'"
        elif a["requiresConsent"] or not a["reversible"] or a["riskLevel"] == "high":
            why = ("requires user consent" if a["requiresConsent"]
                   else "irreversible" if not a["reversible"] else "high risk")
            surface, reason = "consent_ui", f"user must act ({why})"
        elif a["authority"] == "agent":
            surface, reason = "direct_act", "agent-authorized, reversible, low-risk — no UI needed"
        else:
            surface, reason = "consent_ui", "not agent-authorized — defer to the user"

        audit = [{"action": action_id, "label": label, "surface": surface,
                  "authority": a["authority"], "requiresConsent": a["requiresConsent"],
                  "reversible": a["reversible"], "riskLevel": a["riskLevel"], "reason": reason}]

        if surface == "direct_act":
            return {"surface": surface, "effect": {"key": a["effect"],
                    "value": params.get("value"), "label": label}, "spec": None,
                    "audit": audit, "message_hint": f"권한이 충분하여 바로 처리했습니다 — {label}."}
        if surface == "consent_ui":
            return {"surface": surface, "spec": self._build_consent_spec(a, params),
                    "effect": None, "audit": audit,
                    "message_hint": f"직접 변경하실 수 있도록 화면을 준비했습니다 — {label}."}
        if surface == "data_ui":
            return {"surface": surface, "spec": self._build_data_spec(a, params, policy_ctx),
                    "effect": None, "audit": audit,
                    "message_hint": f"요청하신 데이터를 표시했습니다 — {label}."}
        return {"surface": "answer", "spec": None, "effect": None, "audit": audit,
                "message_hint": label}

    def _build_consent_spec(self, action: dict, params: dict) -> dict:
        """A minimal, closed-world consent control for an action (text via ``props.text`` so
        flowbite slot components render; ``label``/``checked`` as props)."""
        control = action.get("control") or "Button"
        label = action["label"]
        children = [{"type": "Heading", "props": {"tag": "h3", "text": label}, "children": []}]
        if control == "Toggle":
            children.append({"type": "Toggle", "props": {
                "checked": bool(params.get("current", False)), "label": label,
                "text": label}, "children": []})
        elif action.get("riskLevel") == "high":
            children.append({"type": "P", "props": {
                "text": "이 작업은 되돌릴 수 없습니다. 계속하려면 아래 버튼을 누르세요."}, "children": []})
            children.append({"type": "Button", "props": {"color": "red", "text": label},
                             "children": []})
        else:
            children.append({"type": control, "props": {"text": label}, "children": []})
        return {"type": "Card", "props": {"class": "p-4"}, "children": children}

    def _load_data_fixture(self, dataset: str) -> dict | None:
        """Load a bundled sample dataset (schema + rows) by id; None if missing/invalid JSON."""
        path = Path(__file__).parent / "data_fixtures" / f"{dataset}.json"
        try:
            return json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return None

    def _build_data_spec(self, action: dict, params: dict,
                         policy_ctx: dict | None = None) -> dict:
        """Render a real, policy-filtered data table for the data_ui surface.

        Loads the action's bundled dataset (``ogen:dataset``, default 'today'), drops PII/role-gated
        columns by construction (same policy rules as ``derive_binding_plan``), and assembles a
        NESTED flowbite Table (Table/TableHead/TableHeadCell/TableBody/TableBodyRow/TableBodyCell)
        so the /assistant flowbite registry can render it. Closed-world: flowbite types only.
        Falls back to a safe empty-state Card on any data problem."""
        policy_ctx = policy_ctx or {}
        role = policy_ctx.get("role")
        mask_pii = bool(policy_ctx.get("mask_pii", False))
        label = action.get("label") or "Data"

        def _empty(msg: str) -> dict:
            return {"type": "Card", "props": {"class": "p-4"}, "children": [
                {"type": "Heading", "props": {"tag": "h3", "text": label}, "children": []},
                {"type": "P", "props": {"text": msg}, "children": []}]}

        data = self._load_data_fixture(action.get("dataset") or "today")
        if not isinstance(data, dict) or not isinstance(data.get("schema"), dict):
            return _empty("데이터를 불러올 수 없습니다.")

        schema = data["schema"]
        rows = data.get("rows") or []
        # Policy by construction: drop PII (when masking) and role-gated columns.
        columns = []
        for field, spec in schema.items():
            if spec.get("pii") and mask_pii:
                continue
            req_role = spec.get("requiresRole")
            if req_role and req_role != role:
                continue
            columns.append(field)
        if not columns:
            return _empty("표시할 수 있는 데이터가 없습니다.")

        head = {"type": "TableHead", "props": {}, "children": [
            {"type": "TableHeadCell", "props": {"text": c}, "children": []} for c in columns]}
        body_rows = [
            {"type": "TableBodyRow", "props": {}, "children": [
                {"type": "TableBodyCell", "props": {"text": str(row.get(c, ""))}, "children": []}
                for c in columns]}
            for row in rows]
        table = {"type": "Table", "props": {}, "children": [
            head, {"type": "TableBody", "props": {}, "children": body_rows}]}
        # full-width: flowbite Card defaults to max-w-sm (~384px) which crams a data table;
        # override so the table gets real width (tailwind-merge: className beats the theme).
        return {"type": "Card", "props": {"class": "p-4 w-full max-w-none"}, "children": [
            {"type": "Heading", "props": {"tag": "h3", "text": data.get("title") or label},
             "children": []}, table]}

    def _collect_skeleton_components(self, skeleton: dict):
        """Walk a skeleton and resolve every referenced component id to its metadata.

        Returns ``(allowed_ids, role_map, components)`` where ``allowed_ids`` is the
        closed-world allow-set for validation (∪ Fallback), ``role_map`` is id->role for
        containment checks, and ``components`` is the metadata list for the fill prompt."""
        id_to_uri = {}
        for n in self.nodes:
            id_to_uri.setdefault(self._frag(n["uri"]), n["uri"])

        allowed: set = set()
        role_map: dict = {}
        components: dict = {}

        def walk(slot):
            ids = list(slot.get("candidate_ids") or [])
            if slot.get("fixed_type"):
                ids.append(slot["fixed_type"])
            for cid in ids:
                if not cid:
                    continue
                allowed.add(cid)
                if cid in components:
                    continue
                uri = id_to_uri.get(cid)
                if uri:
                    props = self._get_node_properties(uri)
                    role_map[cid] = self._derive_role(props)
                    components[cid] = props
                else:
                    # Primitive not in the index (Container / Fallback placeholder).
                    role_map[cid] = ROLE_CONTAINER if cid == ROLE_CONTAINER else ROLE_DISPLAY
                    components[cid] = {"id": cid, "label": cid}
            for child in slot.get("children", []) or []:
                walk(child)

        walk(skeleton.get("root", {}))
        allowed.add(FALLBACK_COMPONENT_ID)
        return allowed, role_map, list(components.values())

    def _catalog_pool_by_role(self) -> dict:
        """All catalog component ids grouped by derived role (cached). Pool source for the
        HONEST-EVAL fake-scaffold control — same-role random replacements."""
        cache = getattr(self, "_role_pool_cache", None)
        if cache is not None:
            return cache
        pool: dict = {}
        for n in self.nodes:
            cid = self._frag(n["uri"])
            if not cid:
                continue
            role = self._derive_role(self._get_node_properties(n["uri"]))
            bucket = pool.setdefault(role, [])
            if cid not in bucket:
                bucket.append(cid)
        self._role_pool_cache = pool
        return pool

    def shuffle_skeleton_types(self, skeleton: dict, seed: int = 0) -> dict:
        """HONEST-EVAL control (topology-held fake scaffold): hold the skeleton TOPOLOGY constant — slot count,
        nesting, roles, ``fixed_props`` (so the SAME fill path/layout_scaffold runs),
        optional/selfContained, and ``purpose`` hints — but replace every slot's COMPONENT
        IDENTITY with a random same-role catalog component. Isolates 'correct ontology-derived
        structure' from 'merely more slots'. Deterministic in ``seed``. Mutates + returns
        ``skeleton`` (caller deep-copies to preserve the real plan)."""
        import random
        rng = random.Random(seed)
        pool = self._catalog_pool_by_role()

        def walk(slot):
            if not isinstance(slot, dict):
                return
            cands = pool.get(slot.get("role")) or []
            if cands and (slot.get("fixed_type") or slot.get("candidate_ids")):
                pick = rng.choice(cands)
                if slot.get("fixed_type"):
                    slot["fixed_type"] = pick
                slot["candidate_ids"] = [pick]
            for c in slot.get("children") or []:
                walk(c)

        walk(skeleton.get("root") or {})
        return skeleton

    def _check_completeness(self, node: dict, skeleton: dict) -> list[str]:
        """Completeness check — the missing half of the validate/repair loop.

        ``_validate_ui_tree`` only checks that present nodes are *legal* (membership /
        schema / containment). This checks that the *required* nodes are *present*: every
        ``optional=False`` slot the planner derived must be realized by at least one of its
        candidate ids appearing as a ``type`` somewhere in the generated tree. A degenerate
        fill (e.g. a lone Container that drops the required input/action slots) is thereby
        turned into repair feedback instead of being accepted as ``validated=True``. This is
        what makes the engine's execution *predictable* — a guarantee the catalog baseline,
        which never models what is required, cannot offer."""
        present: set[str] = set()

        def collect(n):
            if isinstance(n, dict):
                t = n.get("type")
                if isinstance(t, str):
                    present.add(t)
                for c in n.get("children") or []:
                    collect(c)

        collect(node)

        errors: list[str] = []

        def walk(slot: dict):
            cands = set(slot.get("candidate_ids") or [])
            if slot.get("fixed_type"):
                cands.add(slot["fixed_type"])
            # Only required slots with a concrete candidate set are enforceable.
            if cands and not slot.get("optional") and not (cands & present):
                errors.append(
                    f"required slot (role={slot.get('role')}, one of {sorted(cands)}) "
                    "was not filled"
                )
            # A self-contained slot is satisfied by its own component; it renders its own
            # internals, so do not descend into (nonexistent) child slots.
            if slot.get("selfContained"):
                return
            for child in slot.get("children") or []:
                walk(child)

        walk(skeleton.get("root", {}))
        return errors

    def _fill_plan_with_llm(
        self,
        skeleton: dict,
        requirement_analysis: dict,
        candidates: list,
        context_mode: str,
        structured: bool = True,
    ) -> dict:
        """Neural fill: the LLM emits the concrete UI tree but every node's ``type`` is
        restricted to the symbolically-derived slot candidates (tighter closed-world than
        the whole subgraph). Keeps the schema-map, the 3-attempt validate/repair loop, and
        the Fallback coercion safety net. The planner owns *legality*; the LLM may rank,
        omit optional slots, or pick legal alternatives — it must not invent illegal topology.

        ``structured`` is the controlled ablation knob (Phase 2c). ``True`` (the product
        path, C-planner) imposes the skeleton topology + roles and validates containment via
        ``role_map``. ``False`` (C-composed) keeps EVERYTHING else identical — the same
        allowed-set, schema-map, prompt scaffold, retry budget and Fallback coercion — but
        presents a flat allowed-id list (no slot tree) and validates with ``role_map=None``.
        So the ONLY difference between the two conditions is the symbolic structure itself."""
        constraints = []
        if context_mode == "low-vision":
            constraints = ["High Contrast Theme", "Base Font Size 24px"]

        # Identical allowed-set for both conditions (closes the eligibility confound):
        # always derived from the SAME skeleton, even when structured=False.
        allowed_ids_set, role_map, components = self._collect_skeleton_components(skeleton)

        # Layout-bearing blueprint → scaffold fill: the engine builds the tree itself and
        # the LLM only writes leaf content (see _fill_layout_scaffold). Arrangement /
        # membership / completeness are by construction; no deep grammar needed.
        if structured and self._skeleton_has_layout(skeleton.get("root")):
            return self._fill_layout_scaffold(skeleton, requirement_analysis, components,
                                              "composition_plan")

        # Fallback stays in the validator allow-set (renderable) but is hidden from the
        # generation menu — it is a safety net, not a component the model should pick.
        generation_ids = sorted(allowed_ids_set - {FALLBACK_COMPONENT_ID})
        root = skeleton.get("root", {})
        mode = "composition_plan" if structured else "composed_flat"
        effective_role_map = role_map if structured else None

        if not generation_ids:
            return {
                "error": "No in-catalog candidates were retrieved for the request.",
                "reason": "Closed-world synthesis requires non-empty KG-backed candidates.",
                "source_anchor": root.get("fixed_type"),
                "reasoning_mode": mode,
                "generated_spec": {
                    "type": FALLBACK_COMPONENT_ID,
                    "props": {"requested": None},
                    "children": [],
                },
                "requirement_analysis": requirement_analysis,
                "skeleton": skeleton,
                "allowed_ids": sorted(allowed_ids_set),
                "validated": False,
                "degraded": True,
                "fallback_count": 1,
                "validation_attempts": 0,
            }

        schema_map = self._build_component_schema_map(components)

        # Compact component view for the prompt — keep only what the model needs to pick
        # and fill (id/label/role/level/propSchema); drop uri/comment/keywords/etc. This
        # cuts input tokens (often by half on a 50-component slice) → much faster on a weak
        # model, and is applied IDENTICALLY to both conditions (fairness preserved).
        components_brief = [
            {"id": c.get("id"), "label": c.get("label"),
             # description (comment) restored: the weak model needs to know WHAT a candidate
             # is (Select = "Dropdown selection input.") to pick the right one for a slot —
             # dropping it forced id/label-only guessing (filter slot -> Checkbox not Select).
             "desc": c.get("comment") or None,
             "role": role_map.get(c.get("id")), "level": self._frag(c.get("type", "")) or None,
             "propSchema": c.get("propSchema")}
            for c in components
        ]

        if structured:
            system_prompt = """
            You are an expert UI Compiler powered by a symbolic composition planner.
            You are given a COMPOSITION SKELETON: a tree of slots the planner derived from
            the request. Each slot has a target `role` and a list of `candidate_ids`.

            [RULES]
            0. "type" MUST be one of the slot's candidate_ids (ids, never labels).
            1. Only fill slots with their own candidate_ids — never invent components.
            2. Respect the topology: only Container-role nodes may have children; nodes
               whose slot role is Action/Input/Display are leaves (no children).
            3. You MAY omit slots marked "optional", and you MAY pick any single legal
               candidate from a slot's candidate_ids — but you may NOT change the structure.
            4. Use each component's propSchema to set sensible, type-correct props and
               include accessibility attributes (ariaLabel, role) when available.
            5. Apply the Constraints to component props.
            6. Output valid JSON: {"type": "...", "props": {...}, "children": [...]}.
            """
        else:
            system_prompt = """
            You are an expert UI Compiler. You are given a closed-world set of allowed
            component ids and their metadata. Compose a UI tree that fulfills the request.

            [RULES]
            0. "type" MUST be one of the AllowedComponentIds (ids, never labels).
            1. Use ONLY allowed ids — never invent components.
            2. Nest components as needed to fulfill the request.
            3. Use each component's propSchema to set sensible, type-correct props and
               include accessibility attributes (ariaLabel, role) when available.
            4. Apply the Constraints to component props.
            5. Output valid JSON: {"type": "...", "props": {...}, "children": [...]}.
            """

        analysis_summary = ""
        if requirement_analysis:
            analysis_summary = f"""
            [Requirement Analysis]
            User Intent: {requirement_analysis.get("user_intent", "N/A")}
            Required Features: {json.dumps(requirement_analysis.get("required_features", []), ensure_ascii=False)}
            """

        # Only the skeleton block differs between conditions; everything else is identical.
        skeleton_block = (
            f"""[Composition Skeleton (slots to fill)]
            {json.dumps(skeleton, ensure_ascii=False, indent=2)}
"""
            if structured
            else ""
        )
        closing = (
            'Fill the skeleton now. Produce one complete, accessible UI JSON spec whose every\n'
            '            "type" is an allowed id and whose topology obeys the slot roles.'
            if structured
            else 'Compose the UI now. Produce one complete, accessible UI JSON spec whose every\n'
                 '            "type" is an allowed id.'
        )
        base_user_prompt = f"""
            User Query: "{(requirement_analysis or {}).get("user_intent", "") or ""}"
            {analysis_summary}
            {skeleton_block}
            [AllowedComponentIds (closed world)]
            {json.dumps(generation_ids, ensure_ascii=False)}

            [Component Metadata (id / label / role / level / propSchema)]
            {json.dumps(components_brief, ensure_ascii=False)}

            [Constraints]
            - {", ".join(constraints) if constraints else "None"}

            {closing}
            """

        max_attempts = self.fill_max_attempts
        # Grammar-constrained fill: force type ∈ allowed-ids + well-formed JSON at the decoder,
        # and (via the skeleton) force the required child slots present so a weak model can't
        # collapse to a degenerate 1-node tree.
        raw_prop_schemas = {c.get("id"): c.get("propSchema") for c in components
                            if isinstance(c, dict) and c.get("id")}
        fill_schema = (build_skeleton_schema(skeleton, allowed_ids_set,
                                             prop_schemas=raw_prop_schemas)
                       if self.constrained_fill else None)
        repair_feedback = ""
        last_errors: list = []
        prev_errors: list | None = None
        llm_output: dict = {}
        attempt = 0

        for attempt in range(1, max_attempts + 1):
            user_prompt = base_user_prompt
            if repair_feedback:
                user_prompt += f"""

    [Validation Errors from Previous Attempt]
    {repair_feedback}

    Revise the entire JSON output so that it satisfies all listed constraints and the slot topology.
    """
            response = self._complete(system_prompt, user_prompt, max_tokens=self.fill_max_tokens,
                                      json_schema=fill_schema)
            raw = response.choices[0].message.content or "{}"
            try:
                llm_output = _loads_lenient(raw)
            except (json.JSONDecodeError, ValueError):
                # Malformed JSON (esp. weak models rambling) is a failed attempt, not a
                # crash — feed it back for repair, and let the final coercion produce a
                # renderable Fallback if it persists. Keeps the closed-world guarantee.
                llm_output = {}
                cur_errors = ["root: output was not valid JSON"]
                if cur_errors == prev_errors:
                    break  # repair not converging — stop wasting calls, go to coercion
                last_errors, prev_errors = cur_errors, cur_errors
                repair_feedback = ("- Your previous output was not valid JSON. "
                                   "Return ONLY a single well-formed JSON object.")
                continue

            # Ontology-guaranteed arrangement: stamp authored layout props onto the tree
            # BEFORE validation, so the guarantee holds on every return path and the
            # validator scores the stamped (authoritative) props.
            self._stamp_layout_props(llm_output, (skeleton or {}).get("root"))

            validation_errors = self._validate_ui_tree(
                llm_output, allowed_ids_set, schema_map, role_map=effective_role_map
            )
            # Completeness closes the loop: a fill that is *legal* but drops required slots
            # (e.g. a lone Container) is repaired, not accepted. Skeleton-driven, so it
            # applies to both C-planner and C-composed (a property of our pipeline, not of
            # the structured prompt) — the catalog baseline has no equivalent.
            validation_errors += self._check_completeness(llm_output, skeleton)

            if not validation_errors:
                return {
                    "source_anchor": root.get("fixed_type"),
                    "reasoning_mode": mode,
                    "generated_spec": llm_output,
                    "requirement_analysis": requirement_analysis,
                    "skeleton": skeleton,
                    "allowed_ids": sorted(allowed_ids_set),
                    "validated": True,
                    "degraded": False,
                    "fallback_count": 0,
                    "validation_attempts": attempt,
                }

            last_errors = validation_errors
            # Early stop: if a weak model returns the *same* validation errors as the prior
            # attempt, further repairs won't converge (verified: identical 73k-char output
            # 3× on a 1.5B). Coerce now instead of burning another full-budget generation.
            if validation_errors == prev_errors:
                break
            prev_errors = validation_errors
            repair_feedback = "\n".join(f"- {e}" for e in validation_errors[:20])

        # Retry budget exhausted → coerce unplaceable nodes to Fallback (closed-world net).
        coerced_spec, fallback_count = self._coerce_unknown_to_fallback(
            llm_output, allowed_ids_set
        )
        return {
            "error": "Could not fully satisfy the request within the retrieved catalog.",
            "reason": f"{fallback_count} node(s) had no in-catalog component and were "
                      "replaced with Fallback placeholders.",
            "source_anchor": root.get("fixed_type"),
            "reasoning_mode": mode,
            "generated_spec": coerced_spec,
            "requirement_analysis": requirement_analysis,
            "skeleton": skeleton,
            "allowed_ids": sorted(allowed_ids_set),
            "validated": False,
            "degraded": True,
            "fallback_count": fallback_count,
            "validation_attempts": attempt,
            "validation_errors": last_errors,
        }

    def _complete(self, system_prompt: str, user_prompt: str, max_tokens: int | None = None,
                  json_schema: dict | None = None, reasoning: bool = False):
        """Single entry point for every engine LLM call. Centralises the sampling
        config (model / temperature / seed) so all stages sample identically and
        reproducibly — and so the comparison with the catalog baseline is fair.
        ``max_tokens`` overrides the global cap for this call (the fill step uses a
        tighter cap: weak models ramble to the limit, so a smaller budget bounds latency).
        ``json_schema`` constrains the output to that schema (grammar-constrained decoding)
        when the backend supports response_format json_schema.

        Gracefully degrades for on-device backends that reject `response_format`/`seed`:
        on a capability error it strips those kwargs, latches the flag off, and retries."""
        messages = [
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": user_prompt},
        ]
        # 2-model split: reasoning stages go to the (big) reasoning backend when one is
        # configured; everything else (fill) stays on the on-device model.
        if reasoning and self.has_reasoning_model:
            try:
                return self._create_reasoning(messages, max_tokens, json_schema)
            except openai.BadRequestError as e:
                if not self._maybe_disable_reasoning_caps(e):
                    raise
                return self._create_reasoning(messages, max_tokens, json_schema)
        try:
            return self._create(messages, max_tokens, json_schema)
        except openai.BadRequestError as e:
            if not self._maybe_disable_caps(e):
                raise
            return self._create(messages, max_tokens, json_schema)

    def _create(self, messages, max_tokens: int | None = None, json_schema: dict | None = None):
        kwargs = {"model": self.model, "messages": messages,
                  "temperature": self.temperature,
                  "max_tokens": max_tokens or self.max_tokens,
                  "timeout": self.request_timeout}
        if self.json_mode:
            # A json_schema (grammar-constrained) request wins over plain json_object; a
            # backend without structured-output support 400s → _maybe_disable_caps degrades.
            if json_schema is not None:
                kwargs["response_format"] = {
                    "type": "json_schema",
                    "json_schema": {"name": "uitree", "schema": json_schema},
                }
            else:
                kwargs["response_format"] = {"type": "json_object"}
        if self.use_seed:
            kwargs["seed"] = self.seed
        if self.disable_thinking:
            kwargs["extra_body"] = {"chat_template_kwargs": {"enable_thinking": False}}
        return self.client.chat.completions.create(**kwargs)

    def _maybe_disable_caps(self, err) -> bool:
        """If a BadRequestError names an unsupported optional kwarg, latch it off and
        report whether anything was actually disabled (so the caller knows to retry)."""
        msg = str(getattr(err, "message", None) or err).lower()
        changed = False
        if self.json_mode and ("response_format" in msg or "json" in msg):
            self.json_mode = False
            changed = True
        if self.use_seed and "seed" in msg:
            self.use_seed = False
            changed = True
        # Some backends 400 generically; if either extension is still on, drop both and retry.
        if not changed and (self.json_mode or self.use_seed):
            self.json_mode = self.use_seed = False
            changed = True
        if changed:
            print(f"⚠️  backend rejected optional kwargs → retrying without "
                  f"{'response_format ' if not self.json_mode else ''}"
                  f"{'seed' if not self.use_seed else ''}".rstrip())
        return changed

    def _create_reasoning(self, messages, max_tokens: int | None = None,
                          json_schema: dict | None = None):
        """Create against the reasoning (big) backend. Separate cap state from ``_create`` so
        a 400 on one backend can't disable caps on the other. Qwen3-style servers need
        thinking off for clean JSON output."""
        kwargs = {"model": self.reasoning_model, "messages": messages,
                  "temperature": self.temperature,
                  "max_tokens": max_tokens or self.max_tokens,
                  "timeout": self.request_timeout}
        if self.reasoning_json_mode:
            if json_schema is not None:
                kwargs["response_format"] = {
                    "type": "json_schema",
                    "json_schema": {"name": "uitree", "schema": json_schema},
                }
            else:
                kwargs["response_format"] = {"type": "json_object"}
        if self.reasoning_disable_thinking:
            kwargs["extra_body"] = {"chat_template_kwargs": {"enable_thinking": False}}
        return self.reasoning_client.chat.completions.create(**kwargs)

    def _maybe_disable_reasoning_caps(self, err) -> bool:
        """Latch off response_format for the reasoning backend if it 400s on it."""
        msg = str(getattr(err, "message", None) or err).lower()
        if self.reasoning_json_mode and ("response_format" in msg or "json" in msg):
            self.reasoning_json_mode = False
            print("⚠️  reasoning backend rejected response_format → retrying without it")
            return True
        return False

    def reason(self, user_query: str, context_mode: str = "default"):
        """Neuro-symbolic composition reasoning (Phase 2b):
        1. Analyze the requirement (neural).
        2. Multi-seed retrieve candidate components per requirement (neural).
        3. Derive a typed composition skeleton by symbolic role/containment rules
           (symbolic, LLM-free) — a blueprint head-start when a composite matches.
        4. Fill the skeleton within its per-slot candidate space, validate/repair,
           Fallback-coerce (neural + symbolic). Output is always 100% renderable.
        """

        print(f"🔍 Step 1: Analyzing requirement for query: '{user_query}'")
        requirement_analysis = self.analyze_requirement(user_query)

        print("🔎 Step 2: Multi-seed candidate retrieval")
        candidates = self.multi_seed_retrieve(requirement_analysis)
        # Compact, JSON-serialisable view for eval (recall@k) — no extra LLM cost.
        compact = [
            {"id": c.get("id"), "role": c.get("role"),
             "score": c.get("score"), "seed_for": c.get("seed_for", [])}
            for c in candidates
        ]

        if not candidates:
            return {
                "error": "No candidate components were retrieved from the knowledge graph.",
                "reason": "Closed-world synthesis requires registry-backed KG candidates.",
                "user_query": user_query,
                "suggested_anchor": (requirement_analysis or {}).get("suggested_anchor"),
                "requirement_analysis": requirement_analysis,
                "candidates": [],
            }

        print("🧩 Step 3: Deriving symbolic composition plan")
        skeleton = self.derive_composition_plan(requirement_analysis, candidates)

        print("🪄 Step 4: Filling the plan with constrained generation")
        result = self._fill_plan_with_llm(
            skeleton, requirement_analysis, candidates, context_mode
        )
        result["candidates"] = compact
        return result

    def _generate_ui_with_context(
        self,
        user_query: str,
        requirement_analysis: dict,
        anchor_name: str,
        retrieved_children: list,
        context_mode: str,
    ) -> dict:
        """
        Generate UI using Graph Context with iterative validation.
        """
        constraints = []
        if context_mode == "low-vision":
            constraints = ["High Contrast Theme", "Base Font Size 24px"]

        allowed_component_ids = [
            (c.get("id") or c.get("type") or c.get("label"))
            for c in retrieved_children
            if isinstance(c, dict)
        ]
        allowed_component_ids = [cid for cid in allowed_component_ids if cid]

        if not allowed_component_ids:
            return {
                "error": "No allowed component IDs were found in the retrieved graph context.",
                "reason": "Closed-world synthesis requires non-empty KG-backed component candidates.",
                "source_anchor": anchor_name,
                "requirement_analysis": requirement_analysis,
            }

        allowed_component_ids_set = set(allowed_component_ids)
        schema_map = self._build_component_schema_map(retrieved_children)

        anchor_id = str(anchor_name).split("#")[-1].split("/")[-1]

        system_prompt = f"""
            You are an expert UI Compiler powered by a Knowledge Graph.
            Your job is to generate a JSON specification for a UI component based on the user's request.

            [RULES]
            0. The JSON field "type" MUST be a component id, not a label. Use ONLY ids from AllowedComponentIds.
            1. STRICTLY use only the components provided in the 'Graph Context'. Do not hallucinate new components.
            2. Apply the 'Constraints' to the properties of the components.
            3. Use the propSchema information to set appropriate default values and types.
            4. Apply validationRules when generating input components.
            5. Use layoutType, flexDirection, and spacing for proper layout.
            6. Include accessibility attributes (ariaLabel, role) when available.
            7. Set appropriate defaultState, variant, and other style properties.
            8. Consider the requirement analysis to ensure the generated UI matches user intent.
            9. Output must be valid JSON with the following structure:
            {{
                "type": "component_name",
                "props": {{ ... }},
                "children": [ ... ]
            }}
            """

        analysis_summary = ""
        if requirement_analysis:
            analysis_summary = f"""
            [Requirement Analysis]
            User Intent: {requirement_analysis.get("user_intent", "N/A")}
            Required Features: {json.dumps(requirement_analysis.get("required_features", []), ensure_ascii=False)}
            """

        base_user_prompt = f"""
            User Query: "{user_query}"
            {analysis_summary}
            [Graph Context (Facts)]
            - Target Component URI: {anchor_name}
            - Target Component Id: {anchor_id}
            - AllowedComponentIds: {json.dumps(allowed_component_ids, ensure_ascii=False)}
            - Available Parts (Sub-components with full metadata): {json.dumps(retrieved_children, ensure_ascii=False, indent=2)}

            [Component Information]
            Each part includes:
            - type: Component type name
            - label: Human-readable label
            - propType: HTML element type (if applicable)
            - propSchema: Available properties with types, defaults, and descriptions
            - validationRules: Input validation rules (pattern, minLength, etc.)
            - layoutType: Layout system (flex, grid, etc.)
            - flexDirection: Flex direction (row, column)
            - spacing: Spacing between children
            - ariaLabel: Accessibility label
            - role: ARIA role
            - defaultState: Default component state
            - variant: Style variant

            [Constraints]
            - {", ".join(constraints) if constraints else "None"}

            Generate the UI JSON spec now. Use all available metadata and requirement analysis to create a complete and accessible component specification that matches the user's intent.
            """

        max_attempts = 3
        repair_feedback = ""
        last_errors = []
        llm_output = {}

        for attempt in range(1, max_attempts + 1):
            user_prompt = base_user_prompt

            if repair_feedback:
                user_prompt += f"""

    [Validation Errors from Previous Attempt]
    {repair_feedback}

    Revise the entire JSON output so that it satisfies all listed constraints and schema requirements.
    """

            response = self._complete(system_prompt, user_prompt)

            llm_output = _loads_lenient(response.choices[0].message.content)

            validation_errors = self._validate_ui_tree(
                llm_output,
                allowed_component_ids_set,
                schema_map,
            )

            if not validation_errors:
                return {
                    "source_anchor": anchor_name,
                    "reasoning_mode": context_mode,
                    "generated_spec": llm_output,
                    "requirement_analysis": requirement_analysis,
                    "validated": True,
                    "degraded": False,
                    "fallback_count": 0,
                    "validation_attempts": attempt,
                }

            last_errors = validation_errors
            repair_feedback = "\n".join(f"- {e}" for e in validation_errors[:20])

        # Retry budget exhausted. Rather than leak the last invalid output (which may
        # carry out-of-catalog types — a closed-world violation that also fails to
        # render), coerce every unplaceable node to the reserved Fallback component.
        # The returned spec is then always renderable and 100% in-catalog; `degraded`
        # + `fallback_count` flag how much the retrieved subgraph could not cover.
        coerced_spec, fallback_count = self._coerce_unknown_to_fallback(
            llm_output, allowed_component_ids_set
        )
        return {
            "error": "Could not fully satisfy the request within the retrieved catalog.",
            "reason": f"{fallback_count} node(s) had no in-catalog component and were "
                      "replaced with Fallback placeholders.",
            "source_anchor": anchor_name,
            "reasoning_mode": context_mode,
            "generated_spec": coerced_spec,
            "requirement_analysis": requirement_analysis,
            "validated": False,
            "degraded": True,
            "fallback_count": fallback_count,
            "validation_attempts": max_attempts,
            "validation_errors": last_errors,
        }

    def is_user_data_loaded(self) -> bool:
        """Check if user data is loaded (tracked via flag)."""
        return self.user_data_loaded

    def load_user_data_from_string(
        self, ttl_string: str, base_iri: str = "http://myapp.com/ui/"
    ) -> dict:
        """Load string data received via API into User Graph"""
        try:
            # Delete existing user data (prevent duplication on reconnect)
            # pyoxigraph cannot directly delete a graph,
            # so either query and delete all triples, or create a new Store.
            # Here we simply ignore existing data and reload.
            # (Ideally, only user data should be queried and deleted,
            #  but currently handled by rebuilding the entire index)

            # Convert TTL string to bytes
            ttl_bytes = ttl_string.encode("utf-8")

            # Load user data (into default graph, distinguished later by query)
            self.store.load(ttl_bytes, "text/turtle", base_iri=base_iri)

            # Set flag
            self.user_data_loaded = True

            # Rebuild index (enable searching new data)
            self._build_index()

            node_count = len(self.nodes)
            return {
                "success": True,
                "node_count": node_count,
                "message": f"User data loaded successfully! ({node_count} total nodes)",
            }
        except Exception as e:
            raise ValueError(f"Failed to load user data: {str(e)}")

    def connect_user_data(
        self,
        ttl_string: str,
        base_iri: str = "http://myapp.com/ui/",
        force: bool = False,
    ) -> dict:
        """
        Unified API function for initial connection

        Returns:
            dict: {
                "status": "success" | "already_connected",
                "node_count": int,
                "message": str
            }
        """
        # Already connected: be idempotent unless force is requested
        if self.is_user_data_loaded() and not force:
            node_count = len(self.nodes)
            return {
                "status": "already_connected",
                "node_count": node_count,
                "message": f"Already connected! ({node_count} nodes available)",
            }

        # Rebuild store safely for force reconnect to avoid mixing old and new data.
        if force:
            if self._store_lock:
                with self._store_lock:
                    result = self._rebuild_store_with_user_data(ttl_string, base_iri)
            else:
                result = self._rebuild_store_with_user_data(ttl_string, base_iri)
        else:
            result = self.load_user_data_from_string(ttl_string, base_iri)

        # Persist graph to disk (for restoration on next startup)
        self._persist_graph()

        return {
            "status": "success",
            "node_count": result["node_count"],
            "message": result["message"],
        }

    def _persist_graph(self):
        """Persist current graph state to disk"""
        try:
            graph_file = self.persistence_dir / "user_graph.trig"
            tmp_file = self.persistence_dir / "user_graph.trig.tmp"
            print(f"📝 Attempting to persist graph to {graph_file}")

            # Check if store has any data
            if not self.store:
                print("❌ Store is None, cannot persist")
                return

            with open(tmp_file, "wb") as f:
                # Store.dump serializes datasets; TriG is the preferred dataset format.
                self.store.dump(f, RdfFormat.TRIG)
                print("✅ TriG format succeeded")

            tmp_file.replace(graph_file)

            # Verify file was written
            file_size = graph_file.stat().st_size
            print(f"✅ Graph persisted to {graph_file} ({file_size} bytes)")
        except Exception as e:
            print(f"❌ Failed to persist graph: {e}")
            import traceback

            traceback.print_exc()

    def _rebuild_store_with_user_data(self, ttl_string: str, base_iri: str) -> dict:
        """Rebuild Store from scratch (ontology + user ttl) and swap atomically."""

        # Build a new store in isolation
        new_store = Store()
        current_dir = Path(__file__).parent
        ontology_path = current_dir / "ogen-core.ttl"

        with open(ontology_path, "rb") as f:
            new_store.load(f, "text/turtle", base_iri="http://ogen.ai/ontology/")

        # Surface malformed user TTL as a ValueError so the API returns a clear
        # 400 (mirrors load_user_data_from_string). The live store is untouched
        # because we only swap below, after a successful parse.
        ttl_bytes = ttl_string.encode("utf-8")
        try:
            new_store.load(ttl_bytes, "text/turtle", base_iri=base_iri)
        except Exception as e:
            raise ValueError(f"Failed to parse TTL: {str(e)}")

        # Swap in new store and rebuild index
        old_store = self.store
        old_loaded = self.user_data_loaded
        try:
            self.store = new_store
            self.user_data_loaded = True
            self._build_index()
            node_count = len(self.nodes)
            return {
                "success": True,
                "node_count": node_count,
                "message": f"User data loaded successfully! ({node_count} total nodes)",
            }
        except Exception:
            self.store = old_store
            self.user_data_loaded = old_loaded
            raise
    
    def _build_component_schema_map(self, retrieved_children: list) -> dict:
        schema_map = {}
        for c in retrieved_children:
            if not isinstance(c, dict):
                continue

            cid = c.get("id") or c.get("type") or c.get("label")
            prop_schema = c.get("propSchema")

            if cid and isinstance(prop_schema, dict):
                # Convert the Ogen propSchema into a real JSON Schema so the
                # validator actually enforces prop types/enums (see
                # propschema_to_jsonschema). Idempotent for already-JSON schemas.
                schema_map[cid] = propschema_to_jsonschema(prop_schema)

        return schema_map


    def _coerce_unknown_to_fallback(self, node, allowed_component_ids: set[str]):
        """Rewrite every node whose ``type`` is not in the catalog (or is malformed)
        into the reserved ``Fallback`` component, preserving the original type in
        ``props.requested`` and keeping any valid descendants. Guarantees the result
        is membership-clean against ``allowed_component_ids ∪ {Fallback}`` and
        structurally well-formed (every node a dict with dict ``props`` and list
        ``children``). Returns ``(coerced_node, n_coerced)``.

        This is the closed-world safety net: the engine never returns an
        out-of-catalog ``type``, so the produced spec is always renderable.
        """
        # Stray non-object content (e.g. a bare string in a children list).
        if not isinstance(node, dict):
            requested = node if isinstance(node, (str, int, float, bool)) else None
            return {"type": FALLBACK_COMPONENT_ID,
                    "props": {"requested": requested}, "children": []}, 1

        node_type = node.get("type")
        props = node.get("props")
        if not isinstance(props, dict):
            props = {}
        raw_children = node.get("children")
        if not isinstance(raw_children, list):
            raw_children = []

        count = 0
        children = []
        for child in raw_children:
            coerced_child, k = self._coerce_unknown_to_fallback(child, allowed_component_ids)
            children.append(coerced_child)
            count += k

        if not isinstance(node_type, str) or node_type not in allowed_component_ids:
            count += 1
            requested = node_type if isinstance(node_type, str) else None
            return {"type": FALLBACK_COMPONENT_ID,
                    "props": {**props, "requested": requested},
                    "children": children}, count

        return {"type": node_type, "props": props, "children": children}, count

    def _validate_ui_tree(
        self,
        node: dict,
        allowed_component_ids: set[str],
        schema_map: dict,
        path: str = "root",
        role_map: dict | None = None,
    ) -> list[str]:
        errors = []

        if not isinstance(node, dict):
            return [f"{path}: node must be an object"]

        node_type = node.get("type")
        props = node.get("props")
        children = node.get("children", [])

        # Basic structural checks
        if not isinstance(node_type, str):
            errors.append(f"{path}: 'type' must be a string")
            return errors

        if node_type not in allowed_component_ids:
            errors.append(
                f"{path}: component '{node_type}' is not included in AllowedComponentIds"
            )

        # Role/containment check (Phase 2b). Only enforced when a role_map is supplied,
        # so the legacy single-anchor path (role_map=None) behaves exactly as before.
        # Membership/schema remain the HARD gate; this feeds the repair loop as a warning.
        if role_map is not None and isinstance(children, list) and children:
            role = role_map.get(node_type)
            if role in LEAF_ROLES:
                errors.append(
                    f"{path}: component '{node_type}' (role {role}) is a leaf and may not hold children"
                )

        if props is None:
            errors.append(f"{path}: missing 'props'")
        elif not isinstance(props, dict):
            errors.append(f"{path}: 'props' must be an object")

        if children is None:
            children = []
        elif not isinstance(children, list):
            errors.append(f"{path}: 'children' must be a list")
            children = []

        # Per-component propSchema validation
        if isinstance(props, dict) and node_type in schema_map:
            schema = schema_map[node_type]
            validator = Draft7Validator(schema)
            for err in validator.iter_errors(props):
                loc = ".".join(str(x) for x in err.path) if err.path else "props"
                errors.append(f"{path}: schema violation at {loc}: {err.message}")

        # Recursive validation
        for i, child in enumerate(children):
            errors.extend(
                self._validate_ui_tree(
                    child,
                    allowed_component_ids,
                    schema_map,
                    path=f"{path}.children[{i}]",
                    role_map=role_map,
                )
            )

        return errors