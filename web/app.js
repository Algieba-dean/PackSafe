/**
 * PackSafe Browser Relate WASM Loader & Read-Only Query Shell.
 *
 * Uses @relate/relate-wasm@1.5.0 vendored under ./vendor/relate-wasm/.
 * Note (T0.1): @relate/relate-wasm@1.5.0 supports in-memory RelateDb() and OPFS
 * RelateDb.open('opfs://...'), but does not expose a direct binary .rl mount API.
 * Per the T0.1 WASM Fallback Plan, we verify and fetch DEFAULT_DB_PATH over HTTP
 * and hydrate the in-memory RelateDb from the deterministic Cypher export.
 */

import initWasm, { RelateDb } from "./vendor/relate-wasm/relate.js";
import { isWasmTrap } from "./vendor/relate-wasm/trap.js";

// Single source of truth for the active store path (switch to "/store/packsafe.rl" on Day 3).
export const DEFAULT_DB_PATH = "/store/packsafe.seed.rl";
export const DEFAULT_SEED_CYPHER_PATH = "./seed/packsafe.seed.cypher";
export const SHARED_QUERIES_PATH = "/src/engine/queries.json";

const PRESET_QUERIES = [
  {
    id: "itinerary_topology",
    title: "Itinerary & Transit Topology",
    description: "Inspect FlightLeg sequence, airlines, airports, and Transit flags.",
    cypher: `MATCH (it:Itinerary)-[:HAS_LEG]->(leg:FlightLeg)
MATCH (leg)-[:DEPARTS]->(orig:Airport),
      (leg)-[:ARRIVES]->(dest:Airport),
      (leg)-[:OPERATED_BY]->(al:Airline)
OPTIONAL MATCH (leg)-[:CONNECTS_VIA]->(tr:Transit)-[:NEXT_LEG]->(next_leg:FlightLeg)
RETURN it.id AS itinerary_id,
       leg.leg_order AS leg_order,
       leg.flight_no AS flight_no,
       orig.code AS origin,
       dest.code AS destination,
       al.code AS airline,
       tr.mode AS transit_mode,
       tr.recheck_baggage AS recheck_baggage
ORDER BY leg.leg_order ASC`,
    params: {},
  },
  {
    id: "rule_tiers",
    title: "Jurisdiction RuleTier Matrix",
    description: "All enforced RuleTiers across Aviation Security and Geography/Customs.",
    cypher: `MATCH (j:Jurisdiction)-[e:ENFORCES]->(r:RuleTier)-[:APPLIES_TO]->(rc:RegCategory)
RETURN j.code AS jurisdiction,
       e.scope AS enforces_scope,
       rc.code AS category,
       r.placement AS placement,
       r.min_val AS min_val,
       r.max_val AS max_val,
       r.is_catch_all AS catch_all,
       r.action AS action,
       r.agg_scope AS agg_scope,
       r.source AS source
ORDER BY jurisdiction, category, placement, min_val`,
    params: {},
  },
  {
    id: "items_and_components",
    title: "Items & Removable Components",
    description: "Catalog items with attached components or direct RegCategory links.",
    cypher: `MATCH (i:Item)
OPTIONAL MATCH (i)-[rel:CONTAINS_COMPONENT]->(c:Component)-[:TRIGGERS_CATEGORY]->(crc:RegCategory)
OPTIONAL MATCH (i)-[:TRIGGERS_CATEGORY]->(irc:RegCategory)
RETURN i.id AS item_id,
       i.name AS item_name,
       i.category AS category,
       COALESCE(crc.code, irc.code) AS reg_category,
       c.name AS component,
       rel.removable AS removable,
       rel.qty AS comp_qty,
       rel.unit_value AS unit_value
ORDER BY i.id, c.id`,
    params: {},
  },
  {
    id: "fulltext_search",
    title: "Fulltext Item Lookup ($query)",
    description: "Run Relate built-in Fulltext search on Item name, description, and aliases.",
    cypher: `CALL db.index.fulltext.queryNodes('item_ft', $query) YIELD node, score
RETURN node.id AS item_id,
       node.name AS name,
       node.category AS category,
       node.aliases AS aliases,
       score AS score
ORDER BY score DESC
LIMIT 5`,
    params: { query: "drone" },
  },
];

const WRITE_KEYWORDS = /\b(CREATE|MERGE|DELETE|DETACH|SET|REMOVE|DROP)\b/i;

function hasWriteKeyword(query) {
  const stripped = query
    .replace(/\/\*[\s\S]*?\*\//g, " ")
    .replace(/\/\/[^\n]*/g, " ")
    .replace(/'(?:\\.|[^'\\])*'/g, "''")
    .replace(/"(?:\\.|[^"\\])*"/g, '""')
    .replace(/`(?:``|[^`])*`/g, "``");
  return WRITE_KEYWORDS.test(stripped);
}

const dom = {
  runtimeDot: document.getElementById("runtime-dot"),
  runtimeBannerText: document.getElementById("runtime-banner-text"),
  storeMeta: document.getElementById("store-meta"),
  loadTiming: document.getElementById("load-timing"),
  statNodes: document.getElementById("stat-nodes"),
  statRels: document.getElementById("stat-rels"),
  labelList: document.getElementById("label-list"),
  presetList: document.getElementById("preset-list"),
  cypherInput: document.getElementById("cypher-input"),
  paramsInput: document.getElementById("params-input"),
  btnRunQuery: document.getElementById("btn-run-query"),
  btnResetWasm: document.getElementById("btn-reset-wasm"),
  btnExportJson: document.getElementById("btn-export-json"),
  queryTiming: document.getElementById("query-timing"),
  errorBox: document.getElementById("error-box"),
  rowCountBadge: document.getElementById("row-count-badge"),
  tabTable: document.getElementById("tab-table"),
  tabJson: document.getElementById("tab-json"),
  resultsTableWrap: document.getElementById("results-table-wrap"),
  resultsJsonWrap: document.getElementById("results-json-wrap"),
};

let db = null;
let wasmInitialized = false;
let activePresetId = PRESET_QUERIES[0].id;
let lastResult = null;
let viewMode = "table";

function setBannerState(state, metaText) {
  dom.runtimeDot.className = `status-dot status-dot--${state}`;
  dom.storeMeta.textContent = metaText;
}

function showError(message) {
  dom.errorBox.textContent = message;
  dom.errorBox.hidden = false;
}

function clearError() {
  dom.errorBox.textContent = "";
  dom.errorBox.hidden = true;
}

function executeCypher(query, params = null) {
  if (!db) {
    throw new Error("Relate WASM database is not initialized.");
  }
  const paramsJson = params && Object.keys(params).length > 0 ? JSON.stringify(params) : null;
  let raw;
  try {
    raw = db.execute(query, paramsJson);
  } catch (err) {
    if (isWasmTrap(err)) {
      setBannerState("error", "WASM trapped — click Reload Store");
      throw new Error("Relate WASM encountered a runtime trap. Click 'Reload Store' to reinitialize.");
    }
    throw err;
  }
  const parsed = JSON.parse(raw);
  if (parsed.error) {
    throw new Error(parsed.error);
  }
  return parsed;
}

function formatBytes(bytes) {
  if (!Number.isFinite(bytes)) return "0 B";
  if (bytes < 1024) return `${bytes} B`;
  return `${(bytes / 1024).toFixed(1)} KB`;
}

async function initStore() {
  const t0 = performance.now();
  setBannerState("loading", "Loading Relate WASM...");
  dom.btnRunQuery.disabled = true;
  dom.btnResetWasm.disabled = true;
  dom.btnExportJson.disabled = true;
  clearError();

  try {
    if (!wasmInitialized) {
      await initWasm();
      wasmInitialized = true;
    }

    // Fetch both the canonical .rl file (verifying zero 404/CORS) and the deterministic Cypher hydration script.
    const [rlRes, cypherRes] = await Promise.all([
      fetch(DEFAULT_DB_PATH),
      fetch(DEFAULT_SEED_CYPHER_PATH),
    ]);

    if (!rlRes.ok) {
      throw new Error(`Failed to fetch ${DEFAULT_DB_PATH} (HTTP ${rlRes.status}). Serve from repo root.`);
    }
    if (!cypherRes.ok) {
      throw new Error(`Failed to fetch ${DEFAULT_SEED_CYPHER_PATH} (HTTP ${cypherRes.status}).`);
    }

    const [rlBuf, seedScript] = await Promise.all([rlRes.arrayBuffer(), cypherRes.text()]);

    if (db) {
      db.free();
    }
    db = new RelateDb(false);
    const envelopes = db.executeScript(seedScript, null);
    for (const raw of envelopes) {
      const env = JSON.parse(raw);
      if (env.error) {
        throw new Error(`Seed hydration error: ${env.error}`);
      }
    }

    const elapsedMs = Math.round(performance.now() - t0);
    dom.loadTiming.textContent = `${elapsedMs} ms`;
    setBannerState("ready", `${formatBytes(rlBuf.byteLength)} · Ready (${elapsedMs} ms)`);

    refreshGraphStats();
    dom.btnRunQuery.disabled = false;
    dom.btnResetWasm.disabled = false;
    dom.btnExportJson.disabled = false;

    // Run the currently selected preset query immediately
    runCurrentQuery();
  } catch (err) {
    setBannerState("error", "Load failed");
    showError(err instanceof Error ? err.message : String(err));
  }
}

function refreshGraphStats() {
  const nodeRes = executeCypher("MATCH (n) RETURN count(n) AS cnt");
  const relRes = executeCypher("MATCH ()-[r]->() RETURN count(r) AS cnt");
  const lblRes = executeCypher(
    "MATCH (n) UNWIND labels(n) AS lbl RETURN lbl, count(*) AS cnt ORDER BY cnt DESC, lbl ASC"
  );

  dom.statNodes.textContent = String(nodeRes.rows[0]?.cnt ?? 0);
  dom.statRels.textContent = String(relRes.rows[0]?.cnt ?? 0);

  dom.labelList.innerHTML = "";
  if (lblRes.rows.length === 0) {
    dom.labelList.innerHTML = '<li class="label-list__empty">No nodes in graph</li>';
    return;
  }

  for (const row of lblRes.rows) {
    const li = document.createElement("li");
    li.className = "label-list__item";
    const nameSpan = document.createElement("span");
    nameSpan.className = "label-list__name";
    nameSpan.textContent = `:${row.lbl}`;
    const countSpan = document.createElement("span");
    countSpan.className = "label-list__count";
    countSpan.textContent = String(row.cnt);
    li.append(nameSpan, countSpan);
    dom.labelList.appendChild(li);
  }
}

function renderCellValue(colName, val) {
  if (val === null || val === undefined) {
    const span = document.createElement("span");
    span.className = "cell-null";
    span.textContent = "null";
    return span;
  }
  if (colName === "action" && typeof val === "string") {
    const badge = document.createElement("span");
    const cls =
      val === "allow"
        ? "badge--allow"
        : val === "ban"
        ? "badge--ban"
        : "badge--approval";
    badge.className = `badge ${cls}`;
    badge.textContent = val;
    return badge;
  }
  if (Array.isArray(val) || typeof val === "object") {
    const span = document.createElement("span");
    span.className = "cell-mono";
    span.textContent = JSON.stringify(val);
    return span;
  }
  const span = document.createElement("span");
  if (typeof val === "number" || colName.endsWith("_id") || colName === "jurisdiction" || colName === "category") {
    span.className = "cell-mono";
  }
  span.textContent = typeof val === "number" && !Number.isInteger(val) ? val.toFixed(4) : String(val);
  return span;
}

function renderResults(result) {
  lastResult = result;
  const rows = result.rows || [];
  const cols = result.columns || [];
  dom.rowCountBadge.textContent = `${rows.length} ${rows.length === 1 ? "row" : "rows"}`;

  dom.resultsJsonWrap.textContent = JSON.stringify(
    { columns: cols, rows, stats: result.stats ?? null },
    null,
    2
  );

  dom.resultsTableWrap.innerHTML = "";
  if (rows.length === 0) {
    const empty = document.createElement("div");
    empty.className = "empty-state";
    empty.textContent = "Query returned 0 rows.";
    dom.resultsTableWrap.appendChild(empty);
    return;
  }

  const table = document.createElement("table");
  table.className = "data-table";
  const thead = document.createElement("thead");
  const headRow = document.createElement("tr");
  for (const col of cols) {
    const th = document.createElement("th");
    th.textContent = col;
    headRow.appendChild(th);
  }
  thead.appendChild(headRow);

  const tbody = document.createElement("tbody");
  for (const row of rows) {
    const tr = document.createElement("tr");
    for (const col of cols) {
      const td = document.createElement("td");
      td.appendChild(renderCellValue(col, row[col]));
      tr.appendChild(td);
    }
    tbody.appendChild(tr);
  }

  table.append(thead, tbody);
  dom.resultsTableWrap.appendChild(table);
}

function runCurrentQuery() {
  clearError();
  const query = dom.cypherInput.value.trim();
  if (!query) {
    showError("Enter a Cypher query to execute.");
    return;
  }
  if (hasWriteKeyword(query)) {
    showError("Read-only shell: write clauses (CREATE, MERGE, DELETE, SET, REMOVE, DROP) are disabled.");
    return;
  }

  let params = {};
  const rawParams = dom.paramsInput.value.trim();
  if (rawParams) {
    try {
      params = JSON.parse(rawParams);
      if (params === null || typeof params !== "object" || Array.isArray(params)) {
        throw new Error("Parameters must be a JSON object.");
      }
    } catch (err) {
      showError(`Invalid parameters JSON: ${err instanceof Error ? err.message : String(err)}`);
      return;
    }
  }

  const t0 = performance.now();
  try {
    const res = executeCypher(query, params);
    const ms = (performance.now() - t0).toFixed(1);
    dom.queryTiming.textContent = `${ms} ms`;
    renderResults(res);
  } catch (err) {
    showError(err instanceof Error ? err.message : String(err));
  }
}

function selectPreset(preset) {
  activePresetId = preset.id;
  dom.cypherInput.value = preset.cypher;
  dom.paramsInput.value = JSON.stringify(preset.params || {});
  for (const btn of dom.presetList.querySelectorAll(".preset-btn")) {
    btn.classList.toggle("is-active", btn.dataset.presetId === preset.id);
  }
  if (db) {
    runCurrentQuery();
  }
}

function renderPresets() {
  dom.presetList.innerHTML = "";
  for (const preset of PRESET_QUERIES) {
    const btn = document.createElement("button");
    btn.type = "button";
    btn.className = "preset-btn";
    btn.dataset.presetId = preset.id;
    if (preset.id === activePresetId) {
      btn.classList.add("is-active");
    }

    const title = document.createElement("span");
    title.className = "preset-btn__title";
    title.textContent = preset.title;

    const desc = document.createElement("span");
    desc.className = "preset-btn__desc";
    desc.textContent = preset.description;

    btn.append(title, desc);
    btn.addEventListener("click", () => selectPreset(preset));
    dom.presetList.appendChild(btn);
  }
  const initial = PRESET_QUERIES[0];
  dom.cypherInput.value = initial.cypher;
  dom.paramsInput.value = JSON.stringify(initial.params || {});
}

function setViewMode(mode) {
  viewMode = mode;
  const isTable = mode === "table";
  dom.tabTable.classList.toggle("is-active", isTable);
  dom.tabTable.setAttribute("aria-selected", String(isTable));
  dom.tabJson.classList.toggle("is-active", !isTable);
  dom.tabJson.setAttribute("aria-selected", String(!isTable));
  dom.resultsTableWrap.hidden = !isTable;
  dom.resultsJsonWrap.hidden = isTable;
}

function exportSnapshotJson() {
  if (!db) return;
  const nodes = executeCypher("MATCH (n) RETURN labels(n) AS labels, properties(n) AS properties");
  const rels = executeCypher(
    "MATCH (a)-[r]->(b) RETURN labels(a) AS from_labels, a.id AS from_id, a.code AS from_code, type(r) AS type, properties(r) AS properties, labels(b) AS to_labels, b.id AS to_id, b.code AS to_code"
  );
  const payload = {
    exported_at: new Date().toISOString(),
    source_store: DEFAULT_DB_PATH,
    nodes: nodes.rows,
    relationships: rels.rows,
    last_query_result: lastResult,
  };
  const blob = new Blob([JSON.stringify(payload, null, 2)], { type: "application/json" });
  const url = URL.createObjectURL(blob);
  const a = document.createElement("a");
  a.href = url;
  a.download = "packsafe-wasm-snapshot.json";
  a.click();
  URL.revokeObjectURL(url);
}

dom.btnRunQuery.addEventListener("click", runCurrentQuery);
dom.btnResetWasm.addEventListener("click", initStore);
dom.btnExportJson.addEventListener("click", exportSnapshotJson);
dom.tabTable.addEventListener("click", () => setViewMode("table"));
dom.tabJson.addEventListener("click", () => setViewMode("json"));
dom.cypherInput.addEventListener("keydown", (e) => {
  if ((e.ctrlKey || e.metaKey) && e.key === "Enter") {
    e.preventDefault();
    runCurrentQuery();
  }
});

renderPresets();
initStore();
