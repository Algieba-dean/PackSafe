/**
 * PackSafe Browser Relate WASM Workbench & Read-Only Query Console.
 *
 * Uses @relate/relate-wasm@1.5.0 vendored under ./vendor/relate-wasm/ and
 * shares parameterized Cypher queries from /src/engine/queries.json.
 */

import initWasm, { RelateDb } from "./vendor/relate-wasm/relate.js";
import { isWasmTrap } from "./vendor/relate-wasm/trap.js";
import {
  applySplitPack,
  checkItineraryCompliance,
  getTravelerInventory,
  hydrateDemoTrip,
  inspectSessionState,
  registerRuleWithEvidence,
} from "./engine.js";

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
       r.verified AS verified,
       r.override_mode AS override_mode,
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
  storeMeta: document.getElementById("store-meta"),
  globalStatusPill: document.getElementById("global-status-pill"),
  loadTiming: document.getElementById("load-timing"),
  statNodes: document.getElementById("stat-nodes"),
  statRels: document.getElementById("stat-rels"),
  labelList: document.getElementById("label-list"),
  presetList: document.getElementById("preset-list"),

  navCompliance: document.getElementById("nav-compliance"),
  navConsole: document.getElementById("nav-console"),
  panelCompliance: document.getElementById("panel-compliance"),
  panelConsole: document.getElementById("panel-console"),

  btnExportJson: document.getElementById("btn-export-json"),
  btnResetWasm: document.getElementById("btn-reset-wasm"),

  // Compliance View
  overallActionBadge: document.getElementById("overall-action-badge"),
  btnRefreshCompliance: document.getElementById("btn-refresh-compliance"),
  btnHydrateDemo: document.getElementById("btn-hydrate-demo"),
  complianceError: document.getElementById("compliance-error"),
  complianceEmpty: document.getElementById("compliance-empty"),
  complianceContent: document.getElementById("compliance-content"),
  selectItinerary: document.getElementById("select-itinerary"),
  selectTraveler: document.getElementById("select-traveler"),
  complianceTiming: document.getElementById("compliance-timing"),
  legsTableWrap: document.getElementById("legs-table-wrap"),
  aggViolationsWrap: document.getElementById("agg-violations-wrap"),
  aggViolationsList: document.getElementById("agg-violations-list"),
  advisoriesWrap: document.getElementById("advisories-wrap"),
  advisoriesList: document.getElementById("advisories-list"),
  decisionsTableWrap: document.getElementById("decisions-table-wrap"),

  // Split-Pack
  splitPackError: document.getElementById("split-pack-error"),
  splitPackResult: document.getElementById("split-pack-result"),
  splitPackEmpty: document.getElementById("split-pack-empty"),
  splitPackControls: document.getElementById("split-pack-controls"),
  inventoryTableWrap: document.getElementById("inventory-table-wrap"),
  splitPackForm: document.getElementById("split-pack-form"),
  spMode: document.getElementById("sp-mode"),
  spTargetBag: document.getElementById("sp-target-bag"),
  spUnit: document.getElementById("sp-unit"),
  spCompField: document.getElementById("sp-comp-field"),
  spComponent: document.getElementById("sp-component"),
  spQtyField: document.getElementById("sp-qty-field"),
  spQty: document.getElementById("sp-qty"),
  spRemainingHint: document.getElementById("sp-remaining-hint"),
  btnApplySplit: document.getElementById("btn-apply-split"),

  // Evidence Form
  btnPresetUnverified: document.getElementById("btn-preset-unverified"),
  btnPresetVerified: document.getElementById("btn-preset-verified"),
  evidenceError: document.getElementById("evidence-error"),
  evidenceResult: document.getElementById("evidence-result"),
  evidenceForm: document.getElementById("evidence-form"),
  evJurisdiction: document.getElementById("ev-jurisdiction"),
  evCategory: document.getElementById("ev-category"),
  evPlacement: document.getElementById("ev-placement"),
  evEnforcesScope: document.getElementById("ev-enforces-scope"),
  evAggScope: document.getElementById("ev-agg-scope"),
  evAction: document.getElementById("ev-action"),
  evMinVal: document.getElementById("ev-min-val"),
  evMaxVal: document.getElementById("ev-max-val"),
  evCatchAll: document.getElementById("ev-catch-all"),
  evVerify: document.getElementById("ev-verify"),
  evUrl: document.getElementById("ev-url"),
  evNotes: document.getElementById("ev-notes"),
  evQuote: document.getElementById("ev-quote"),
  btnSubmitEvidence: document.getElementById("btn-submit-evidence"),

  // Cypher Console
  cypherInput: document.getElementById("cypher-input"),
  paramsInput: document.getElementById("params-input"),
  btnRunQuery: document.getElementById("btn-run-query"),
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
let sharedQueries = null;
let activePresetId = PRESET_QUERIES[0].id;
let lastResult = null;
let lastCompliance = null;
let currentInventory = null;

function setBannerState(state, metaText) {
  dom.runtimeDot.className = `status-dot status-dot--${state}`;
  dom.storeMeta.textContent = metaText;
}

function setAlert(el, message) {
  if (!message) {
    el.textContent = "";
    el.hidden = true;
  } else {
    el.textContent = message;
    el.hidden = false;
  }
}

function actionBadgeClass(action) {
  if (action === "allow") return "badge--allow";
  if (action === "ban" || action === "VERIFY_OFFICIAL_PORTAL") return "badge--ban";
  if (action === "ADVISORY") return "badge--advisory";
  return "badge--approval";
}

function makeBadge(text, cls) {
  const span = document.createElement("span");
  span.className = `badge ${cls || actionBadgeClass(text)}`;
  span.textContent = text;
  return span;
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

function setMainPane(pane) {
  const isComp = pane === "compliance";
  dom.navCompliance.classList.toggle("is-active", isComp);
  dom.navCompliance.setAttribute("aria-selected", String(isComp));
  dom.navConsole.classList.toggle("is-active", !isComp);
  dom.navConsole.setAttribute("aria-selected", String(!isComp));
  dom.panelCompliance.hidden = !isComp;
  dom.panelConsole.hidden = isComp;
}

async function initStore() {
  const t0 = performance.now();
  setBannerState("loading", "Loading Relate WASM...");
  dom.btnRunQuery.disabled = true;
  dom.btnResetWasm.disabled = true;
  dom.btnExportJson.disabled = true;
  dom.btnRefreshCompliance.disabled = true;
  dom.btnSubmitEvidence.disabled = true;
  setAlert(dom.errorBox, "");
  setAlert(dom.complianceError, "");
  setAlert(dom.splitPackError, "");
  setAlert(dom.splitPackResult, "");
  setAlert(dom.evidenceError, "");
  setAlert(dom.evidenceResult, "");

  try {
    if (!wasmInitialized) {
      await initWasm();
      wasmInitialized = true;
    }

    const [rlRes, cypherRes, queriesRes] = await Promise.all([
      fetch(DEFAULT_DB_PATH),
      fetch(DEFAULT_SEED_CYPHER_PATH),
      fetch(SHARED_QUERIES_PATH),
    ]);

    if (!rlRes.ok) {
      throw new Error(`Failed to fetch ${DEFAULT_DB_PATH} (HTTP ${rlRes.status}). Serve from repo root.`);
    }
    if (!cypherRes.ok) {
      throw new Error(`Failed to fetch ${DEFAULT_SEED_CYPHER_PATH} (HTTP ${cypherRes.status}).`);
    }
    if (!queriesRes.ok) {
      throw new Error(`Failed to fetch ${SHARED_QUERIES_PATH} (HTTP ${queriesRes.status}).`);
    }

    const [rlBuf, seedScript, queriesJson] = await Promise.all([
      rlRes.arrayBuffer(),
      cypherRes.text(),
      queriesRes.json(),
    ]);
    sharedQueries = queriesJson;
    dom.globalStatusPill.textContent = `queries.json (${Object.keys(sharedQueries).length} queries)`;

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
    refreshComplianceAndInventory();

    dom.btnRunQuery.disabled = false;
    dom.btnResetWasm.disabled = false;
    dom.btnExportJson.disabled = false;
    dom.btnSubmitEvidence.disabled = false;

    runCurrentQuery();
  } catch (err) {
    setBannerState("error", "Load failed");
    const msg = err instanceof Error ? err.message : String(err);
    setAlert(dom.errorBox, msg);
    setAlert(dom.complianceError, msg);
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

function refreshComplianceAndInventory() {
  if (!db || !sharedQueries) return;
  const session = inspectSessionState(executeCypher);

  if (!session.hasActiveTrip) {
    lastCompliance = null;
    currentInventory = null;
    dom.complianceEmpty.hidden = false;
    dom.complianceContent.hidden = true;
    dom.btnHydrateDemo.hidden = false;
    dom.btnRefreshCompliance.disabled = true;
    dom.overallActionBadge.className = "badge badge--neutral";
    dom.overallActionBadge.textContent = "No active trip";
    dom.splitPackEmpty.hidden = false;
    dom.splitPackControls.hidden = true;
    return;
  }

  dom.complianceEmpty.hidden = true;
  dom.complianceContent.hidden = false;
  dom.btnHydrateDemo.hidden = true;
  dom.btnRefreshCompliance.disabled = false;
  dom.splitPackEmpty.hidden = true;
  dom.splitPackControls.hidden = false;

  const prevItin = dom.selectItinerary.value;
  const prevTrav = dom.selectTraveler.value;

  dom.selectItinerary.innerHTML = "";
  for (const it of session.itineraries) {
    const opt = document.createElement("option");
    opt.value = it.id;
    opt.textContent = `${it.id} — ${it.name || it.id}`;
    dom.selectItinerary.appendChild(opt);
  }
  if (prevItin && session.itineraries.some((i) => i.id === prevItin)) {
    dom.selectItinerary.value = prevItin;
  }

  dom.selectTraveler.innerHTML = "";
  for (const t of session.travelers) {
    const opt = document.createElement("option");
    opt.value = t.id;
    opt.textContent = `${t.id} — ${t.name || t.id}`;
    dom.selectTraveler.appendChild(opt);
  }
  if (prevTrav && session.travelers.some((t) => t.id === prevTrav)) {
    dom.selectTraveler.value = prevTrav;
  }

  evaluateSelectedTrip();
}

function evaluateSelectedTrip() {
  const itineraryId = dom.selectItinerary.value;
  const travelerId = dom.selectTraveler.value;
  if (!itineraryId || !travelerId) return;

  setAlert(dom.complianceError, "");
  try {
    const compliance = checkItineraryCompliance(
      executeCypher,
      sharedQueries,
      itineraryId,
      travelerId
    );
    lastCompliance = compliance;
    renderComplianceView(compliance);

    currentInventory = getTravelerInventory(executeCypher, sharedQueries, travelerId);
    renderInventoryAndSplitForm(currentInventory);
  } catch (err) {
    setAlert(dom.complianceError, err instanceof Error ? err.message : String(err));
  }
}

function renderComplianceView(compliance) {
  dom.overallActionBadge.className = `badge ${actionBadgeClass(compliance.overall_action)}`;
  dom.overallActionBadge.textContent = `Overall: ${compliance.overall_action}`;
  dom.complianceTiming.textContent = `${compliance.elapsed_ms} ms`;

  // 1. Legs & triggered scopes
  const scopesByLeg = new Map();
  for (const entry of compliance.triggered_scopes) {
    const key = `${entry.leg_order}|${entry.airport}`;
    if (!scopesByLeg.has(key)) scopesByLeg.set(key, []);
    scopesByLeg.get(key).push(`${entry.bag_type}: ${entry.scopes.join(", ") || "none"}`);
  }

  dom.legsTableWrap.innerHTML = "";
  const legTable = document.createElement("table");
  legTable.className = "data-table";
  legTable.innerHTML = `
    <thead>
      <tr>
        <th>Leg</th>
        <th>Flight</th>
        <th>Route</th>
        <th>Airline</th>
        <th>Transit</th>
        <th>Triggered ENFORCES.scope</th>
      </tr>
    </thead>
  `;
  const legBody = document.createElement("tbody");
  for (const leg of compliance.legs) {
    const tr = document.createElement("tr");
    const origScopes = (scopesByLeg.get(`${leg.leg_order}|${leg.origin}`) || []).join(" · ");
    const destScopes = (scopesByLeg.get(`${leg.leg_order}|${leg.destination}`) || []).join(" · ");
    const transitText = leg.transit_mode
      ? `${leg.transit_mode} (recheck=${Boolean(leg.recheck_baggage)})`
      : "Final arrival";

    const tdOrder = document.createElement("td");
    tdOrder.className = "cell-mono";
    tdOrder.textContent = String(leg.leg_order);

    const tdFlight = document.createElement("td");
    tdFlight.className = "cell-mono";
    tdFlight.textContent = String(leg.flight_no);

    const tdRoute = document.createElement("td");
    tdRoute.className = "cell-mono";
    tdRoute.textContent = `${leg.origin} → ${leg.destination}`;

    const tdAirline = document.createElement("td");
    tdAirline.className = "cell-mono";
    tdAirline.textContent = String(leg.airline);

    const tdTransit = document.createElement("td");
    tdTransit.textContent = transitText;

    const tdScopes = document.createElement("td");
    tdScopes.className = "cell-mono cell-wrap";
    tdScopes.textContent = `${leg.origin} [${origScopes}] → ${leg.destination} [${destScopes}]`;

    tr.append(tdOrder, tdFlight, tdRoute, tdAirline, tdTransit, tdScopes);
    legBody.appendChild(tr);
  }
  legTable.appendChild(legBody);
  dom.legsTableWrap.appendChild(legTable);

  // 2. Aggregation violations
  if (compliance.aggregation_violations.length > 0) {
    dom.aggViolationsWrap.hidden = false;
    dom.aggViolationsList.innerHTML = "";
    for (const v of compliance.aggregation_violations) {
      const div = document.createElement("div");
      div.className = "alert alert--error";
      div.textContent = `[${v.agg_scope}] ${v.reg_category} (${v.placement}): ${v.notes} (rule=${v.rule_id})`;
      dom.aggViolationsList.appendChild(div);
    }
  } else {
    dom.aggViolationsWrap.hidden = true;
  }

  // 3. Advisories (unverified rules)
  const uniqueAdv = new Map();
  for (const a of compliance.advisories) {
    if (!uniqueAdv.has(a.rule_id)) uniqueAdv.set(a.rule_id, a);
  }
  if (uniqueAdv.size > 0) {
    dom.advisoriesWrap.hidden = false;
    dom.advisoriesList.innerHTML = "";
    for (const a of uniqueAdv.values()) {
      const div = document.createElement("div");
      div.className = "alert alert--warn";
      const quote = a.evidence?.quote ? ` Quote: "${a.evidence.quote}"` : "";
      const url = a.evidence?.source_url ? ` (${a.evidence.source_url})` : "";
      div.textContent = `ADVISORY [${a.jurisdiction_code} · ${a.rule_id}]: ${a.notes || "Unverified claim"}${quote}${url}`;
      dom.advisoriesList.appendChild(div);
    }
  } else {
    dom.advisoriesWrap.hidden = true;
  }

  // 4. Decisions table
  dom.decisionsTableWrap.innerHTML = "";
  if (compliance.decisions.length === 0 && compliance.unresolved_items.length === 0) {
    dom.decisionsTableWrap.innerHTML = '<div class="empty-state">No compliance decisions generated.</div>';
    return;
  }

  const decTable = document.createElement("table");
  decTable.className = "data-table";
  decTable.innerHTML = `
    <thead>
      <tr>
        <th>Item / Component</th>
        <th>Bag</th>
        <th>Leg / Point</th>
        <th>Domain</th>
        <th>Action</th>
        <th>Rule &amp; Override</th>
        <th>Notes &amp; Evidence</th>
      </tr>
    </thead>
  `;
  const decBody = document.createElement("tbody");

  for (const d of compliance.decisions) {
    const tr = document.createElement("tr");
    const tdItem = document.createElement("td");
    tdItem.textContent = d.name;

    const tdBag = document.createElement("td");
    tdBag.className = "cell-mono";
    tdBag.textContent = `${d.placement} (${d.bag_id})`;

    const tdLeg = document.createElement("td");
    tdLeg.className = "cell-mono";
    tdLeg.textContent = d.leg_order ? `L${d.leg_order} ${d.airport}/${d.airline}` : "Itinerary";

    const tdDom = document.createElement("td");
    tdDom.className = "cell-mono";
    tdDom.textContent = `${d.domain} (${d.enforces_scope})`;

    const tdAction = document.createElement("td");
    tdAction.appendChild(makeBadge(d.action));

    const tdRule = document.createElement("td");
    tdRule.className = "cell-mono";
    tdRule.textContent = d.rule_id
      ? `${d.rule_id} [${d.source}${d.override_mode ? ` · ${d.override_mode}` : ""}]`
      : "—";

    const tdNotes = document.createElement("td");
    const evText =
      d.evidence && d.evidence.length > 0
        ? ` | Evidence: "${d.evidence[0].quote}"`
        : "";
    tdNotes.textContent = `${d.notes || ""}${evText}`;

    tr.append(tdItem, tdBag, tdLeg, tdDom, tdAction, tdRule, tdNotes);
    decBody.appendChild(tr);
  }

  for (const u of compliance.unresolved_items) {
    const tr = document.createElement("tr");
    const tdName = document.createElement("td");
    tdName.textContent = `Unresolved: ${u.unresolved_query}`;

    const tdBag = document.createElement("td");
    tdBag.className = "cell-mono";
    tdBag.textContent = `${u.placement} (${u.bag_id})`;

    const tdLeg = document.createElement("td");
    tdLeg.className = "cell-mono";
    tdLeg.textContent = "Itinerary";

    const tdDom = document.createElement("td");
    tdDom.className = "cell-mono";
    tdDom.textContent = "none";

    const tdAction = document.createElement("td");
    tdAction.appendChild(makeBadge(u.action));

    const tdRule = document.createElement("td");
    tdRule.className = "cell-mono";
    tdRule.textContent = "—";

    const tdNotes = document.createElement("td");
    tdNotes.textContent = "Unresolved item requires manual verification.";

    tr.append(tdName, tdBag, tdLeg, tdDom, tdAction, tdRule, tdNotes);
    decBody.appendChild(tr);
  }

  decTable.appendChild(decBody);
  dom.decisionsTableWrap.appendChild(decTable);
}

function renderInventoryAndSplitForm(inv) {
  dom.inventoryTableWrap.innerHTML = "";
  const table = document.createElement("table");
  table.className = "data-table";
  table.innerHTML = `
    <thead>
      <tr>
        <th>Unit ID</th>
        <th>Bag</th>
        <th>Target</th>
        <th>Qty / Val</th>
        <th>Attached Components</th>
      </tr>
    </thead>
  `;
  const tbody = document.createElement("tbody");
  for (const u of inv.units) {
    const tr = document.createElement("tr");
    const compText =
      u.components.length > 0
        ? u.components
            .map(
              (c) =>
                `${c.component_name} (rem=${c.remaining_qty}/${c.base_qty}, removable=${c.removable}, val=${c.unit_value ?? "—"})`
            )
            .join("; ")
        : u.parent_unit_id
        ? `Sub-unit of ${u.parent_unit_id}`
        : "Atomic";

    const tdId = document.createElement("td");
    tdId.className = "cell-mono";
    tdId.textContent = String(u.packed_unit_id);

    const tdBag = document.createElement("td");
    tdBag.className = "cell-mono";
    tdBag.textContent = `${u.bag_type} (${u.bag_id})`;

    const tdTarget = document.createElement("td");
    tdTarget.textContent = String(u.target_name || u.unresolved_query || "—");

    const tdQtyVal = document.createElement("td");
    tdQtyVal.className = "cell-mono";
    tdQtyVal.textContent = `${u.qty} / ${u.unit_value ?? "—"}`;

    const tdComp = document.createElement("td");
    tdComp.className = "cell-wrap";
    tdComp.textContent = compText;

    tr.append(tdId, tdBag, tdTarget, tdQtyVal, tdComp);
    tbody.appendChild(tr);
  }
  table.appendChild(tbody);
  dom.inventoryTableWrap.appendChild(table);

  // Populate Split-Pack selects
  const prevUnit = dom.spUnit.value;
  dom.spUnit.innerHTML = "";
  for (const u of inv.units) {
    const opt = document.createElement("option");
    opt.value = u.packed_unit_id;
    opt.textContent = `${u.packed_unit_id} — ${u.target_name || u.unresolved_query} [${u.bag_type}]`;
    dom.spUnit.appendChild(opt);
  }
  if (prevUnit && inv.units.some((u) => u.packed_unit_id === prevUnit)) {
    dom.spUnit.value = prevUnit;
  }

  dom.spTargetBag.innerHTML = "";
  for (const b of inv.bags) {
    const opt = document.createElement("option");
    opt.value = b.bag_id;
    opt.textContent = `${b.bag_id} (${b.bag_type})`;
    dom.spTargetBag.appendChild(opt);
  }

  syncSplitPackControls();
}

function syncSplitPackControls() {
  if (!currentInventory) return;
  const mode = dom.spMode.value;
  const isSplit = mode === "split";
  dom.spCompField.hidden = !isSplit;
  dom.spQtyField.hidden = !isSplit;

  const unit = currentInventory.units.find((u) => u.packed_unit_id === dom.spUnit.value);
  if (!unit) return;

  // Default target bag to a different bag if available
  const otherBag = currentInventory.bags.find((b) => b.bag_id !== unit.bag_id);
  if (otherBag && dom.spTargetBag.value === unit.bag_id) {
    dom.spTargetBag.value = otherBag.bag_id;
  }

  dom.spComponent.innerHTML = "";
  if (unit.components.length === 0) {
    const opt = document.createElement("option");
    opt.value = "";
    opt.textContent = "(No attached components — use mode='move')";
    dom.spComponent.appendChild(opt);
    dom.spRemainingHint.textContent = "0";
  } else {
    for (const c of unit.components) {
      const opt = document.createElement("option");
      opt.value = c.component_id;
      opt.textContent = `${c.component_name} (rem=${c.remaining_qty}, removable=${c.removable})`;
      dom.spComponent.appendChild(opt);
    }
    const selComp = unit.components.find((c) => c.component_id === dom.spComponent.value) || unit.components[0];
    dom.spRemainingHint.textContent = `${selComp.remaining_qty} (removable=${selComp.removable})`;
  }
}

function handleHydrateDemo() {
  if (!db || !sharedQueries) return;
  setAlert(dom.complianceError, "");
  try {
    hydrateDemoTrip(executeCypher, sharedQueries);
    refreshGraphStats();
    refreshComplianceAndInventory();
  } catch (err) {
    setAlert(dom.complianceError, err instanceof Error ? err.message : String(err));
  }
}

function handleSplitPackSubmit(e) {
  e.preventDefault();
  setAlert(dom.splitPackError, "");
  setAlert(dom.splitPackResult, "");

  try {
    const mode = dom.spMode.value;
    const packedUnitId = dom.spUnit.value;
    const targetBagId = dom.spTargetBag.value;
    const componentId = mode === "split" ? dom.spComponent.value || null : null;
    const splitQty = mode === "split" ? Number(dom.spQty.value) : null;

    const res = applySplitPack(executeCypher, sharedQueries, {
      mode,
      packedUnitId,
      targetBagId,
      componentId,
      splitQty,
    });

    if (res.status === "error") {
      setAlert(dom.splitPackError, res.error || "Split-Pack transaction rejected.");
      return;
    }

    setAlert(dom.splitPackResult, `Transaction committed: ${JSON.stringify(res)}`);
    refreshGraphStats();
    evaluateSelectedTrip();
  } catch (err) {
    setAlert(dom.splitPackError, err instanceof Error ? err.message : String(err));
  }
}

function fillEvidencePreset(kind) {
  setAlert(dom.evidenceError, "");
  setAlert(dom.evidenceResult, "");
  if (kind === "unverified") {
    dom.evJurisdiction.value = "CA";
    dom.evCategory.value = "liquid_aerosol_gel";
    dom.evPlacement.value = "carry_on";
    dom.evEnforcesScope.value = "security_airside";
    dom.evAggScope.value = "per_leg_bag";
    dom.evAction.value = "allow";
    dom.evMinVal.value = "";
    dom.evMaxVal.value = "";
    dom.evCatchAll.checked = true;
    dom.evVerify.checked = false;
    dom.evUrl.value = "https://forum.example.com/carry-on-liquids-rumor";
    dom.evNotes.value = "Unverified forum claim; must surface only as ADVISORY.";
    dom.evQuote.value = "Traveler reported 120ml bottle passed security without inspection.";
  } else {
    dom.evJurisdiction.value = "SQ";
    dom.evCategory.value = "lithium_battery";
    dom.evPlacement.value = "carry_on";
    dom.evEnforcesScope.value = "security_airside";
    dom.evAggScope.value = "per_leg_bag";
    dom.evAction.value = "airline_approval";
    dom.evMinVal.value = "0";
    dom.evMaxVal.value = "100";
    dom.evCatchAll.checked = false;
    dom.evVerify.checked = true;
    dom.evUrl.value = "https://www.singaporeair.com/en_uk/us/travel-info/baggage/baggage-restrictions/";
    dom.evNotes.value = "Verified carrier exception requiring airline approval.";
    dom.evQuote.value = "Carrier notice: spare lithium batteries require prior carrier notification on select routes.";
  }
}

function handleEvidenceSubmit(e) {
  e.preventDefault();
  setAlert(dom.evidenceError, "");
  setAlert(dom.evidenceResult, "");

  try {
    const minRaw = dom.evMinVal.value.trim();
    const maxRaw = dom.evMaxVal.value.trim();
    const res = registerRuleWithEvidence(executeCypher, sharedQueries, {
      verify: dom.evVerify.checked,
      evidence: {
        source_url: dom.evUrl.value.trim(),
        quote: dom.evQuote.value.trim(),
      },
      ruleSpec: {
        jurisdiction_code: dom.evJurisdiction.value.trim(),
        reg_category: dom.evCategory.value,
        placement: dom.evPlacement.value,
        enforces_scope: dom.evEnforcesScope.value,
        agg_scope: dom.evAggScope.value,
        action: dom.evAction.value,
        min_val: minRaw === "" ? null : Number(minRaw),
        max_val: maxRaw === "" ? null : Number(maxRaw),
        is_catch_all: dom.evCatchAll.checked,
        notes: dom.evNotes.value.trim() || null,
      },
    });

    setAlert(dom.evidenceResult, `Committed to WASM graph: ${JSON.stringify(res)}`);
    refreshGraphStats();
    evaluateSelectedTrip();
  } catch (err) {
    setAlert(dom.evidenceError, err instanceof Error ? err.message : String(err));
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
    return makeBadge(val);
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
  setAlert(dom.errorBox, "");
  const query = dom.cypherInput.value.trim();
  if (!query) {
    setAlert(dom.errorBox, "Enter a Cypher query to execute.");
    return;
  }
  if (hasWriteKeyword(query)) {
    setAlert(dom.errorBox, "Read-only console: write clauses (CREATE, MERGE, DELETE, SET, REMOVE, DROP) are disabled here. Use the Live Actions panel for controlled writes.");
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
      setAlert(dom.errorBox, `Invalid parameters JSON: ${err instanceof Error ? err.message : String(err)}`);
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
    setAlert(dom.errorBox, err instanceof Error ? err.message : String(err));
  }
}

function selectPreset(preset) {
  activePresetId = preset.id;
  dom.cypherInput.value = preset.cypher;
  dom.paramsInput.value = JSON.stringify(preset.params || {});
  for (const btn of dom.presetList.querySelectorAll(".preset-btn")) {
    btn.classList.toggle("is-active", btn.dataset.presetId === preset.id);
  }
  setMainPane("console");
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
    compliance_snapshot: lastCompliance,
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

dom.navCompliance.addEventListener("click", () => setMainPane("compliance"));
dom.navConsole.addEventListener("click", () => setMainPane("console"));
dom.btnRunQuery.addEventListener("click", runCurrentQuery);
dom.btnResetWasm.addEventListener("click", initStore);
dom.btnExportJson.addEventListener("click", exportSnapshotJson);
dom.btnRefreshCompliance.addEventListener("click", evaluateSelectedTrip);
dom.btnHydrateDemo.addEventListener("click", handleHydrateDemo);
dom.selectItinerary.addEventListener("change", evaluateSelectedTrip);
dom.selectTraveler.addEventListener("change", evaluateSelectedTrip);

dom.spMode.addEventListener("change", syncSplitPackControls);
dom.spUnit.addEventListener("change", syncSplitPackControls);
dom.spComponent.addEventListener("change", syncSplitPackControls);
dom.splitPackForm.addEventListener("submit", handleSplitPackSubmit);

dom.btnPresetUnverified.addEventListener("click", () => fillEvidencePreset("unverified"));
dom.btnPresetVerified.addEventListener("click", () => fillEvidencePreset("verified"));
dom.evidenceForm.addEventListener("submit", handleEvidenceSubmit);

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
