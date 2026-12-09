/**
 * Offline Interactive SVG Node-Link Graph Explorer for Relate WASM.
 * Zero external dependencies — renders live property-graph nodes & relationships
 * with force-directed layout, pan/zoom, node dragging, neighborhood expansion,
 * label filtering, and property inspection.
 */

const LABEL_COLOR_FALLBACKS = {
  Airport: { fill: "#0369a1", stroke: "#0c4a6e", text: "#ffffff" },
  Country: { fill: "#0d9488", stroke: "#115e59", text: "#ffffff" },
  Bloc: { fill: "#1d4ed8", stroke: "#1e3a8a", text: "#ffffff" },
  Airline: { fill: "#4338ca", stroke: "#312e81", text: "#ffffff" },
  RegBody: { fill: "#6d28d9", stroke: "#4c1d95", text: "#ffffff" },
  Itinerary: { fill: "#0f172a", stroke: "#334155", text: "#ffffff" },
  FlightLeg: { fill: "#0284c7", stroke: "#075985", text: "#ffffff" },
  Transit: { fill: "#d97706", stroke: "#92400e", text: "#ffffff" },
  Traveler: { fill: "#047857", stroke: "#064e3b", text: "#ffffff" },
  TravelerBag: { fill: "#059669", stroke: "#065f46", text: "#ffffff" },
  PackedUnit: { fill: "#ea580c", stroke: "#9a3412", text: "#ffffff" },
  Item: { fill: "#2563eb", stroke: "#1e40af", text: "#ffffff" },
  Component: { fill: "#dc2626", stroke: "#991b1b", text: "#ffffff" },
  RegCategory: { fill: "#7c3aed", stroke: "#5b21b6", text: "#ffffff" },
  RuleTier: { fill: "#b45309", stroke: "#78350f", text: "#ffffff" },
  Evidence: { fill: "#15803d", stroke: "#14532d", text: "#ffffff" },
};

function _readCssToken(name, fallback) {
  if (typeof window === "undefined" || typeof document === "undefined") return fallback;
  const val = window.getComputedStyle(document.documentElement).getPropertyValue(name).trim();
  return val || fallback;
}

const LABEL_COLORS = Object.fromEntries(
  Object.entries(LABEL_COLOR_FALLBACKS).map(([label, fb]) => {
    const slug = label.toLowerCase();
    return [
      label,
      {
        fill: _readCssToken(`--graph-node-${slug}-fill`, fb.fill),
        stroke: _readCssToken(`--graph-node-${slug}-stroke`, fb.stroke),
        text: fb.text,
      },
    ];
  })
);

const DEFAULT_COLOR = {
  fill: _readCssToken("--graph-node-default-fill", "#475569"),
  stroke: _readCssToken("--graph-node-default-stroke", "#1e293b"),
  text: "#ffffff",
};

const SUBGRAPH_PRESETS = {
  jurisdictions: {
    label: "Jurisdictions (Country → Bloc)",
    description: "Country → Regulatory Bloc hierarchy (EU, Schengen, UK, SG, CN, US).",
    cypher: `MATCH (a:Country)-[r:IN_BLOC]->(b:Bloc)
RETURN id(a) AS src, labels(a) AS src_labels, properties(a) AS src_props,
       id(r) AS rid, type(r) AS rtype, properties(r) AS rprops,
       id(b) AS dst, labels(b) AS dst_labels, properties(b) AS dst_props
LIMIT 60`,
  },
  trip: {
    label: "Packing & Split-Pack (SUB_UNIT_OF)",
    description: "Traveler → Bags → PackedUnits → SUB_UNIT_OF / INSTANCE_OF → Item & Component.",
    cypher: `MATCH (a)-[r:OWNS|HOLDS|SUB_UNIT_OF|INSTANCE_OF|CONTAINS_COMPONENT|TRIGGERS_CATEGORY]->(b)
WHERE (a:Traveler OR a:TravelerBag OR a:PackedUnit OR a:Item OR a:Component)
RETURN id(a) AS src, labels(a) AS src_labels, properties(a) AS src_props,
       id(r) AS rid, type(r) AS rtype, properties(r) AS rprops,
       id(b) AS dst, labels(b) AS dst_labels, properties(b) AS dst_props
LIMIT 160`,
  },
  itinerary: {
    label: "Itinerary & Transit Topology",
    description: "Itinerary → FlightLeg → Airport / Airline / Transit → NEXT_LEG.",
    cypher: `MATCH (a)-[r:TAKES|HAS_LEG|DEPARTS|ARRIVES|OPERATED_BY|CONNECTS_VIA|NEXT_LEG]->(b)
RETURN id(a) AS src, labels(a) AS src_labels, properties(a) AS src_props,
       id(r) AS rid, type(r) AS rtype, properties(r) AS rprops,
       id(b) AS dst, labels(b) AS dst_labels, properties(b) AS dst_props
LIMIT 160`,
  },
  rules: {
    label: "Rules & Evidence",
    description: "Jurisdiction -[:ENFORCES]-> RuleTier -[:APPLIES_TO]-> RegCategory & BACKED_BY Evidence.",
    cypher: `MATCH (a)-[r:ENFORCES|APPLIES_TO|BACKED_BY]->(b)
WHERE (a:Jurisdiction OR a:RuleTier)
RETURN id(a) AS src, labels(a) AS src_labels, properties(a) AS src_props,
       id(r) AS rid, type(r) AS rtype, properties(r) AS rprops,
       id(b) AS dst, labels(b) AS dst_labels, properties(b) AS dst_props
LIMIT 180`,
  },
  all: {
    label: "Full Graph",
    description: "All nodes and relationships in the active Relate WASM store.",
    cypher: `MATCH (a)-[r]->(b)
RETURN id(a) AS src, labels(a) AS src_labels, properties(a) AS src_props,
       id(r) AS rid, type(r) AS rtype, properties(r) AS rprops,
       id(b) AS dst, labels(b) AS dst_labels, properties(b) AS dst_props
LIMIT 260`,
  },
};

const NODE_ABBR = {
  Airport: "APT",
  Airline: "AL",
  Traveler: "TRV",
  TravelerBag: "BAG",
  Transit: "XIT",
  Itinerary: "ITIN",
  FlightLeg: "LEG",
  PackedUnit: "UNT",
  Item: "ITM",
  Component: "CMP",
  Country: "CTY",
  Bloc: "BLC",
  RegBody: "REG",
  RegCategory: "CAT",
  RuleTier: "RUL",
  Evidence: "EVD",
};

function primaryLabel(labels) {
  if (!Array.isArray(labels) || labels.length === 0) return "Node";
  const specific = labels.find((l) => l !== "Jurisdiction");
  return specific || labels[0];
}

function nodeCaption(node) {
  const p = node.props || {};
  if (p.code) return String(p.code);
  if (p.flight_no) return String(p.flight_no);
  if (p.bag_type) return String(p.bag_type);
  if (p.name) {
    const s = String(p.name);
    return s.length > 18 ? `${s.slice(0, 16)}…` : s;
  }
  if (p.unresolved_query) return `? ${String(p.unresolved_query).slice(0, 14)}`;
  if (p.action && node.primary === "RuleTier") {
    return `${p.placement || ""}:${p.action}`;
  }
  if (p.mode && node.primary === "Transit") {
    return `${p.mode}${p.recheck_baggage ? " (recheck)" : ""}`;
  }
  if (p.id) {
    const s = String(p.id);
    return s.length > 18 ? `${s.slice(0, 16)}…` : s;
  }
  return `#${node.id}`;
}

export class GraphExplorer {
  constructor({ container, inspector, legend, statsEl, searchInput, presetSelect, onError }) {
    this.container = container;
    this.inspector = inspector;
    this.legend = legend;
    this.statsEl = statsEl;
    this.searchInput = searchInput;
    this.presetSelect = presetSelect;
    this.onError = onError || (() => {});

    this.execCypher = null;
    this.nodes = new Map();
    this.edges = [];
    this.hiddenLabels = new Set();
    this.selectedId = null;
    this.hoveredId = null;
    this.pathEdgeIds = new Set();
    this.searchQuery = "";
    this.currentPreset = "itinerary";

    this.viewBox = { x: -450, y: -280, w: 900, h: 560 };
    this.dragState = null;
    this._vbAnimId = null;

    this._buildSvg();
    this._bindEvents();
    this._populatePresets();
  }

  _populatePresets() {
    if (!this.presetSelect) return;
    this.presetSelect.innerHTML = "";
    for (const [key, cfg] of Object.entries(SUBGRAPH_PRESETS)) {
      const opt = document.createElement("option");
      opt.value = key;
      opt.textContent = cfg.label;
      if (key === this.currentPreset) opt.selected = true;
      this.presetSelect.appendChild(opt);
    }
  }

  _buildSvg() {
    this.container.innerHTML = "";
    const svg = document.createElementNS("http://www.w3.org/2000/svg", "svg");
    svg.setAttribute("class", "graph-svg");
    svg.setAttribute("viewBox", `${this.viewBox.x} ${this.viewBox.y} ${this.viewBox.w} ${this.viewBox.h}`);
    svg.setAttribute("tabindex", "0");
    svg.setAttribute("role", "region");
    svg.setAttribute(
      "aria-label",
      "Interactive Relate property graph. Use arrow keys to pan, + or - to zoom, 0 to fit."
    );

    const defs = document.createElementNS("http://www.w3.org/2000/svg", "defs");
    defs.innerHTML = `
      <marker id="arrow-normal" viewBox="0 0 10 10" refX="26" refY="5" markerWidth="6" markerHeight="6" orient="auto-start-reverse">
        <path class="graph-arrow-normal" d="M 0 1.5 L 8.5 5 L 0 8.5 z" />
      </marker>
      <marker id="arrow-highlight" viewBox="0 0 10 10" refX="26" refY="5" markerWidth="6.5" markerHeight="6.5" orient="auto-start-reverse">
        <path class="graph-arrow-highlight" d="M 0 1.5 L 8.5 5 L 0 8.5 z" />
      </marker>
    `;
    svg.appendChild(defs);

    this.edgeLayer = document.createElementNS("http://www.w3.org/2000/svg", "g");
    this.nodeLayer = document.createElementNS("http://www.w3.org/2000/svg", "g");
    svg.append(this.edgeLayer, this.nodeLayer);

    this.svg = svg;
    this.container.appendChild(svg);
  }

  _clientToSvg(clientX, clientY, cachedRect = null) {
    const rect = cachedRect || this.svg.getBoundingClientRect();
    const rx = (clientX - rect.left) / Math.max(1, rect.width);
    const ry = (clientY - rect.top) / Math.max(1, rect.height);
    return {
      x: this.viewBox.x + rx * this.viewBox.w,
      y: this.viewBox.y + ry * this.viewBox.h,
    };
  }

  _updateViewBox() {
    this.svg.setAttribute(
      "viewBox",
      `${this.viewBox.x.toFixed(1)} ${this.viewBox.y.toFixed(1)} ${this.viewBox.w.toFixed(1)} ${this.viewBox.h.toFixed(1)}`
    );
  }

  _cancelViewBoxAnim() {
    if (this._vbAnimId !== null) {
      cancelAnimationFrame(this._vbAnimId);
      this._vbAnimId = null;
    }
  }

  _animateViewBoxTo(target, duration = 180) {
    this._cancelViewBoxAnim();
    const reduced =
      typeof window !== "undefined" &&
      window.matchMedia &&
      window.matchMedia("(prefers-reduced-motion: reduce)").matches;
    if (reduced || typeof requestAnimationFrame === "undefined") {
      this.viewBox = { ...target };
      this._updateViewBox();
      return;
    }
    const start = { ...this.viewBox };
    const t0 = performance.now();
    const step = (now) => {
      const p = Math.min(1, (now - t0) / duration);
      const ease = 1 - Math.pow(1 - p, 3);
      this.viewBox = {
        x: start.x + (target.x - start.x) * ease,
        y: start.y + (target.y - start.y) * ease,
        w: start.w + (target.w - start.w) * ease,
        h: start.h + (target.h - start.h) * ease,
      };
      this._updateViewBox();
      if (p < 1) {
        this._vbAnimId = requestAnimationFrame(step);
      } else {
        this._vbAnimId = null;
      }
    };
    this._vbAnimId = requestAnimationFrame(step);
  }

  _bindEvents() {
    this.svg.addEventListener("wheel", (e) => {
      if (!e.ctrlKey && !e.metaKey) {
        return;
      }
      e.preventDefault();
      this._cancelViewBoxAnim();
      const factor = e.deltaY > 0 ? 1.12 : 0.89;
      const pt = this._clientToSvg(e.clientX, e.clientY);
      const newW = Math.min(2600, Math.max(220, this.viewBox.w * factor));
      const newH = Math.min(1800, Math.max(140, this.viewBox.h * factor));
      const rx = (pt.x - this.viewBox.x) / this.viewBox.w;
      const ry = (pt.y - this.viewBox.y) / this.viewBox.h;
      this.viewBox.x = pt.x - rx * newW;
      this.viewBox.y = pt.y - ry * newH;
      this.viewBox.w = newW;
      this.viewBox.h = newH;
      this._updateViewBox();
    }, { passive: false });

    this.svg.addEventListener("pointerdown", (e) => {
      this._cancelViewBoxAnim();
      const svgRect = this.svg.getBoundingClientRect();
      const nodeEl = e.target.closest("[data-node-id]");
      if (nodeEl) {
        const nid = nodeEl.dataset.nodeId;
        const pt = this._clientToSvg(e.clientX, e.clientY, svgRect);
        const node = this.nodes.get(nid);
        if (node) {
          this.dragState = {
            type: "node",
            nodeId: nid,
            startClientX: e.clientX,
            startClientY: e.clientY,
            offsetX: node.x - pt.x,
            offsetY: node.y - pt.y,
            rect: svgRect,
            moved: false,
          };
          this.svg.setPointerCapture(e.pointerId);
        }
        return;
      }
      this.dragState = {
        type: "pan",
        startClientX: e.clientX,
        startClientY: e.clientY,
        startVbX: this.viewBox.x,
        startVbY: this.viewBox.y,
        rect: svgRect,
        moved: false,
      };
      this.svg.setPointerCapture(e.pointerId);
    });

    this.svg.addEventListener("pointermove", (e) => {
      if (!this.dragState) return;
      const dxPx = e.clientX - this.dragState.startClientX;
      const dyPx = e.clientY - this.dragState.startClientY;
      if (Math.hypot(dxPx, dyPx) > 3) {
        this.dragState.moved = true;
      }
      const rect = this.dragState.rect || this.svg.getBoundingClientRect();
      if (this.dragState.type === "node") {
        const node = this.nodes.get(this.dragState.nodeId);
        if (node) {
          const pt = this._clientToSvg(e.clientX, e.clientY, rect);
          node.x = pt.x + this.dragState.offsetX;
          node.y = pt.y + this.dragState.offsetY;
          this._renderPositionsOnly();
        }
      } else if (this.dragState.type === "pan") {
        const scaleX = this.viewBox.w / Math.max(1, rect.width);
        const scaleY = this.viewBox.h / Math.max(1, rect.height);
        this.viewBox.x = this.dragState.startVbX - dxPx * scaleX;
        this.viewBox.y = this.dragState.startVbY - dyPx * scaleY;
        this._updateViewBox();
      }
    });

    const endDrag = (e, commitClick) => {
      if (!this.dragState) return;
      if (commitClick) {
        if (this.dragState.type === "node" && !this.dragState.moved) {
          this.selectNode(this.dragState.nodeId);
        } else if (this.dragState.type === "pan" && !this.dragState.moved) {
          this.selectNode(null);
        }
      }
      if (e && typeof e.pointerId === "number") {
        try {
          this.svg.releasePointerCapture(e.pointerId);
        } catch {
          // ignore if not captured
        }
      }
      this.dragState = null;
    };

    this.svg.addEventListener("pointerup", (e) => endDrag(e, true));
    this.svg.addEventListener("pointercancel", (e) => endDrag(e, false));
    this.svg.addEventListener("lostpointercapture", (e) => endDrag(e, false));

    this.svg.addEventListener("keydown", (e) => {
      const panStep = this.viewBox.w * 0.08;
      if (e.key === "ArrowLeft") {
        e.preventDefault();
        this._cancelViewBoxAnim();
        this.viewBox.x -= panStep;
        this._updateViewBox();
      } else if (e.key === "ArrowRight") {
        e.preventDefault();
        this._cancelViewBoxAnim();
        this.viewBox.x += panStep;
        this._updateViewBox();
      } else if (e.key === "ArrowUp") {
        e.preventDefault();
        this._cancelViewBoxAnim();
        this.viewBox.y -= panStep;
        this._updateViewBox();
      } else if (e.key === "ArrowDown") {
        e.preventDefault();
        this._cancelViewBoxAnim();
        this.viewBox.y += panStep;
        this._updateViewBox();
      } else if (e.key === "+" || e.key === "=") {
        e.preventDefault();
        this.zoomBy(0.84);
      } else if (e.key === "-" || e.key === "_") {
        e.preventDefault();
        this.zoomBy(1.18);
      } else if (e.key === "0") {
        e.preventDefault();
        this.fitToView();
      }
    });

    if (this.searchInput) {
      this.searchInput.addEventListener("input", () => {
        this.searchQuery = this.searchInput.value.trim().toLowerCase();
        this._applyHighlights();
      });
    }

    if (this.presetSelect) {
      this.presetSelect.addEventListener("change", () => {
        this.loadPreset(this.presetSelect.value);
      });
    }
  }

  setExecutor(execCypher) {
    this.execCypher = execCypher;
  }

  zoomBy(factor) {
    const cx = this.viewBox.x + this.viewBox.w / 2;
    const cy = this.viewBox.y + this.viewBox.h / 2;
    const w = Math.min(2600, Math.max(220, this.viewBox.w * factor));
    const h = Math.min(1800, Math.max(140, this.viewBox.h * factor));
    this._animateViewBoxTo({
      x: cx - w / 2,
      y: cy - h / 2,
      w,
      h,
    });
  }

  fitToView(animate = true) {
    const visible = [...this.nodes.values()].filter((n) => !this.hiddenLabels.has(n.primary));
    if (visible.length === 0) return;
    let minX = Infinity, maxX = -Infinity, minY = Infinity, maxY = -Infinity;
    for (const n of visible) {
      if (n.x < minX) minX = n.x;
      if (n.x > maxX) maxX = n.x;
      if (n.y < minY) minY = n.y;
      if (n.y > maxY) maxY = n.y;
    }
    const pad = 95;
    const w = Math.max(420, maxX - minX + pad * 2);
    const h = Math.max(300, maxY - minY + pad * 2);
    const target = {
      x: minX - pad - (w - (maxX - minX + pad * 2)) / 2,
      y: minY - pad - (h - (maxY - minY + pad * 2)) / 2,
      w,
      h,
    };
    if (animate) {
      this._animateViewBoxTo(target, 200);
    } else {
      this._cancelViewBoxAnim();
      this.viewBox = target;
      this._updateViewBox();
    }
  }

  loadPreset(presetKey = this.currentPreset) {
    if (!this.execCypher) return;
    this.pathEdgeIds.clear();
    this.currentPreset = presetKey in SUBGRAPH_PRESETS ? presetKey : "jurisdictions";
    if (this.presetSelect && this.presetSelect.value !== this.currentPreset) {
      this.presetSelect.value = this.currentPreset;
    }
    const cfg = SUBGRAPH_PRESETS[this.currentPreset];
    try {
      const res = this.execCypher(cfg.cypher, {});
      this._ingestRows(res.rows || [], false);
      this.selectedId = null;
      this.hiddenLabels.clear();
      this._runForceLayout();
      this.render();
      this.fitToView(false);
      this._renderInspector();
    } catch (err) {
      this.onError(err instanceof Error ? err.message : String(err));
    }
  }

  loadRulePath(path) {
    const nodes = new Map((path?.nodes || []).map((node) => [String(node.id), node]));
    const rows = (path?.relationships || []).map((edge) => {
      const source = nodes.get(String(edge.start_node));
      const target = nodes.get(String(edge.end_node));
      if (!source || !target) throw new Error("The selected graph path has missing nodes.");
      return {
        src: source.id, src_labels: source.labels, src_props: source.properties,
        dst: target.id, dst_labels: target.labels, dst_props: target.properties,
        rid: edge.id, rtype: edge.type, rprops: edge.properties,
      };
    });
    if (!rows.length) throw new Error("The selected graph path has no relationships.");
    this._ingestRows(rows, false);
    this.pathEdgeIds = new Set(rows.map((row) => String(row.rid)));
    this.selectedId = null;
    this.hoveredId = null;
    this.hiddenLabels.clear();
    this.searchQuery = "";
    if (this.searchInput) this.searchInput.value = "";
    this._runForceLayout();
    this.render();
    this.fitToView(false);
    this._renderInspector();
  }

  expandNode(nodeId) {
    if (!this.execCypher || nodeId == null) return;
    const node = this.nodes.get(String(nodeId));
    if (!node) return;
    const nid = Number(node.rawId);
    if (!Number.isFinite(nid)) return;

    try {
      const outRes = this.execCypher(
        `MATCH (a)-[r]->(b) WHERE id(a) = $nid
         RETURN id(a) AS src, labels(a) AS src_labels, properties(a) AS src_props,
                id(r) AS rid, type(r) AS rtype, properties(r) AS rprops,
                id(b) AS dst, labels(b) AS dst_labels, properties(b) AS dst_props`,
        { nid }
      );
      const inRes = this.execCypher(
        `MATCH (a)-[r]->(b) WHERE id(b) = $nid
         RETURN id(a) AS src, labels(a) AS src_labels, properties(a) AS src_props,
                id(r) AS rid, type(r) AS rtype, properties(r) AS rprops,
                id(b) AS dst, labels(b) AS dst_labels, properties(b) AS dst_props`,
        { nid }
      );
      this._ingestRows([...(outRes.rows || []), ...(inRes.rows || [])], true, {
        x: node.x,
        y: node.y,
      });
      this._runForceLayout(120, true);
      this.render();
      this._renderInspector();
    } catch (err) {
      this.onError(err instanceof Error ? err.message : String(err));
    }
  }

  _ingestRows(rows, merge = false, anchor = null) {
    if (!merge) {
      this.nodes.clear();
      this.edges = [];
    }
    const edgeKeys = new Set(this.edges.map((e) => e.key));
    const ax = anchor ? anchor.x : 0;
    const ay = anchor ? anchor.y : 0;

    const ensureNode = (rawId, labels, props) => {
      const id = String(rawId);
      if (!this.nodes.has(id)) {
        const primary = primaryLabel(labels);
        const angle = (this.nodes.size * 2.39996) % (Math.PI * 2);
        const rad = anchor ? 90 + (this.nodes.size % 4) * 30 : 80 + (this.nodes.size % 6) * 45;
        this.nodes.set(id, {
          id,
          rawId,
          labels: labels || [],
          primary,
          props: props || {},
          caption: nodeCaption({ id, primary, props: props || {} }),
          x: ax + Math.cos(angle) * rad,
          y: ay + Math.sin(angle) * rad,
        });
      }
      return this.nodes.get(id);
    };

    for (const row of rows) {
      const srcNode = ensureNode(row.src, row.src_labels, row.src_props);
      const dstNode = ensureNode(row.dst, row.dst_labels, row.dst_props);
      const key = `${row.rid ?? ""}:${srcNode.id}->${row.rtype}->${dstNode.id}`;
      if (!edgeKeys.has(key)) {
        edgeKeys.add(key);
        this.edges.push({
          key,
          id: String(row.rid ?? key),
          src: srcNode.id,
          dst: dstNode.id,
          type: String(row.rtype),
          props: row.rprops || {},
        });
      }
    }
  }

  _runForceLayout(iterations = 200, keepExisting = false) {
    const nodeList = [...this.nodes.values()];
    const n = nodeList.length;
    if (n === 0) return;

    const iters = n > 120 ? Math.min(iterations, 60) : iterations;
    if (!keepExisting) {
      nodeList.forEach((node, idx) => {
        const angle = (idx / Math.max(1, n)) * Math.PI * 2;
        const r = 140 + (idx % 4) * 55;
        node.x = Math.cos(angle) * r;
        node.y = Math.sin(angle) * r;
      });
    }

    const idxMap = new Map();
    for (let i = 0; i < n; i++) idxMap.set(nodeList[i].id, i);
    const edgeIdx = [];
    for (const e of this.edges) {
      const si = idxMap.get(e.src);
      const ti = idxMap.get(e.dst);
      if (si !== undefined && ti !== undefined) edgeIdx.push([si, ti]);
    }

    const repulsion = n > 80 ? 4800 : 7200;
    const springLen = n > 80 ? 115 : 135;
    const kSpring = 0.045;
    const damping = 0.82;
    const vx = new Float64Array(n);
    const vy = new Float64Array(n);
    const fx = new Float64Array(n);
    const fy = new Float64Array(n);

    for (let it = 0; it < iters; it++) {
      fx.fill(0);
      fy.fill(0);

      for (let i = 0; i < n; i++) {
        const a = nodeList[i];
        for (let j = i + 1; j < n; j++) {
          const b = nodeList[j];
          let dx = a.x - b.x;
          let dy = a.y - b.y;
          let dist2 = dx * dx + dy * dy;
          if (dist2 < 16) {
            dx = (i % 2 === 0 ? 1 : -1) * 4;
            dy = (j % 2 === 0 ? 1 : -1) * 4;
            dist2 = dx * dx + dy * dy;
          }
          const dist = Math.sqrt(dist2);
          const f = repulsion / dist2;
          const ux = (dx / dist) * f;
          const uy = (dy / dist) * f;
          fx[i] += ux;
          fy[i] += uy;
          fx[j] -= ux;
          fy[j] -= uy;
        }
      }

      for (let k = 0; k < edgeIdx.length; k++) {
        const [si, ti] = edgeIdx[k];
        const s = nodeList[si];
        const t = nodeList[ti];
        const dx = t.x - s.x;
        const dy = t.y - s.y;
        const dist = Math.max(1, Math.sqrt(dx * dx + dy * dy));
        const f = (dist - springLen) * kSpring;
        const ux = (dx / dist) * f;
        const uy = (dy / dist) * f;
        fx[si] += ux;
        fy[si] += uy;
        fx[ti] -= ux;
        fy[ti] -= uy;
      }

      for (let i = 0; i < n; i++) {
        const nd = nodeList[i];
        fx[i] -= nd.x * 0.015;
        fy[i] -= nd.y * 0.015;
        const nvx = (vx[i] + fx[i]) * damping;
        const nvy = (vy[i] + fy[i]) * damping;
        vx[i] = nvx;
        vy[i] = nvy;
        nd.x += Math.max(-28, Math.min(28, nvx));
        nd.y += Math.max(-28, Math.min(28, nvy));
      }
    }
  }

  relayout() {
    this._runForceLayout(220, false);
    this.render();
    this.fitToView();
  }

  selectNode(nodeId) {
    this.selectedId = nodeId ? String(nodeId) : null;
    this._applyHighlights();
    this._renderInspector();
  }

  render() {
    this.edgeLayer.innerHTML = "";
    this.nodeLayer.innerHTML = "";
    this._edgeEls = [];
    this._nodeEls = new Map();

    const visibleNodes = new Set();
    for (const node of this.nodes.values()) {
      if (!this.hiddenLabels.has(node.primary)) {
        visibleNodes.add(node.id);
      }
    }

    for (const edge of this.edges) {
      if (!visibleNodes.has(edge.src) || !visibleNodes.has(edge.dst)) continue;
      const g = document.createElementNS("http://www.w3.org/2000/svg", "g");
      g.setAttribute("class", "graph-edge");

      const line = document.createElementNS("http://www.w3.org/2000/svg", "line");
      line.setAttribute("class", "graph-edge__line");
      line.setAttribute("marker-end", "url(#arrow-normal)");

      const labelBg = document.createElementNS("http://www.w3.org/2000/svg", "rect");
      labelBg.setAttribute("class", "graph-edge__label-bg");
      labelBg.setAttribute("rx", "3");

      const label = document.createElementNS("http://www.w3.org/2000/svg", "text");
      label.setAttribute("class", "graph-edge__label");
      label.setAttribute("text-anchor", "middle");
      label.setAttribute("dominant-baseline", "central");
      label.textContent = edge.type;

      g.append(line, labelBg, label);
      this.edgeLayer.appendChild(g);
      this._edgeEls.push({ edge, g, line, labelBg, label });
    }

    for (const node of this.nodes.values()) {
      if (!visibleNodes.has(node.id)) continue;
      const palette = LABEL_COLORS[node.primary] || DEFAULT_COLOR;
      const g = document.createElementNS("http://www.w3.org/2000/svg", "g");
      g.setAttribute("class", "graph-node");
      g.setAttribute("data-node-id", node.id);
      g.setAttribute("tabindex", "0");
      g.setAttribute("role", "button");
      g.setAttribute("aria-label", `${node.primary}: ${node.caption}`);

      const circle = document.createElementNS("http://www.w3.org/2000/svg", "circle");
      circle.setAttribute("class", "graph-node__circle");
      circle.setAttribute("r", "20");
      circle.setAttribute("fill", palette.fill);
      circle.setAttribute("stroke", palette.stroke);
      circle.setAttribute("stroke-width", "2");

      const badge = document.createElementNS("http://www.w3.org/2000/svg", "text");
      badge.setAttribute("class", "graph-node__type");
      badge.setAttribute("text-anchor", "middle");
      badge.setAttribute("dominant-baseline", "central");
      badge.setAttribute("fill", palette.text);
      badge.textContent = NODE_ABBR[node.primary] || node.primary.slice(0, 3).toUpperCase();

      const caption = document.createElementNS("http://www.w3.org/2000/svg", "text");
      caption.setAttribute("class", "graph-node__caption");
      caption.setAttribute("y", "31");
      caption.setAttribute("text-anchor", "middle");
      caption.textContent = node.caption;

      g.append(circle, badge, caption);
      g.addEventListener("mouseenter", () => {
        this.hoveredId = node.id;
        this._applyHighlights();
      });
      g.addEventListener("mouseleave", () => {
        if (this.hoveredId === node.id) {
          this.hoveredId = null;
          this._applyHighlights();
        }
      });
      g.addEventListener("keydown", (e) => {
        if (e.key === "Enter" || e.key === " ") {
          e.preventDefault();
          e.stopPropagation();
          this.selectNode(node.id);
        }
      });

      this.nodeLayer.appendChild(g);
      this._nodeEls.set(node.id, g);
    }

    this._renderPositionsOnly();
    this._renderLegend();
    this._applyHighlights();
    if (this.statsEl) {
      this.statsEl.textContent = `${visibleNodes.size} nodes · ${this._edgeEls.length} edges`;
    }
  }

  _renderPositionsOnly() {
    for (const item of this._edgeEls) {
      const s = this.nodes.get(item.edge.src);
      const t = this.nodes.get(item.edge.dst);
      if (!s || !t) continue;
      item.line.setAttribute("x1", s.x.toFixed(1));
      item.line.setAttribute("y1", s.y.toFixed(1));
      item.line.setAttribute("x2", t.x.toFixed(1));
      item.line.setAttribute("y2", t.y.toFixed(1));

      const mx = (s.x + t.x) / 2;
      const my = (s.y + t.y) / 2;
      item.label.setAttribute("x", mx.toFixed(1));
      item.label.setAttribute("y", my.toFixed(1));

      const w = item.edge.type.length * 6.6 + 10;
      item.labelBg.setAttribute("x", (mx - w / 2).toFixed(1));
      item.labelBg.setAttribute("y", (my - 8).toFixed(1));
      item.labelBg.setAttribute("width", w.toFixed(1));
      item.labelBg.setAttribute("height", "16");
    }

    for (const [id, g] of this._nodeEls.entries()) {
      const node = this.nodes.get(id);
      if (!node) continue;
      g.setAttribute("transform", `translate(${node.x.toFixed(1)}, ${node.y.toFixed(1)})`);
    }
  }

  _applyHighlights() {
    const focusId = this.hoveredId || this.selectedId;
    const neighborIds = new Set();
    if (focusId) {
      neighborIds.add(focusId);
      for (const e of this.edges) {
        if (e.src === focusId) neighborIds.add(e.dst);
        if (e.dst === focusId) neighborIds.add(e.src);
      }
    }

    const q = this.searchQuery;
    const matchingIds = new Set();
    if (q) {
      for (const nd of this.nodes.values()) {
        const hay = `${nd.primary} ${nd.labels.join(" ")} ${nd.caption} ${JSON.stringify(nd.props)}`.toLowerCase();
        if (hay.includes(q)) matchingIds.add(nd.id);
      }
    }

    for (const [id, g] of this._nodeEls.entries()) {
      g.classList.toggle("is-selected", id === this.selectedId);
      const dimmed =
        (focusId && !neighborIds.has(id)) ||
        (!focusId && q && !matchingIds.has(id));
      g.classList.toggle("is-dimmed", Boolean(dimmed));
      g.classList.toggle("is-match", Boolean(q && matchingIds.has(id)));
    }

    for (const item of this._edgeEls) {
      const active = this.pathEdgeIds.has(item.edge.id) ||
        (focusId && (item.edge.src === focusId || item.edge.dst === focusId));
      const dimmed = focusId && !active;
      item.g.classList.toggle("is-highlighted", Boolean(active));
      item.g.classList.toggle("is-dimmed", Boolean(dimmed));
      item.line.setAttribute("marker-end", active ? "url(#arrow-highlight)" : "url(#arrow-normal)");
    }

    if (this.statsEl && this._nodeEls.size > 0) {
      if (q) {
        let visibleMatchCount = 0;
        for (const id of matchingIds) {
          if (this._nodeEls.has(id)) visibleMatchCount += 1;
        }
        this.statsEl.textContent =
          visibleMatchCount === 0
            ? "0 matching nodes"
            : `${visibleMatchCount} matching · ${this._nodeEls.size} nodes · ${this._edgeEls.length} edges`;
      } else {
        this.statsEl.textContent = `${this._nodeEls.size} nodes · ${this._edgeEls.length} edges`;
      }
    }
  }

  _renderLegend() {
    if (!this.legend) return;
    this.legend.innerHTML = "";
    const counts = new Map();
    for (const nd of this.nodes.values()) {
      counts.set(nd.primary, (counts.get(nd.primary) || 0) + 1);
    }

    for (const [label, count] of [...counts.entries()].sort((a, b) => b[1] - a[1])) {
      const palette = LABEL_COLORS[label] || DEFAULT_COLOR;
      const btn = document.createElement("button");
      btn.type = "button";
      btn.className = "graph-legend-chip";
      const hidden = this.hiddenLabels.has(label);
      btn.classList.toggle("is-off", hidden);
      btn.title = hidden ? `Show ${label} nodes` : `Hide ${label} nodes`;

      const dot = document.createElement("span");
      dot.className = "graph-legend-dot";
      dot.style.background = palette.fill;

      const text = document.createElement("span");
      text.textContent = `${label} (${count})`;

      btn.append(dot, text);
      btn.addEventListener("click", () => {
        if (this.hiddenLabels.has(label)) {
          this.hiddenLabels.delete(label);
        } else {
          this.hiddenLabels.add(label);
        }
        this.render();
      });
      this.legend.appendChild(btn);
    }
  }

  _renderInspector() {
    if (!this.inspector) return;
    this.inspector.innerHTML = "";
    if (!this.selectedId || !this.nodes.has(this.selectedId)) {
      const empty = document.createElement("div");
      empty.className = "graph-inspector__empty";
      empty.textContent = "Click any node to inspect its labels, properties, and relationships, or drag nodes to rearrange the graph.";
      this.inspector.appendChild(empty);
      return;
    }

    const node = this.nodes.get(this.selectedId);
    const header = document.createElement("div");
    header.className = "graph-inspector__header";

    const titleWrap = document.createElement("div");
    const labelsRow = document.createElement("div");
    labelsRow.className = "graph-inspector__labels";
    for (const lbl of node.labels) {
      const span = document.createElement("span");
      span.className = "badge badge--neutral";
      span.textContent = `:${lbl}`;
      labelsRow.appendChild(span);
    }
    const title = document.createElement("h3");
    title.className = "graph-inspector__title";
    title.textContent = node.caption;
    titleWrap.append(labelsRow, title);

    const expandBtn = document.createElement("button");
    expandBtn.type = "button";
    expandBtn.className = "btn btn--secondary btn--sm";
    expandBtn.textContent = "Expand 1-Hop";
    expandBtn.addEventListener("click", () => this.expandNode(node.id));

    header.append(titleWrap, expandBtn);
    this.inspector.appendChild(header);

    // Properties table
    const propKeys = Object.keys(node.props || {}).sort();
    if (propKeys.length > 0) {
      const propTitle = document.createElement("div");
      propTitle.className = "graph-inspector__sub";
      propTitle.textContent = "Properties";
      const dl = document.createElement("dl");
      dl.className = "graph-prop-list";
      for (const k of propKeys) {
        const dt = document.createElement("dt");
        dt.textContent = k;
        const dd = document.createElement("dd");
        const val = node.props[k];
        dd.textContent = typeof val === "object" ? JSON.stringify(val) : String(val);
        dl.append(dt, dd);
      }
      this.inspector.append(propTitle, dl);
    }

    // Connected relationships
    const connected = this.edges.filter((e) => e.src === node.id || e.dst === node.id);
    if (connected.length > 0) {
      const relTitle = document.createElement("div");
      relTitle.className = "graph-inspector__sub";
      relTitle.textContent = `Relationships (${connected.length})`;
      const ul = document.createElement("ul");
      ul.className = "graph-rel-list";
      for (const e of connected) {
        const isOut = e.src === node.id;
        const otherId = isOut ? e.dst : e.src;
        const other = this.nodes.get(otherId);
        const li = document.createElement("li");
        const btn = document.createElement("button");
        btn.type = "button";
        btn.className = "graph-rel-btn";
        btn.textContent = isOut
          ? `─[:${e.type}]→ ${other ? `${other.primary} (${other.caption})` : otherId}`
          : `←[:${e.type}]─ ${other ? `${other.primary} (${other.caption})` : otherId}`;
        btn.addEventListener("click", () => this.selectNode(otherId));
        li.appendChild(btn);
        ul.appendChild(li);
      }
      this.inspector.append(relTitle, ul);
    }
  }
}
