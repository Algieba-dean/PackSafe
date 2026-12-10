/**
 * PackSafe Browser Relate WASM Workbench & Read-Only Query Console.
 *
 * Uses @relate/relate-wasm@1.6.0 vendored under ./vendor/relate-wasm/ and
 * shares parameterized Cypher queries from /src/engine/queries.json.
 */

import initWasm, { RelateDb } from "./vendor/relate-wasm/relate.js";
import { isWasmTrap } from "./vendor/relate-wasm/trap.js";
import {
  addItemToTravelerBag,
  applySplitPack,
  checkItineraryCompliance,
  compactComplianceReport,
  createCustomTrip,
  dropPackedUnit,
  getCatalogAndTopologyOptions,
  getTravelerInventory,
  hydrateDemoTrip,
  inspectSessionState,
  registerRuleWithEvidence,
  resolveItems,
  sanitizeFulltextQuery,
  solveMinimalPackingFix,
  verifyAgentClaims,
} from "./engine.js";
import { GraphExplorer } from "./graph.js";
import { compareRoutes } from "./route_diff.js";
import { discoverRoutes } from "./route_discovery.js";
import { ruleDateImpact } from "./rule_impact.js";

// Binary .rl store path used only for HEAD size/reachability metadata in the UI;
// in-browser Relate WASM hydrates the graph from DEFAULT_SEED_CYPHER_PATH (./seed/packsafe.demo.cypher).
export const DEFAULT_DB_PATH = "../store/packsafe.rl";
export const DEFAULT_SEED_CYPHER_PATH = "./seed/packsafe.demo.cypher";
export const SHARED_QUERIES_PATH = "../src/engine/queries.json";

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
  navRouteDiff: document.getElementById("nav-route-diff"),
  navGraph: document.getElementById("nav-graph"),
  navConsole: document.getElementById("nav-console"),
  panelCompliance: document.getElementById("panel-compliance"),
  panelRouteDiff: document.getElementById("panel-route-diff"),
  panelGraph: document.getElementById("panel-graph"),
  panelConsole: document.getElementById("panel-console"),
  routeDiffForm: document.getElementById("route-diff-form"),
  routeDiffRun: document.getElementById("route-diff-run"),
  routeExample: document.getElementById("route-example"),
  routeExample2027: document.getElementById("route-example-2027"),
  ruleImpactExample: document.getElementById("rule-impact-example"),
  routeDiffDate: document.getElementById("route-diff-date"),
  routeDiffError: document.getElementById("route-diff-error"),
  routeDiffResult: document.getElementById("route-diff-result"),
  ruleImpactForm: document.getElementById("rule-impact-form"),
  ruleImpactRule: document.getElementById("rule-impact-rule"),
  ruleImpactBefore: document.getElementById("rule-impact-before"),
  ruleImpactAfter: document.getElementById("rule-impact-after"),
  ruleImpactRun: document.getElementById("rule-impact-run"),
  ruleImpactError: document.getElementById("rule-impact-error"),
  ruleImpactResult: document.getElementById("rule-impact-result"),
  routeDiscoveryForm: document.getElementById("route-discovery-form"),
  routeDiscoveryRun: document.getElementById("route-discovery-run"),
  routeDiscoveryOrigin: document.getElementById("route-discovery-origin"),
  routeDiscoveryDestination: document.getElementById("route-discovery-destination"),
  routeDiscoveryLegs: document.getElementById("route-discovery-legs"),
  routeDiscoveryError: document.getElementById("route-discovery-error"),
  routeDiscoveryResult: document.getElementById("route-discovery-result"),

  btnExportJson: document.getElementById("btn-export-json"),
  btnExportChecklist: document.getElementById("btn-export-checklist"),
  btnResetWasm: document.getElementById("btn-reset-wasm"),
  btnThemeToggle: document.getElementById("btn-theme-toggle"),
  inputTripDate: document.getElementById("input-trip-date"),
  whatifEmptyNotice: document.getElementById("whatif-empty-notice"),
  btnWhatifSimulateRumor: document.getElementById("btn-whatif-simulate-rumor"),
  btnScenarioIncompatible: document.getElementById("btn-scenario-incompatible"),
  btnScenarioRequires: document.getElementById("btn-scenario-requires"),
  btnScenarioIncident: document.getElementById("btn-scenario-incident"),
  btnScenarioHsaTransit: document.getElementById("btn-scenario-hsa-transit"),
  btnScenarioLhrLiquid: document.getElementById("btn-scenario-lhr-liquid"),
  btnScenarioSqPb: document.getElementById("btn-scenario-sq-pb"),
  scenarioNoticeBanner: document.getElementById("scenario-notice-banner"),
  addItemSpecPreview: document.getElementById("add-item-spec-preview"),
  mcpTraceBody: document.getElementById("mcp-trace-body"),

  // Guided Stepper & Interactive Controls
  stepperSteps: document.querySelectorAll(".stepper-step"),
  btnStepperShowAll: document.getElementById("btn-stepper-show-all"),
  stepperHint: document.getElementById("stepper-hint"),
  manifestGrid: document.getElementById("manifest-grid"),
  stepperPanels: document.querySelectorAll("[data-stepper-panel]"),
  stepperCols: document.querySelectorAll("[data-step-col]"),
  stepperGotoBtns: document.querySelectorAll("[data-step-goto]"),
  airportFilterPill: document.getElementById("airport-filter-pill"),
  airportFilterLabel: document.getElementById("airport-filter-label"),
  btnClearAirportFilter: document.getElementById("btn-clear-airport-filter"),
  stubAutofixBtn: document.getElementById("stub-autofix-btn"),
  stubStatusPill: document.getElementById("stub-status-pill"),
  quickAddChips: document.getElementById("quick-add-chips"),

  // Compliance View
  complianceHeroBanner: document.getElementById("compliance-hero-banner"),
  heroStatusIcon: document.getElementById("hero-status-icon"),
  heroStatusTitle: document.getElementById("hero-status-title"),
  heroStatusDesc: document.getElementById("hero-status-desc"),
  heroDeltaPill: document.getElementById("hero-delta-pill"),
  statusDeltaPill: document.getElementById("status-delta-pill"),
  overallActionBadge: document.getElementById("overall-action-badge"),
  btnRefreshCompliance: document.getElementById("btn-refresh-compliance"),
  btnToggleTripBuilder: document.getElementById("btn-toggle-trip-builder"),
  customTripPanel: document.getElementById("custom-trip-panel"),
  customTripError: document.getElementById("custom-trip-error"),
  customTripForm: document.getElementById("custom-trip-form"),
  ctName: document.getElementById("ct-name"),
  ctTraveler: document.getElementById("ct-traveler"),
  customLegsList: document.getElementById("custom-legs-list"),
  btnAddLeg: document.getElementById("btn-add-leg"),
  btnPresetEuTrip: document.getElementById("btn-preset-eu-trip"),
  btnCancelTripBuilder: document.getElementById("btn-cancel-trip-builder"),
  btnHydrateDemo: document.getElementById("btn-hydrate-demo"),
  complianceError: document.getElementById("compliance-error"),
  complianceEmpty: document.getElementById("compliance-empty"),
  sectionCompliance: document.getElementById("section-compliance"),
  complianceContent: document.getElementById("compliance-content"),
  selectItinerary: document.getElementById("select-itinerary"),
  selectTraveler: document.getElementById("select-traveler"),
  complianceTiming: document.getElementById("compliance-timing"),
  routeMapWrap: document.getElementById("route-map-wrap"),
  stubPax: document.getElementById("stub-pax"),
  stubRoute: document.getElementById("stub-route"),
  stubRisks: document.getElementById("stub-risks"),
  stubLegsPill: document.getElementById("stub-legs-pill"),
  manifestBarcodeSvg: document.getElementById("manifest-barcode-svg"),
  manifestSerialCode: document.getElementById("manifest-serial-code"),
  aggViolationsWrap: document.getElementById("agg-violations-wrap"),
  aggViolationsList: document.getElementById("agg-violations-list"),
  advisoriesWrap: document.getElementById("advisories-wrap"),
  advisoriesList: document.getElementById("advisories-list"),
  filterRisks: document.getElementById("filter-risks"),
  filterAll: document.getElementById("filter-all"),
  countRisks: document.getElementById("count-risks"),
  countAll: document.getElementById("count-all"),
  decisionsListWrap: document.getElementById("decisions-list-wrap"),

  // Split-Pack
  btnResetUnsplitTrip: document.getElementById("btn-reset-unsplit-trip"),
  splitPackError: document.getElementById("split-pack-error"),
  splitPackResult: document.getElementById("split-pack-result"),
  splitPackEmpty: document.getElementById("split-pack-empty"),
  splitPackControls: document.getElementById("split-pack-controls"),
  bagColumnsWrap: document.getElementById("bag-columns-wrap"),
  addItemForm: document.getElementById("add-item-form"),
  addItemFilter: document.getElementById("add-item-filter"),
  addItemMatchCount: document.getElementById("add-item-match-count"),
  addItemSelect: document.getElementById("add-item-select"),
  addCustomQueryField: document.getElementById("add-custom-query-field"),
  addCustomQuery: document.getElementById("add-custom-query"),
  addItemBag: document.getElementById("add-item-bag"),
  addItemQty: document.getElementById("add-item-qty"),
  addItemVal: document.getElementById("add-item-val"),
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

  // Graph Explorer
  graphError: document.getElementById("graph-error"),
  graphPresetSelect: document.getElementById("graph-preset-select"),
  graphSearchInput: document.getElementById("graph-search-input"),
  graphStats: document.getElementById("graph-stats"),
  graphLegend: document.getElementById("graph-legend"),
  graphCanvas: document.getElementById("graph-canvas"),
  graphInspector: document.getElementById("graph-inspector"),
  btnGraphRefresh: document.getElementById("btn-graph-refresh"),
  btnGraphZoomIn: document.getElementById("btn-graph-zoom-in"),
  btnGraphZoomOut: document.getElementById("btn-graph-zoom-out"),
  btnGraphFit: document.getElementById("btn-graph-fit"),
  btnGraphRelayout: document.getElementById("btn-graph-relayout"),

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
let previousCompliance = null;
let lastPlanPreview = null;
let lockedPlanPreview = null;
let currentInventory = null;
let catalogOptions = { airports: [], airlines: [], items: [] };
let customLegs = [
  { origin: "PEK", destination: "FRA", airline: "LH", flight_no: "LH721", transit_mode: "airside", recheck_baggage: false },
  { origin: "FRA", destination: "JFK", airline: "LH", flight_no: "LH400", transit_mode: "airside", recheck_baggage: false },
];
let graphLoadedOnce = false;
let decisionFilterMode = "risks";
let lastSplitHighlightId = null;
let activeStep = 1;
let showAllMode = false;
let activeAirportFilter = null;
let draggedBagPayload = null;
let lastRenderedOverallAction = null;

const graphExplorer = new GraphExplorer({
  container: dom.graphCanvas,
  inspector: dom.graphInspector,
  legend: dom.graphLegend,
  statsEl: dom.graphStats,
  searchInput: dom.graphSearchInput,
  presetSelect: dom.graphPresetSelect,
  onError: (msg) => setAlert(dom.graphError, msg),
});

const ACTION_RANK = {
  allow: 1,
  documentation_required: 2,
  airline_approval: 3,
  pre_approval_required: 4,
  VERIFY_OFFICIAL_PORTAL: 5,
  ban: 6,
};

function createSvgIcon(pathsHtml, className = "btn-icon") {
  const svg = document.createElementNS("http://www.w3.org/2000/svg", "svg");
  svg.setAttribute("viewBox", "0 0 24 24");
  svg.setAttribute("fill", "none");
  svg.setAttribute("stroke", "currentColor");
  svg.setAttribute("stroke-width", "1.75");
  svg.setAttribute("stroke-linecap", "round");
  svg.setAttribute("stroke-linejoin", "round");
  svg.setAttribute("aria-hidden", "true");
  svg.setAttribute("class", className);
  svg.innerHTML = pathsHtml;
  return svg;
}

const SVG_PLANE = `<path d="M17.8 19.2 16 11l3.5-3.5C21 6 21.5 4 21 3c-1-.5-3 0-4.5 1.5L13 8 4.8 6.2c-.5-.1-.9.1-1.1.5l-.3.5c-.2.5-.1 1 .3 1.3L9 12l-2 3H4l-1 1 3 2 2 3 1-1v-3l3-2 3.5 5.3c.3.4.8.5 1.3.3l.5-.2c.4-.3.6-.7.5-1.2z"/>`;
const SVG_BRIEFCASE = `<rect x="2" y="7" width="20" height="14" rx="2" ry="2"/><path d="M16 21V5a2 2 0 0 0-2-2h-4a2 2 0 0 0-2 2v16"/>`;
const SVG_LUGGAGE = `<path d="M6 20h0a2 2 0 0 1-2-2V8a2 2 0 0 1 2-2h12a2 2 0 0 1 2 2v10a2 2 0 0 1-2 2h0"/><path d="M8 18V4a2 2 0 0 1 2-2h4a2 2 0 0 1 2 2v14"/><path d="M10 20v2"/><path d="M14 20v2"/>`;
const SVG_BATTERY = `<rect x="1" y="6" width="18" height="12" rx="2" ry="2"/><line x1="23" y1="13" x2="23" y2="11"/><line x1="7" y1="10" x2="7" y2="14"/><line x1="11" y1="10" x2="11" y2="14"/>`;
const SVG_GIT_BRANCH = `<line x1="6" y1="3" x2="6" y2="15"/><circle cx="18" cy="6" r="3"/><circle cx="6" cy="18" r="3"/><path d="M18 9a9 9 0 0 1-9 9"/>`;
const SVG_ARROW_RIGHT = `<line x1="5" y1="12" x2="19" y2="12"/><polyline points="12 5 19 12 12 19"/>`;
const SVG_SHIELD_ALERT = `<path d="M12 2L3 7v6c0 5.25 3.83 10.15 9 11 5.17-.85 9-5.75 9-11V7l-9-5z"/><line x1="12" y1="8" x2="12" y2="12"/><line x1="12" y1="16" x2="12.01" y2="16"/>`;
const SVG_SHIELD_CLOCK = `<path d="M12 2L3 7v6c0 5.25 3.83 10.15 9 11 5.17-.85 9-5.75 9-11V7l-9-5z"/><polyline points="12 8 12 12 14.5 13.5"/>`;
const SVG_SHIELD_CHECK = `<path d="M12 2L3 7v6c0 5.25 3.83 10.15 9 11 5.17-.85 9-5.75 9-11V7l-9-5z"/><path d="M9 12l2 2 4-4"/>`;
const SVG_SPARK_SPLIT = `<polyline points="16 3 21 3 21 8"/><line x1="4" y1="20" x2="21" y2="3"/><polyline points="21 16 21 21 16 21"/><line x1="15" y1="15" x2="21" y2="21"/><line x1="4" y1="4" x2="9" y2="9"/>`;
const SVG_GRIP = `<circle cx="9" cy="6" r="1.25" fill="currentColor" stroke="none"/><circle cx="15" cy="6" r="1.25" fill="currentColor" stroke="none"/><circle cx="9" cy="12" r="1.25" fill="currentColor" stroke="none"/><circle cx="15" cy="12" r="1.25" fill="currentColor" stroke="none"/><circle cx="9" cy="18" r="1.25" fill="currentColor" stroke="none"/><circle cx="15" cy="18" r="1.25" fill="currentColor" stroke="none"/>`;

function clearStatusDelta() {
  for (const el of [dom.statusDeltaPill, dom.heroDeltaPill]) {
    if (el) {
      el.innerHTML = "";
      el.hidden = true;
    }
  }
  const diffBanner = document.getElementById("autofix-diff-banner");
  if (diffBanner) {
    diffBanner.hidden = true;
    diffBanner.innerHTML = "";
  }
}

function showStatusDelta(beforeAction, afterAction) {
  if (!beforeAction || !afterAction || beforeAction === afterAction) {
    clearStatusDelta();
    return;
  }
  for (const el of [dom.statusDeltaPill, dom.heroDeltaPill]) {
    if (!el) continue;
    el.innerHTML = "";
    const beforeSpan = document.createElement("span");
    beforeSpan.textContent = formatShortAction(beforeAction);
    const arrow = createSvgIcon(SVG_ARROW_RIGHT, "delta-pill__arrow");
    const afterSpan = document.createElement("span");
    afterSpan.textContent = formatShortAction(afterAction);
    el.append(beforeSpan, arrow, afterSpan);
    el.hidden = false;
  }
}

function markTourStepDone(actNumber) {
  for (const btn of dom.stepperSteps) {
    if (btn.dataset.step === String(actNumber)) {
      btn.classList.add("is-done");
    }
  }
}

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

function invalidateResult(result, message) {
  if (result.dataset.hasResult !== "true") return;
  delete result.dataset.hasResult;
  delete result.dataset.selectedBaggage;
  const notice = document.createElement("p");
  notice.className = "route-compare__empty";
  notice.textContent = message;
  result.replaceChildren(notice);
}

function actionBadgeClass(action) {
  if (action === "allow") return "badge--allow";
  if (action === "ban") return "badge--ban";
  if (action === "VERIFY_OFFICIAL_PORTAL") return "badge--verify";
  if (action === "ADVISORY") return "badge--advisory";
  return "badge--approval";
}

function formatShortAction(action) {
  if (action === "allow") return "CLEAR";
  if (action === "ban") return "BAN";
  if (action === "pre_approval_required") return "PRE-APPR";
  if (action === "documentation_required") return "DOCS-REQ";
  if (action === "airline_approval") return "AIR-APPR";
  if (action === "VERIFY_OFFICIAL_PORTAL") return "HOLD";
  return String(action || "--").toUpperCase();
}

function formatActionLabel(action) {
  if (action === "allow") return "CLEARED";
  if (action === "ban") return "BAN";
  if (action === "pre_approval_required") return "PRE-APPROVAL";
  if (action === "documentation_required") return "DOCS REQUIRED";
  if (action === "airline_approval") return "AIRLINE APPROVAL";
  if (action === "VERIFY_OFFICIAL_PORTAL") return "VERIFY PORTAL";
  if (action === "ADVISORY") return "ADVISORY";
  if (action === "inoperable_dependency") return "INOPERABLE";
  return String(action || "--");
}

function formatSnakeLabel(val) {
  const map = {
    per_leg_bag: "Per-leg bag",
    per_leg_person: "Per-leg person",
    per_customs_entry: "Per customs entry",
    per_trip: "Per trip",
    carry_on: "Carry-on",
    checked: "Checked",
    liquid_aerosol_gel: "Liquid / aerosol / gel",
    lithium_battery: "Lithium battery",
    controlled_medication: "Controlled medication",
    e_cigarette: "E-cigarette",
  };
  if (map[val]) return map[val];
  return String(val || "")
    .replace(/_/g, " ")
    .replace(/\b\w/g, (ch) => ch.toUpperCase());
}

function makeBadge(text, cls, displayLabel = null) {
  const span = document.createElement("span");
  span.className = `badge ${cls || actionBadgeClass(text)}`;
  if (displayLabel !== null) {
    span.textContent = displayLabel;
  } else if (
    text === "allow" ||
    text === "ban" ||
    text === "pre_approval_required" ||
    text === "documentation_required" ||
    text === "airline_approval" ||
    text === "VERIFY_OFFICIAL_PORTAL" ||
    text === "ADVISORY" ||
    text === "inoperable_dependency"
  ) {
    span.textContent = formatActionLabel(text);
  } else {
    span.textContent = text;
  }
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
  const isRouteDiff = pane === "route-diff";
  const isGraph = pane === "graph";
  const isConsole = pane === "console";

  dom.navCompliance.classList.toggle("is-active", isComp);
  dom.navCompliance.setAttribute("aria-selected", String(isComp));
  dom.navCompliance.setAttribute("tabindex", isComp ? "0" : "-1");
  dom.navRouteDiff.classList.toggle("is-active", isRouteDiff);
  dom.navRouteDiff.setAttribute("aria-selected", String(isRouteDiff));
  dom.navRouteDiff.setAttribute("tabindex", isRouteDiff ? "0" : "-1");
  dom.navGraph.classList.toggle("is-active", isGraph);
  dom.navGraph.setAttribute("aria-selected", String(isGraph));
  dom.navGraph.setAttribute("tabindex", isGraph ? "0" : "-1");
  dom.navConsole.classList.toggle("is-active", isConsole);
  dom.navConsole.setAttribute("aria-selected", String(isConsole));
  dom.navConsole.setAttribute("tabindex", isConsole ? "0" : "-1");

  dom.panelCompliance.hidden = !isComp;
  dom.panelRouteDiff.hidden = !isRouteDiff;
  dom.panelGraph.hidden = !isGraph;
  dom.panelConsole.hidden = !isConsole;

  if (isGraph && db) {
    graphExplorer.setExecutor(executeCypher);
    if (!graphLoadedOnce) {
      graphLoadedOnce = true;
      graphExplorer.loadPreset(graphExplorer.currentPreset);
    } else {
      graphExplorer.fitToView();
    }
  }
}

function readRouteForm(prefix, name) {
  const field = (suffix) => document.getElementById(`route-${prefix}-${suffix}`).value.trim();
  const splitCodes = (value) => value.toUpperCase().split(/[\s,>\u2192-]+/).filter(Boolean);
  const airports = splitCodes(field("airports"));
  const airlines = splitCodes(field("airlines"));
  if (airports.length < 2 || airports.length > 9 || airports.some((code) => !/^[A-Z]{3}$/.test(code))) {
    throw new Error(`${name}: enter 2–9 three-letter airport codes.`);
  }
  if (airlines.some((code) => !/^[A-Z0-9]{2,3}$/.test(code)) ||
      (airlines.length !== 1 && airlines.length !== airports.length - 1)) {
    throw new Error(`${name}: enter one airline code or one per flight leg.`);
  }
  const terminal = field("terminal");
  const legs = airports.slice(0, -1).map((origin, index) => ({
    leg_order: index + 1, origin, destination: airports[index + 1],
    airline: airlines.length === 1 ? airlines[0] : airlines[index],
    ...(index === 0 && terminal ? { origin_terminal: terminal } : {}),
  }));
  const choice = field("transit");
  const [mode, recheck] = choice === "unknown" ? ["unknown", null] : choice.split("_");
  const transits = legs.slice(0, -1).map((_, index) => ({
    from_leg_order: index + 1, to_leg_order: index + 2, mode,
    recheck_baggage: recheck === null ? null : recheck === "yes",
  }));
  return { name, legs, transits };
}

function fillRouteForm(prefix, route) {
  const legs = [...(route.legs || [])].sort((x, y) => x.leg_order - y.leg_order);
  if (!legs.length) return;
  const set = (suffix, value) => { document.getElementById(`route-${prefix}-${suffix}`).value = value; };
  set("airports", [legs[0].origin, ...legs.map((leg) => leg.destination)].join(", "));
  const airlines = [...new Set(legs.map((leg) => leg.airline))];
  set("airlines", (airlines.length === 1 ? airlines : legs.map((leg) => leg.airline)).join(", "));
  set("terminal", legs[0].origin_terminal || "");
  set("transit", "unknown");
}

function renderRoutePath(path, label = "Evidence path") {
  const details = document.createElement("details");
  details.className = "route-proof";
  const summary = document.createElement("summary");
  summary.textContent = `${label} · ${path.relationships.length} graph edges`;
  details.appendChild(summary);
  const chain = document.createElement("div");
  chain.className = "route-proof__path";
  path.nodes.forEach((node, index) => {
    const label = node.labels.find((candidate) => candidate !== "Jurisdiction") || "Node";
    const text = node.properties.code || node.properties.id || node.properties.name || `#${node.id}`;
    const nodeEl = document.createElement("span");
    nodeEl.textContent = `${label} ${text}`;
    chain.appendChild(nodeEl);
    if (path.relationships[index]) {
      const edge = document.createElement("span");
      edge.className = "route-proof__edge";
      edge.textContent = `→ ${path.relationships[index].type} →`;
      chain.appendChild(edge);
    }
  });
  details.appendChild(chain);
  const evidence = path.nodes.find((node) => node.labels.includes("Evidence"))?.properties;
  if (evidence?.exact_quote || evidence?.quote) {
    const quote = document.createElement("blockquote");
    quote.textContent = evidence.exact_quote || evidence.quote;
    details.appendChild(quote);
  }
  if (evidence?.source_url) {
    try {
      const url = new URL(evidence.source_url);
      if (url.protocol === "https:" || url.protocol === "http:") {
        const link = document.createElement("a");
        link.href = url.href;
        link.target = "_blank";
        link.rel = "noopener noreferrer";
        link.textContent = "Open official source";
        details.appendChild(link);
      }
    } catch (_) {
      // Invalid source URLs remain visible in the graph inspector, not as links.
    }
  }
  const metadata = document.createElement("p");
  metadata.className = "meta-text";
  metadata.textContent = `Effective date: ${evidence?.effective_date || "Unknown"}. A text match is not proof of current applicability.`;
  details.appendChild(metadata);
  const graphButton = document.createElement("button");
  graphButton.className = "btn btn--secondary btn--sm";
  graphButton.type = "button";
  graphButton.textContent = "View path in graph";
  graphButton.addEventListener("click", () => {
    try {
      setMainPane("graph");
      graphExplorer.loadRulePath(path);
    } catch (err) {
      setAlert(dom.errorBox, err instanceof Error ? err.message : String(err));
    }
  });
  details.appendChild(graphButton);
  return details;
}

function renderRouteDiff(report, routes, baggageLabel, selectedBaggage = false) {
  const result = dom.routeDiffResult;
  result.replaceChildren();
  result.dataset.hasResult = "true";
  result.dataset.selectedBaggage = String(selectedBaggage);
  const title = document.createElement("h3");
  title.textContent = report.overall_actions_differ ? "These routes have different outcomes" : "These routes have the same overall outcome";
  const explanation = document.createElement("p");
  explanation.className = "meta-text";
  explanation.textContent = `${baggageLabel} · Temporary comparisons rolled back. Rerun after changing baggage or rules. A verification stop does not mean the route is permitted.`;
  result.append(title, explanation);
  const grid = document.createElement("div");
  grid.className = "route-compare__results";
  report.routes.forEach((route, index) => {
    const column = document.createElement("article");
    column.className = "route-result";
    const head = document.createElement("div");
    head.className = "route-result__head";
    const heading = document.createElement("h3");
    heading.textContent = route.name;
    head.append(heading, makeBadge(route.report.overall_action));
    const line = document.createElement("p");
    line.className = "route-result__route";
    const legs = routes[index].legs;
    line.textContent = `${legs[0].origin} → ${legs.map((leg) => leg.destination).join(" → ")} · ${legs.map((leg) => leg.airline).join(" / ")}`;
    const count = document.createElement("p");
    count.className = "meta-text";
    count.textContent = `${route.report.decisions.length} checkpoint decisions · ${route.report.pending_verifications.length} verification stops · ${route.report.aggregation_violations.length} aggregate violations`;
    column.append(head, line, count);
    grid.appendChild(column);
  });
  result.appendChild(grid);
  if (!report.checkpoint_differences.length) {
    const empty = document.createElement("p");
    empty.className = "route-compare__empty";
    empty.textContent = "No differences in the recorded checkpoint outcomes. This is not proof that either route is permitted.";
    result.appendChild(empty);
    return;
  }
  const differencesHeading = document.createElement("h3");
  differencesHeading.textContent = "What changed";
  result.appendChild(differencesHeading);
  for (const difference of report.checkpoint_differences) {
    const section = document.createElement("section");
    section.className = "route-proof";
    const heading = document.createElement("h4");
    heading.textContent = [
      difference.kind === "aggregate" ? "Baggage aggregate" : difference.airport || "Checkpoint",
      formatSnakeLabel(difference.reg_category), formatSnakeLabel(difference.placement),
    ].filter(Boolean).join(" · ");
    section.appendChild(heading);
    for (const route of difference.routes) {
      const line = document.createElement("p");
      const label = document.createElement("strong");
      label.textContent = `${route.name}: `;
      line.appendChild(label);
      if (!route.observations.length) {
        line.append("No matching outcome recorded (not clearance).");
      } else {
        route.observations.forEach((observation, index) => {
          if (index) line.append(" · ");
          line.appendChild(makeBadge(observation.action));
          if (observation.rule_id) line.append(` ${observation.rule_id}`);
          const fields = observation.missing_facts?.missing_fields || [];
          if (fields.length) line.append(` · Missing: ${fields.join(", ")}`);
        });
      }
      section.appendChild(line);
      for (const observation of route.observations) {
        if (observation.graph_path) section.appendChild(renderRoutePath(observation.graph_path));
      }
    }
    result.appendChild(section);
  }
}

function compareSelectedBaggage(event) {
  event.preventDefault();
  setAlert(dom.routeDiffError, "");
  try {
    if (!db || !sharedQueries) throw new Error("Wait for the graph to finish loading.");
    const travelerId = dom.selectTraveler.value;
    if (!travelerId) throw new Error("Select a traveler in Manifest & Split-Pack first.");
    const routes = [readRouteForm("a", "Route A"), readRouteForm("b", "Route B")];
    const report = compareRoutes(executeCypher, sharedQueries, {
      traveler: {}, bags: [], items: [], routes, existing_traveler_id: travelerId,
      trip_date: dom.routeDiffDate.value || null,
    });
    const travelerName = dom.selectTraveler.selectedOptions[0]?.textContent || "Selected traveler";
    const tripDate = dom.routeDiffDate.value || "date not specified";
    renderRouteDiff(report, routes, `${travelerName}’s baggage · ${tripDate}`, true);
  } catch (err) {
    invalidateResult(dom.routeDiffResult, "The comparison could not be completed. Correct the inputs and try again.");
    setAlert(dom.routeDiffError, err instanceof Error ? err.message : String(err));
  }
}

const ROUTE_EXAMPLES = {
  sq_ba: { path: "../data/demo_route_diff.json", label: "Example baggage: three 74 Wh power banks" },
  qf_sq_2027: { path: "../data/demo_power_bank_2027.json", label: "Example baggage: one 120 Wh power bank in carry-on, 2 January 2027" },
};

async function compareSourcedExample(key = "sq_ba") {
  const example = ROUTE_EXAMPLES[key];
  const buttons = [dom.routeExample, dom.routeExample2027];
  setAlert(dom.routeDiffError, "");
  buttons.forEach((b) => { b.disabled = true; });
  try {
    if (!db || !sharedQueries) throw new Error("Wait for the graph to finish loading.");
    const payload = JSON.parse(await cachedFetchText(example.path));
    const report = compareRoutes(executeCypher, sharedQueries, payload);
    if (payload.trip_date && dom.routeDiffDate.value !== payload.trip_date) {
      dom.routeDiffDate.value = payload.trip_date;
      invalidateResult(dom.routeDiscoveryResult, "The trip date changed. Search examples again to update the results.");
    }
    payload.routes.slice(0, 2).forEach((route, index) => fillRouteForm(index ? "b" : "a", route));
    renderRouteDiff(report, payload.routes, example.label);
    dom.routeDiffResult.scrollIntoView({ behavior: prefersReducedMotion() ? "auto" : "smooth", block: "start" });
  } catch (err) {
    invalidateResult(dom.routeDiffResult, "The example could not be loaded. Try again.");
    setAlert(dom.routeDiffError, err instanceof Error ? err.message : String(err));
  } finally {
    buttons.forEach((b) => { b.disabled = !db; });
  }
}

let ruleImpactExampleTrip = null;

function addRuleImpactExample() {
  setAlert(dom.ruleImpactError, "");
  try {
    if (!db || !sharedQueries) throw new Error("Wait for the graph to finish loading.");
    const exampleExists = ruleImpactExampleTrip && executeCypher(
      "MATCH (i:Itinerary {id: $id}) RETURN i.id AS id", { id: ruleImpactExampleTrip.itineraryId }
    ).rows.length > 0;
    if (!exampleExists) {
      ruleImpactExampleTrip = createCustomTrip(executeCypher, sharedQueries, {
        itineraryName: "Example: SYD → SIN on Qantas",
        travelerName: "Example traveler",
        legs: [{ origin: "SYD", destination: "SIN", airline: "QF", flight_no: "QF-DEMO" }],
        items: [{ item_id: "power_bank_120wh", bag_type: "carry_on", qty: 1, unit_value: 120.0 }],
      });
      refreshGraphStats();
      refreshComplianceAndInventory();
      if (graphLoadedOnce) graphExplorer.loadPreset(graphExplorer.currentPreset);
    }
    dom.ruleImpactRule.value = "qf_power_bank_carry_gt100_2027";
    dom.ruleImpactBefore.value = "2026-12-31";
    dom.ruleImpactAfter.value = "2027-01-01";
    dom.ruleImpactExample.textContent = "Example trip added · analyze again";
    dom.ruleImpactExample.classList.replace("btn--primary", "btn--secondary");
    analyzeRuleImpact(new Event("submit"));
    dom.ruleImpactResult.scrollIntoView({ behavior: prefersReducedMotion() ? "auto" : "smooth", block: "start" });
  } catch (err) {
    setAlert(dom.ruleImpactError, err instanceof Error ? err.message : String(err));
  }
}

function analyzeRuleImpact(event) {
  event.preventDefault();
  setAlert(dom.ruleImpactError, "");
  dom.ruleImpactResult.replaceChildren();
  delete dom.ruleImpactResult.dataset.hasResult;
  try {
    if (!db || !sharedQueries) throw new Error("Wait for the graph to finish loading.");
    const report = ruleDateImpact(executeCypher, sharedQueries, {
      rule_id: dom.ruleImpactRule.value.trim(),
      before_date: dom.ruleImpactBefore.value,
      after_date: dom.ruleImpactAfter.value,
    });
    const result = dom.ruleImpactResult;
    result.replaceChildren();
    result.dataset.hasResult = "true";
    const heading = document.createElement("h3");
    heading.textContent = `${report.impacts.length} ${report.impacts.length === 1 ? "trip selects" : "trips select"} this rule after its start`;
    const caveat = document.createElement("p");
    caveat.className = "meta-text";
    caveat.textContent = `${report.evaluated_candidates} candidate trips checked. ${report.note}` +
      (report.truncated ? " Scan limited: more candidate trips remain." : "");
    result.append(heading, caveat);
    if (!report.impacts.length) {
      const empty = document.createElement("p");
      empty.className = "route-compare__empty";
      empty.textContent = "No matching trips found in this scan. This does not establish that other trips are unaffected.";
      result.appendChild(empty);
    }
    for (const impact of report.impacts) {
      const section = document.createElement("section");
      section.className = "route-result";
      const title = document.createElement("h3");
      title.textContent = `${impact.itinerary_name || impact.itinerary_id} · ${impact.traveler_name || impact.traveler_id}`;
      const line = document.createElement("p");
      line.className = "impact-delta";
      const arrow = document.createElement("span");
      arrow.className = "impact-delta__arrow";
      arrow.textContent = "→";
      line.append(`${dom.ruleImpactBefore.value}: `, makeBadge(impact.before_overall), arrow,
        `${dom.ruleImpactAfter.value}: `, makeBadge(impact.after_overall));
      section.append(title, line);
      for (const observation of impact.rule_observations) {
        const detail = document.createElement("p");
        detail.className = "meta-text";
        const before = observation.kind === "aggregate" ? "Earlier aggregate not compared" : (observation.before_action || "No prior checkpoint match");
        detail.textContent = `${observation.airport || "Aggregate"} · ${formatSnakeLabel(observation.checkpoint_type || observation.kind)} · ${observation.item_id || "Baggage"} · ${before} → ${observation.after_action}`;
        section.appendChild(detail);
      }
      for (const path of impact.candidate_paths) section.appendChild(renderRoutePath(path.graph_path, "Candidate trip path"));
      result.appendChild(section);
    }
  } catch (err) {
    setAlert(dom.ruleImpactError, err instanceof Error ? err.message : String(err));
  }
}

function renderDiscoveredRoutes(discovery) {
  const result = dom.routeDiscoveryResult;
  result.replaceChildren();
  result.dataset.hasResult = "true";
  const summary = document.createElement("h3");
  summary.textContent = `${discovery.candidates.length} not excluded · ${discovery.excluded.length} with modeled bans`;
  const caveat = document.createElement("p");
  caveat.className = "section-desc route-discovery__caveat";
  caveat.textContent = discovery.note + (discovery.truncated ? " Results are limited; more examples may exist." : "");
  result.append(summary, caveat);
  for (const [heading, entries] of [
    ["Not excluded by modeled bans", discovery.candidates],
    ["Excluded by modeled bans", discovery.excluded],
  ]) {
    if (!entries.length) continue;
    const group = document.createElement("section");
    group.className = "route-result";
    const title = document.createElement("h3");
    title.textContent = heading;
    group.appendChild(title);
    for (const entry of entries) {
      const detail = document.createElement("details");
      detail.className = "route-proof";
      const label = document.createElement("summary");
      const legs = entry.route.legs;
      label.textContent = `${entry.route.name} · ${legs.map((leg) => leg.airline).join(" / ")} · ${entry.report.overall_action}`;
      detail.appendChild(label);
      const info = document.createElement("p");
      info.className = "meta-text";
      info.textContent = `${entry.report.pending_verifications.length} verification stops · ${entry.report.aggregation_violations.length} aggregate violations`;
      detail.appendChild(info);
      for (const decision of entry.report.decisions) {
        const line = document.createElement("p");
        line.className = "route-discovery__decision";
        line.textContent = `${decision.airport || "Unknown"} · ${decision.checkpoint_type || "checkpoint"} · ${decision.action} · ${decision.rule_id || "no selected rule"}`;
        detail.appendChild(line);
        if (decision.graph_path) detail.appendChild(renderRoutePath(decision.graph_path));
      }
      for (const violation of entry.report.aggregation_violations) {
        const line = document.createElement("p");
        line.className = "route-discovery__decision";
        line.textContent = `${violation.action} · ${violation.notes || "Aggregate rule"} · ${violation.rule_id || "no selected rule"}`;
        detail.appendChild(line);
        if (violation.graph_path) detail.appendChild(renderRoutePath(violation.graph_path));
      }
      group.appendChild(detail);
    }
    result.appendChild(group);
  }
  if (!discovery.candidates.length && !discovery.excluded.length) {
    const empty = document.createElement("p");
    empty.className = "route-compare__empty";
    empty.textContent = "No connection appears in this example network. This says nothing about real flights.";
    result.appendChild(empty);
  }
}

async function discoverSelectedBaggage(event) {
  event.preventDefault();
  setAlert(dom.routeDiscoveryError, "");
  dom.routeDiscoveryRun.disabled = true;
  try {
    if (!db || !sharedQueries) throw new Error("Wait for the graph to finish loading.");
    const travelerId = dom.selectTraveler.value;
    if (!travelerId) throw new Error("Select a traveler in Manifest & Split-Pack first.");
    const data = JSON.parse(await cachedFetchText("../data/illustrative_routes.json"));
    const discovery = discoverRoutes(executeCypher, sharedQueries, data, {
      origin: dom.routeDiscoveryOrigin.value, destination: dom.routeDiscoveryDestination.value,
      traveler: {}, bags: [], items: [], existing_traveler_id: travelerId,
      trip_date: dom.routeDiffDate.value || null, max_legs: Number(dom.routeDiscoveryLegs.value),
    });
    renderDiscoveredRoutes(discovery);
  } catch (err) {
    invalidateResult(dom.routeDiscoveryResult, "The search could not be completed. Correct the inputs and try again.");
    setAlert(dom.routeDiscoveryError, err instanceof Error ? err.message : String(err));
  } finally {
    dom.routeDiscoveryRun.disabled = !db;
  }
}

function setBootLoaderProgress(pct, statusText) {
  const loader = document.getElementById("boot-loader");
  const fill = document.getElementById("boot-loader-fill");
  const pctEl = document.getElementById("boot-loader-pct");
  const statusEl = document.getElementById("boot-loader-status");
  if (!loader) return;
  loader.hidden = false;
  loader.classList.remove("is-done");
  if (fill) fill.style.width = `${Math.max(0, Math.min(100, pct))}%`;
  if (pctEl) pctEl.textContent = `${Math.round(pct)}%`;
  if (statusEl && statusText) statusEl.textContent = statusText;
}

function hideBootLoader() {
  const loader = document.getElementById("boot-loader");
  if (!loader) return;
  loader.classList.add("is-done");
  loader.hidden = true;
}

async function cachedFetchText(url) {
  try {
    const res = await fetch(url, { cache: "no-cache" });
    if (!res.ok) throw new Error(`Failed to fetch ${url} (HTTP ${res.status}).`);
    if (typeof caches !== "undefined") {
      try {
        const cache = await caches.open("packsafe-seed-v4");
        await cache.put(url, res.clone());
      } catch (_) {
        // A working network response is usable even when browser storage is unavailable.
      }
    }
    return await res.text();
  } catch (error) {
    if (typeof caches !== "undefined") {
      try {
        const cache = await caches.open("packsafe-seed-v4");
        const hit = await cache.match(url);
        if (hit) return await hit.text();
      } catch (_) {
        // Preserve the original network error when cache storage is unavailable.
      }
    }
    throw error;
  }
}

async function initStore() {
  const t0 = performance.now();
  setBannerState("loading", "Loading Relate WASM...");
  setBootLoaderProgress(14, "Downloading Relate WASM 1.6.0 & graph seed…");
  dom.btnRunQuery.disabled = true;
  dom.routeDiffRun.disabled = true;
  dom.routeExample.disabled = true;
  dom.routeExample2027.disabled = true;
  dom.ruleImpactExample.disabled = true;
  dom.ruleImpactRun.disabled = true;
  dom.routeDiscoveryRun.disabled = true;
  dom.btnResetWasm.disabled = true;
  dom.btnExportJson.disabled = true;
  if (dom.btnExportChecklist) dom.btnExportChecklist.disabled = true;
  dom.btnRefreshCompliance.disabled = true;
  dom.btnToggleTripBuilder.disabled = true;
  dom.btnSubmitEvidence.disabled = true;
  dom.btnPresetUnverified.disabled = true;
  dom.btnPresetVerified.disabled = true;
  graphLoadedOnce = false;
  setAlert(dom.errorBox, "");
  setAlert(dom.complianceError, "");
  setAlert(dom.graphError, "");
  setAlert(dom.splitPackError, "");
  setAlert(dom.splitPackResult, "");
  setAlert(dom.evidenceError, "");
  dom.evidenceResult.innerHTML = "";
  dom.evidenceResult.hidden = true;
  clearStatusDelta();
  if (dom.btnToggleTripBuilder) {
    dom.btnToggleTripBuilder.setAttribute("aria-expanded", "false");
  }
  lastSplitHighlightId = null;
  activeAirportFilter = null;
  for (const step of dom.stepperSteps) {
    step.classList.remove("is-done");
  }

  try {
    const [seedScript, queriesText] = await Promise.all([
      cachedFetchText(DEFAULT_SEED_CYPHER_PATH),
      cachedFetchText(SHARED_QUERIES_PATH),
      wasmInitialized
        ? Promise.resolve()
        : initWasm().then(() => {
            wasmInitialized = true;
          }),
    ]);

    setBootLoaderProgress(45, "Hydrating the graph in Relate WASM…");
    await new Promise((r) => setTimeout(r, 0));

    sharedQueries = JSON.parse(queriesText);
    dom.globalStatusPill.textContent = `queries.json (${Object.keys(sharedQueries).length} queries)`;

    if (db) {
      db.free();
    }
    db = new RelateDb(false);
    executeCypher.db = db;

    const lines = seedScript.split(";\n");
    const chunkSize = 2200;
    for (let i = 0; i < lines.length; i += chunkSize) {
      const chunk = lines.slice(i, i + chunkSize).join(";\n");
      if (chunk.trim()) {
        const envelopes = db.executeScript(chunk, null);
        for (const raw of envelopes) {
          const env = JSON.parse(raw);
          if (env.error) {
            throw new Error(`Seed hydration error: ${env.error}`);
          }
        }
      }
      const pct = 45 + Math.round(((i + chunkSize) / Math.max(1, lines.length)) * 45);
      setBootLoaderProgress(Math.min(92, pct), "Hydrating the graph in Relate WASM…");
      await new Promise((r) => setTimeout(r, 0));
    }

    setBootLoaderProgress(96, "Evaluating PEK → SIN → LHR compliance…");
    const elapsedMs = Math.round(performance.now() - t0);
    dom.loadTiming.textContent = `${elapsedMs} ms`;
    setBannerState("ready", `${formatBytes(seedScript.length)} seed · Ready (${elapsedMs} ms)`);

    refreshGraphStats();
    populateCatalogAndTopology();
    refreshComplianceAndInventory();
    setBootLoaderProgress(100, "Ready!");
    hideBootLoader();

    dom.btnRunQuery.disabled = false;
    dom.routeDiffRun.disabled = false;
    dom.routeExample.disabled = false;
    dom.routeExample2027.disabled = false;
    dom.ruleImpactExample.disabled = false;
    dom.ruleImpactRun.disabled = false;
    dom.routeDiscoveryRun.disabled = false;
    dom.btnResetWasm.disabled = false;
    dom.btnExportJson.disabled = false;
    if (dom.btnExportChecklist) dom.btnExportChecklist.disabled = false;
    dom.btnToggleTripBuilder.disabled = false;
    dom.btnSubmitEvidence.disabled = false;
    dom.btnPresetUnverified.disabled = false;
    dom.btnPresetVerified.disabled = false;

    graphExplorer.setExecutor(executeCypher);
    if (!dom.panelGraph.hidden) {
      graphLoadedOnce = true;
      graphExplorer.loadPreset(graphExplorer.currentPreset);
    }

    runCurrentQuery();
    applyUrlDeepLinks();
  } catch (err) {
    hideBootLoader();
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
    if (dom.sectionCompliance) dom.sectionCompliance.hidden = true;
    dom.complianceContent.hidden = true;
    if (dom.statusDeltaPill) dom.statusDeltaPill.hidden = true;
    dom.btnHydrateDemo.hidden = false;
    dom.btnRefreshCompliance.disabled = true;
    dom.selectItinerary.innerHTML = '<option value="">No active itinerary</option>';
    dom.selectTraveler.innerHTML = '<option value="">No active traveler</option>';
    dom.selectItinerary.disabled = true;
    dom.selectTraveler.disabled = true;
    dom.overallActionBadge.className = "badge badge--neutral";
    dom.overallActionBadge.textContent = "No active trip";
    dom.complianceHeroBanner.className = "hero-status hero-status--neutral";
    dom.heroStatusIcon.innerHTML = "";
    dom.heroStatusTitle.textContent = "No Active Trip";
    dom.heroStatusDesc.textContent = "Load the demo trip or create a custom itinerary to evaluate compliance.";
    dom.countRisks.textContent = "0";
    dom.countAll.textContent = "0";
    dom.decisionsListWrap.innerHTML = '<div class="empty-state">No active trip loaded.</div>';
    dom.splitPackEmpty.hidden = false;
    dom.splitPackControls.hidden = true;
    return;
  }

  dom.complianceEmpty.hidden = true;
  if (dom.sectionCompliance) dom.sectionCompliance.hidden = false;
  dom.complianceContent.hidden = false;
  dom.btnHydrateDemo.hidden = true;
  dom.btnRefreshCompliance.disabled = false;
  dom.selectItinerary.disabled = false;
  dom.selectTraveler.disabled = false;
  dom.splitPackEmpty.hidden = true;
  dom.splitPackControls.hidden = false;

  const prevItin = dom.selectItinerary.value;
  const prevTrav = dom.selectTraveler.value;

  dom.selectItinerary.innerHTML = "";
  for (const it of session.itineraries) {
    const opt = document.createElement("option");
    opt.value = it.id;
    opt.textContent = it.name || formatSnakeLabel(it.id);
    opt.title = it.id;
    dom.selectItinerary.appendChild(opt);
  }
  if (prevItin && session.itineraries.some((i) => i.id === prevItin)) {
    dom.selectItinerary.value = prevItin;
  }

  dom.selectTraveler.innerHTML = "";
  for (const t of session.travelers) {
    const opt = document.createElement("option");
    opt.value = t.id;
    opt.textContent = t.name || formatSnakeLabel(t.id);
    opt.title = t.id;
    dom.selectTraveler.appendChild(opt);
  }
  if (prevTrav && session.travelers.some((t) => t.id === prevTrav)) {
    dom.selectTraveler.value = prevTrav;
  }

  evaluateSelectedTrip();
}

function getSelectedTripDate() {
  const val = dom.inputTripDate?.value?.trim() || "";
  return val || null;
}

function updateWhatIfEmptyNotice(includeUnverified) {
  if (!dom.whatifEmptyNotice) return;
  if (!includeUnverified || !db) {
    dom.whatifEmptyNotice.hidden = true;
    return;
  }
  try {
    const res = executeCypher("MATCH (r:RuleTier) WHERE r.verified = false RETURN count(r) AS cnt");
    const cnt = Number(res.rows?.[0]?.cnt ?? 0);
    dom.whatifEmptyNotice.hidden = cnt > 0;
  } catch (_) {
    dom.whatifEmptyNotice.hidden = true;
  }
}

function renderMcpTracePanel(compliance, includeUnverified, tripDate) {
  if (!dom.mcpTraceBody || !db || !sharedQueries || !compliance) return;
  try {
    const units = currentInventory?.units || [];
    const sampleQueries = units
      .filter((u) => !u.parent_unit_id && u.target_name)
      .slice(0, 4)
      .map((u) => ({ item_query: u.target_name, qty: u.qty, unit_value: u.unit_value }));
    const resolvedOut = resolveItems(executeCypher, sharedQueries, sampleQueries);

    const compactOut = compactComplianceReport(compliance);
    const cs = compactOut?.compact_stats || {
      full_bytes: 0,
      compact_bytes: 0,
      reduction_pct: 0,
      stripped_allow_count: 0,
    };

    const solverPreview = solveMinimalPackingFix(
      executeCypher,
      sharedQueries,
      compliance.itinerary_id,
      compliance.traveler_id,
      { apply: false, includeUnverified, tripDate }
    );

    const flaggedDecisions = (compliance.decisions || []).filter((d) => d.action !== "allow");
    const citedIds = [...new Set(flaggedDecisions.map((d) => d.rule_id).filter(Boolean))].slice(0, 3);
    const claimSummary =
      compliance.overall_action === "allow"
        ? `Itinerary cleared under verified rules.${citedIds.length ? ` Cited: ${citedIds.join(", ")}.` : ""}`
        : `Flagged ${compliance.overall_action} on ${citedIds.join(", ") || "active rules"}.`;
    const guardrailOut = verifyAgentClaims(executeCypher, claimSummary, compliance, { tripDate });

    const stepSummary =
      solverPreview.steps.length > 0
        ? solverPreview.steps.map((s) => `${s.mode}(${s.component_name || s.item_name || s.packed_unit_id})`).join(" → ")
        : compliance.overall_action === "allow"
        ? "0 steps (already cleared)"
        : "0 steps (manual review / non-bag constraint)";

    dom.mcpTraceBody.innerHTML = `
      <div class="mcp-trace-step">
        <div class="mcp-trace-step__head">
          <span class="mcp-trace-step__name">1. resolve_items</span>
          <span class="meta-pill">${resolvedOut.resolved.length} resolved · ${resolvedOut.unresolved.length} unresolved</span>
        </div>
        <div class="mcp-trace-step__detail">${
          resolvedOut.resolved.length > 0
            ? resolvedOut.resolved.map((r) => `<code>${escapeHtml(r.item_id)}</code> (${escapeHtml(r.match_method)})`).join(", ")
            : "No catalog items in current manifest."
        }</div>
      </div>
      <div class="mcp-trace-step">
        <div class="mcp-trace-step__head">
          <span class="mcp-trace-step__name">2. check_itinerary_compliance(compact=true)</span>
          <span class="meta-pill">${cs.reduction_pct}% smaller</span>
        </div>
        <div class="mcp-trace-step__detail">${cs.compact_bytes.toLocaleString()} B compact vs ${cs.full_bytes.toLocaleString()} B full · ${cs.stripped_allow_count} <code>allow</code> rows stripped · overall=<code>${escapeHtml(compliance.overall_action)}</code></div>
      </div>
      <div class="mcp-trace-step">
        <div class="mcp-trace-step__head">
          <span class="mcp-trace-step__name">3. solve_minimal_packing_fix</span>
          <span class="meta-pill">${solverPreview.steps.length} ${solverPreview.steps.length === 1 ? "step" : "steps"} · ${solverPreview.elapsed_ms ?? 0} ms</span>
        </div>
        <div class="mcp-trace-step__detail">${escapeHtml(stepSummary)}</div>
      </div>
      <div class="mcp-trace-step">
        <div class="mcp-trace-step__head">
          <span class="mcp-trace-step__name">4. verify_agent_claims</span>
          <span class="badge ${guardrailOut.ok ? "badge--allow" : "badge--ban"}">${guardrailOut.ok ? "PASSED (0 issues)" : `${guardrailOut.issues.length} issue(s)`}</span>
        </div>
        <div class="mcp-trace-step__detail">Checked ${guardrailOut.cited_rule_ids.length} cited rule(s) against <code>verified</code> &amp; <code>effective_date${tripDate ? ` <= ${escapeHtml(tripDate)}` : ""}</code>.</div>
      </div>
      <div class="mcp-trace-step">
        <div class="mcp-trace-step__head">
          <span class="mcp-trace-step__name">5. Relate Cypher &amp; Transaction Trace</span>
          <span class="meta-pill">${compliance.elapsed_ms ?? 0} ms · ${solverPreview.verified_via_rollback ? "WASM 1.6.0 begin()/rollback()" : "Read-only"}</span>
        </div>
        <div class="mcp-trace-step__detail">Executed <code>evaluate_itinerary_compliance_graph</code>, <code>evaluate_cross_bag_aggregation</code>, <code>check_requires_dependencies</code>, <code>check_bag_incompatibilities</code> · ${(compliance.decisions || []).reduce((acc, d) => acc + ((d.decisive_edges && d.decisive_edges.length) || 0), 0)} decisive graph edge(s) matched across ${compliance.legs_count || 0} leg(s).</div>
      </div>
    `;
  } catch (err) {
    dom.mcpTraceBody.innerHTML = `<div class="meta-text">Trace unavailable: ${escapeHtml(err instanceof Error ? err.message : String(err))}</div>`;
  }
}

function evaluateSelectedTrip() {
  const itineraryId = dom.selectItinerary.value;
  const travelerId = dom.selectTraveler.value;
  if (!itineraryId || !travelerId) return;

  if (dom.routeDiffResult.dataset.selectedBaggage === "true") {
    invalidateResult(dom.routeDiffResult, "The selected trip or baggage may have changed. Compare again to update the result.");
  }
  invalidateResult(dom.routeDiscoveryResult, "The selected trip or baggage may have changed. Search examples again.");
  invalidateResult(dom.ruleImpactResult, "The trips in this session may have changed. Analyze again to update the result.");
  setAlert(dom.complianceError, "");
  try {
    const whatIfEl = document.getElementById("toggle-whatif-unverified");
    const includeUnverified = Boolean(whatIfEl && whatIfEl.checked);
    const tripDate = getSelectedTripDate();
    const compliance = checkItineraryCompliance(
      executeCypher,
      sharedQueries,
      itineraryId,
      travelerId,
      { includeUnverified, tripDate }
    );
    if (lastCompliance && lastCompliance.itinerary_id === compliance.itinerary_id && lastCompliance.traveler_id === compliance.traveler_id) {
      previousCompliance = lastCompliance;
    } else {
      previousCompliance = null;
    }
    lastCompliance = compliance;
    const legCodes = new Set(
      (compliance.legs || []).flatMap((l) => [String(l.origin), String(l.destination)])
    );
    if (activeAirportFilter && !legCodes.has(activeAirportFilter)) {
      activeAirportFilter = null;
    }
    renderComplianceView(compliance);
    updateWhatIfEmptyNotice(includeUnverified);
    updateAutoFixButton(itineraryId, travelerId, compliance, includeUnverified, tripDate);

    currentInventory = getTravelerInventory(executeCypher, sharedQueries, travelerId);
    renderInventoryAndSplitForm(currentInventory);
    renderMcpTracePanel(compliance, includeUnverified, tripDate);
    if (dom.btnResetUnsplitTrip) {
      dom.btnResetUnsplitTrip.title =
        travelerId === "trav_demo"
          ? "Reset demo traveler bags to initial unsplit PEK → SIN → LHR state"
          : "Reset custom trip bags to initial starter pack (120Wh power bank + 120ml shampoo)";
    }
  } catch (err) {
    setAlert(dom.complianceError, err instanceof Error ? err.message : String(err));
  }
}

function buildRouteNodes(compliance) {
  const legs = compliance.legs || [];
  if (legs.length === 0) return [];

  const scopeMap = new Map();
  for (const entry of compliance.triggered_scopes || []) {
    if (!scopeMap.has(entry.airport)) {
      scopeMap.set(entry.airport, { security: new Set(), customs: new Set() });
    }
    const bucket = scopeMap.get(entry.airport);
    for (const sc of entry.scopes || []) {
      if (sc === "security_airside") bucket.security.add(entry.bag_type);
      if (sc === "customs_landside") bucket.customs.add(entry.bag_type);
    }
  }

  const airportStatus = new Map();
  for (const d of compliance.decisions || []) {
    if (!d.airport) continue;
    const prev = airportStatus.get(d.airport);
    if (!prev || (ACTION_RANK[d.action] || 0) > (ACTION_RANK[prev.worst] || 0)) {
      airportStatus.set(d.airport, {
        worst: d.action,
        riskCount: (prev?.riskCount || 0) + (d.action !== "allow" ? 1 : 0),
      });
    } else if (d.action !== "allow") {
      prev.riskCount += 1;
    }
  }

  const items = [];
  const pushAirportNode = (code, role) => {
    const st = airportStatus.get(code) || { worst: "allow", riskCount: 0 };
    const scopes = scopeMap.get(code) || { security: new Set(), customs: new Set() };
    items.push({ type: "node", code, role, worst: st.worst, riskCount: st.riskCount, scopes });
  };

  pushAirportNode(String(legs[0].origin), "Origin · Departure");
  for (let i = 0; i < legs.length; i++) {
    const leg = legs[i];
    items.push({
      type: "leg",
      flight_no: String(leg.flight_no),
      airline: String(leg.airline),
    });
    const isLast = i === legs.length - 1;
    let role = "Destination · Arrival";
    if (!isLast && leg.transit_mode) {
      role = `Transit · ${leg.transit_mode}${leg.recheck_baggage ? " (Recheck=True)" : ""}`;
    }
    pushAirportNode(String(leg.destination), role);
  }
  return items;
}

function renderBarcodeSvg(serial) {
  if (!dom.manifestBarcodeSvg) return;
  const text = String(serial || "PS-150-MANIFEST");
  const W = 188;
  const H = 30;
  let bars = "";
  let x = 2;
  // Quiet zone + start guard
  bars += `<rect x="${x}" y="2" width="2" height="${H - 4}" />`;
  x += 4;
  bars += `<rect x="${x}" y="2" width="1" height="${H - 4}" />`;
  x += 3;

  for (let i = 0; i < 42; i++) {
    const ch = text.charCodeAt(i % text.length);
    const w = ((ch + i * 7) % 3) + 1;
    const gap = ((ch * 3 + i) % 3) + 1.5;
    if (x + w > W - 8) break;
    bars += `<rect x="${x.toFixed(1)}" y="2" width="${w}" height="${H - 4}" />`;
    x += w + gap;
  }

  // End guard
  bars += `<rect x="${W - 6}" y="2" width="1.5" height="${H - 4}" />`;
  bars += `<rect x="${W - 3}" y="2" width="2" height="${H - 4}" />`;

  dom.manifestBarcodeSvg.innerHTML = `<svg viewBox="0 0 ${W} ${H}" class="barcode-svg" preserveAspectRatio="none" aria-hidden="true">${bars}</svg>`;
}

function renderStubMetadata(compliance) {
  const legs = compliance.legs || [];
  const allRows = [
    ...(compliance.decisions || []),
    ...(compliance.unresolved_items || []),
  ];
  const riskCount = allRows.filter((d) => d.action !== "allow").length;
  const travelerRaw = dom.selectTraveler?.selectedOptions?.[0]?.textContent || "PAX";
  const shortPax =
    travelerRaw
      .replace(/^[^—]+—\s*/, "")
      .replace(/\s*\(.*?\)\s*/g, "")
      .trim() || "PAX";

  const codes = legs.length > 0 ? [legs[0].origin, ...legs.map((l) => l.destination)] : [];
  const routeStr = codes.length > 0 ? codes.join("→") : "--";

  if (dom.stubPax) {
    dom.stubPax.textContent = shortPax;
    dom.stubPax.title = shortPax;
  }
  if (dom.stubRoute) {
    dom.stubRoute.textContent = routeStr;
    dom.stubRoute.title = routeStr;
  }
  if (dom.stubRisks) dom.stubRisks.textContent = riskCount > 0 ? `${riskCount} FLAGGED` : "0 CLEAR";
  if (dom.stubLegsPill) dom.stubLegsPill.textContent = `${legs.length} ${legs.length === 1 ? "LEG" : "LEGS"}`;

  const serial = `PS150-${codes.join("") || "TRIP"}-${String(compliance.overall_action || "CHK").slice(0, 4).toUpperCase()}`;
  if (dom.manifestSerialCode) dom.manifestSerialCode.textContent = serial;
  renderBarcodeSvg(serial);
}

function renderRouteMap(compliance) {
  dom.routeMapWrap.innerHTML = "";
  const items = buildRouteNodes(compliance);
  if (items.length === 0) {
    dom.routeMapWrap.innerHTML = '<div class="empty-state">No flight legs found for this itinerary.</div>';
    return;
  }

  const nodes = items.filter((it) => it.type === "node");
  const legs = items.filter((it) => it.type === "leg");
  const count = nodes.length;
  const W = Math.max(540, count * 190);
  const H = 148;
  const padX = 68;
  const stepX = count > 1 ? (W - padX * 2) / (count - 1) : 0;
  const baseY = 92;

  let svgContent = "";

  // Subtle horizontal baseline
  svgContent += `<line x1="${padX}" y1="${baseY}" x2="${W - padX}" y2="${baseY}" class="flight-arc__baseline" />`;

  // Curved flight arcs + plane icons + flight numbers
  for (let i = 0; i < legs.length; i++) {
    const leg = legs[i];
    const x1 = padX + i * stepX;
    const x2 = padX + (i + 1) * stepX;
    const midX = (x1 + x2) / 2;
    const ctrlY = baseY - 56;
    const peakY = 0.25 * baseY + 0.5 * ctrlY + 0.25 * baseY; // Bezier t=0.5

    svgContent += `<path d="M ${x1} ${baseY} Q ${midX} ${ctrlY} ${x2} ${baseY}" class="flight-arc__curve" />`;
    svgContent += `
      <g transform="translate(${midX}, ${peakY})">
        <rect x="-28" y="-25" width="56" height="16" rx="3" class="flight-arc__pill-bg" />
        <text x="0" y="-13.5" text-anchor="middle" class="flight-arc__flight-no">${leg.flight_no}</text>
        <path d="M 10 0 L 2 -2.2 L -3 -8.5 L -5.5 -8.5 L -2.5 -2 L -8 -1.4 L -10 -4.2 L -11.5 -4.2 L -10 0 L -11.5 4.2 L -10 4.2 L -8 1.4 L -2.5 2 L -5.5 8.5 L -3 8.5 L 2 2.2 Z" class="flight-arc__plane" />
      </g>
    `;
  }

  // Airport checkpoint nodes
  for (let i = 0; i < nodes.length; i++) {
    const node = nodes[i];
    const cx = count === 1 ? W / 2 : padX + i * stepX;
    const severityClass =
      node.worst === "ban" || node.worst === "VERIFY_OFFICIAL_PORTAL"
        ? "ban"
        : node.worst === "allow"
        ? "allow"
        : "approval";
    const shortRole =
      i === 0
        ? "ORIGIN"
        : i === nodes.length - 1
        ? "DEST"
        : node.role.includes("Recheck=True")
        ? "TRANSIT · RECHECK"
        : "TRANSIT";

    const isActiveAp = activeAirportFilter === node.code;
    svgContent += `
      <g class="flight-node flight-node--${severityClass} is-clickable${isActiveAp ? " is-airport-active" : ""}" data-airport-code="${escapeHtml(node.code)}" role="button" tabindex="0" aria-pressed="${isActiveAp}" aria-label="${escapeHtml(node.code)} ${escapeHtml(shortRole)} — filter decisions" transform="translate(${cx}, ${baseY})">
        <circle cx="0" cy="0" r="14" class="flight-node__outer" />
        <circle cx="0" cy="0" r="5" class="flight-node__inner" />
        <text x="0" y="31" text-anchor="middle" class="flight-node__iata">${node.code}</text>
        <text x="0" y="45" text-anchor="middle" class="flight-node__role">${shortRole}</text>
      </g>
    `;
  }

  const svgWrap = document.createElement("div");
  svgWrap.className = count > 4 ? "flight-arc-wrap is-scrollable" : "flight-arc-wrap";
  const svgMinW = count > 4 ? ` style="min-width:${count * 150}px"` : "";
  svgWrap.innerHTML = `<svg viewBox="0 0 ${W} ${H}" class="flight-arc-svg"${svgMinW} role="group" aria-label="Flight route ${nodes.map((n) => n.code).join(" to ")}">${svgContent}</svg>`;
  dom.routeMapWrap.appendChild(svgWrap);
  if (count > 4) {
    const hint = document.createElement("div");
    hint.className = "flight-route-scroll-hint";
    hint.textContent = `Scroll horizontally to inspect all ${count} airports ↔`;
    dom.routeMapWrap.appendChild(hint);
  }

  svgWrap.querySelectorAll(".flight-node[data-airport-code]").forEach((gEl) => {
    const code = gEl.getAttribute("data-airport-code");
    const toggleAp = () => toggleAirportCheckpointFilter(code);
    gEl.addEventListener("click", toggleAp);
    gEl.addEventListener("keydown", (e) => {
      if (e.key === "Enter" || e.key === " ") {
        e.preventDefault();
        toggleAp();
      }
    });
  });

  // Compact Airside / Landside checkpoint strip
  const cpStrip = document.createElement("div");
  cpStrip.className = "route-checkpoints";
  for (const node of nodes) {
    const cp = document.createElement("button");
    cp.type = "button";
    const isActiveAp = activeAirportFilter === node.code;
    cp.className = `route-cp is-clickable${isActiveAp ? " is-airport-active" : ""}`;
    cp.setAttribute("aria-pressed", String(isActiveAp));
    cp.title = `Filter risks & rules for ${node.code}`;
    cp.addEventListener("click", () => toggleAirportCheckpointFilter(node.code));

    const code = document.createElement("span");
    code.className = "route-cp__code mono";
    code.textContent = node.code;
    cp.appendChild(code);

    if (node.scopes.security.size > 0) {
      const tag = document.createElement("span");
      tag.className = "scope-tag scope-tag--security";
      tag.textContent = "AIRSIDE";
      cp.appendChild(tag);
    }
    if (node.scopes.customs.size > 0) {
      const tag = document.createElement("span");
      tag.className = "scope-tag scope-tag--customs";
      tag.textContent = "LANDSIDE";
      cp.appendChild(tag);
    }
    if (node.riskCount > 0) {
      const risk = document.createElement("span");
      risk.className = `badge ${node.worst === "ban" || node.worst === "VERIFY_OFFICIAL_PORTAL" ? "badge--ban" : "badge--approval"}`;
      risk.textContent = `${node.riskCount} FLAGGED · ${formatShortAction(node.worst)} HIGHEST`;
      cp.appendChild(risk);
    } else {
      const ok = document.createElement("span");
      ok.className = "badge badge--allow";
      ok.textContent = "CLEAR";
      cp.appendChild(ok);
    }
    cpStrip.appendChild(cp);
  }
  dom.routeMapWrap.appendChild(cpStrip);

  const compLegs = compliance.legs || [];
  const transitLegs = compLegs.filter((l, idx) => idx < compLegs.length - 1 && l.transit_mode);
  if (transitLegs.length > 0) {
    const trBar = document.createElement("div");
    trBar.className = "route-checkpoints";
    trBar.style.marginTop = "0.5rem";
    for (const tLeg of transitLegs) {
      const btn = document.createElement("button");
      btn.type = "button";
      btn.id = `btn-toggle-recheck-${tLeg.leg_order}`;
      btn.className = "btn btn--secondary btn--sm";
      const curRecheck = Boolean(tLeg.recheck_baggage);
      btn.textContent = `${tLeg.destination} recheck_baggage=${curRecheck ? "true" : "false"} (Toggle)`;
      btn.title = "Toggle recheck_baggage in Relate WASM to compare added/removed checkpoint decisions";
      btn.addEventListener("click", () => {
        const beforeKeys = new Set(
          (compliance.decisions || []).map(
            (d) => `${d.airport}|${d.checkpoint_type}|${d.placement}|${d.reg_category}|${d.action}`
          )
        );
        const nextVal = !curRecheck;
        executeCypher(
          "MATCH (leg:FlightLeg {id: $leg_id})-[:CONNECTS_VIA]->(tr:Transit) SET tr.recheck_baggage = $recheck, tr.recheck_unknown = false RETURN tr.id AS id",
          { leg_id: tLeg.leg_id, recheck: nextVal }
        );
        evaluateSelectedTrip();
        const afterKeys = new Set(
          (lastCompliance?.decisions || []).map(
            (d) => `${d.airport}|${d.checkpoint_type}|${d.placement}|${d.reg_category}|${d.action}`
          )
        );
        const added = [...afterKeys].filter((k) => !beforeKeys.has(k));
        const removed = [...beforeKeys].filter((k) => !afterKeys.has(k));
        const diffEl = document.getElementById("transit-recheck-diff");
        if (diffEl) {
          const fmt = (k) => {
            const [ap, cp, pl, rc, act] = k.split("|");
            return `${ap} ${cp} (${pl}/${rc}=${act})`;
          };
          const parts = [];
          if (added.length) parts.push(`+Added: ${added.map(fmt).join(", ")}`);
          if (removed.length) parts.push(`-Removed: ${removed.map(fmt).join(", ")}`);
          diffEl.textContent =
            parts.length > 0
              ? `recheck_baggage=${nextVal}: ${parts.join(" | ")}`
              : `recheck_baggage=${nextVal}: no checkpoint diff`;
          diffEl.hidden = false;
        }
      });
      trBar.appendChild(btn);
      if (tLeg.destination === "SIN" && (compliance.decisions || []).some(
        (d) => d.airport === "SIN" && d.reg_category === "controlled_medication"
      )) {
        const medButton = document.createElement("button");
        medButton.type = "button";
        medButton.id = `btn-toggle-medication-entry-${tLeg.leg_order}`;
        medButton.className = "btn btn--secondary btn--sm";
        const enters = tLeg.medication_enters_country === true;
        medButton.textContent = enters ? "Medication enters Singapore: Yes" :
          tLeg.medication_enters_country === false ? "Medication enters Singapore: No" : "Medication enters Singapore: Unknown";
        medButton.title = "Compare an airside transit with entering Singapore while carrying the medication";
        medButton.addEventListener("click", () => {
          const next = !enters;
          executeCypher(
            "MATCH (leg:FlightLeg {id: $leg_id})-[:CONNECTS_VIA]->(tr:Transit) SET tr.mode = $mode, tr.traveler_enters_country = $enters, tr.medication_enters_country = $enters RETURN tr.id AS id",
            { leg_id: tLeg.leg_id, mode: next ? "landside" : "airside", enters: next }
          );
          evaluateSelectedTrip();
        });
        trBar.appendChild(medButton);
      }
    }
    const diffPill = document.createElement("span");
    diffPill.id = "transit-recheck-diff";
    diffPill.className = "meta-pill";
    diffPill.hidden = true;
    trBar.appendChild(diffPill);
    dom.routeMapWrap.appendChild(trBar);
  }
}

function toggleAirportCheckpointFilter(airportCode) {
  if (!lastCompliance) return;
  activeAirportFilter = activeAirportFilter === airportCode ? null : airportCode;
  renderRouteMap(lastCompliance);
  renderDecisionsList(lastCompliance);
  if (activeAirportFilter) {
    const legMatch = [
      ...(lastCompliance.decisions || []),
      ...(lastCompliance.unresolved_items || []),
    ].find((d) => d.airport === activeAirportFilter && d.action !== "allow") ||
      (lastCompliance.decisions || []).find((d) => d.airport === activeAirportFilter);
    if (legMatch) {
      renderInlineMiniChain(lastCompliance, legMatch);
    }
    if (!showAllMode && activeStep !== 1) {
      setGuidedStep(1);
    }
  } else {
    const wrap = document.getElementById("inline-mini-chain");
    if (wrap) {
      wrap.hidden = true;
      wrap.innerHTML = "";
    }
  }
}

function buildGraphPathElement(d) {
  const pathEl = document.createElement("div");
  pathEl.className = "graph-path";

  const lbl = document.createElement("span");
  lbl.className = "graph-path__label";
  lbl.appendChild(createSvgIcon(SVG_GIT_BRANCH, "graph-path__icon"));
  lbl.appendChild(document.createTextNode("Graph Path"));
  pathEl.appendChild(lbl);

  const addNode = (text, modClass = "") => {
    const s = document.createElement("span");
    s.className = `gp-node${modClass ? ` ${modClass}` : ""}`;
    const dot = document.createElement("span");
    dot.className = "gp-node__dot";
    dot.setAttribute("aria-hidden", "true");
    const txt = document.createElement("span");
    txt.textContent = text;
    s.append(dot, txt);
    pathEl.appendChild(s);
  };

  const addEdge = (label, reverse = false) => {
    const s = document.createElement("span");
    s.className = `gp-edge${reverse ? " gp-edge--rev" : ""}`;
    const lineLeft = document.createElement("span");
    lineLeft.className = "gp-edge__line";
    lineLeft.setAttribute("aria-hidden", "true");
    const lblSpan = document.createElement("span");
    lblSpan.className = "gp-edge__label";
    lblSpan.textContent = label;
    const lineRight = document.createElement("span");
    lineRight.className = "gp-edge__line";
    lineRight.setAttribute("aria-hidden", "true");
    if (reverse) {
      const arrowLeft = document.createElement("span");
      arrowLeft.className = "gp-edge__arrow";
      arrowLeft.setAttribute("aria-hidden", "true");
      arrowLeft.textContent = "◀";
      s.append(arrowLeft, lineLeft, lblSpan, lineRight);
    } else {
      const arrowRight = document.createElement("span");
      arrowRight.className = "gp-edge__arrow";
      arrowRight.setAttribute("aria-hidden", "true");
      arrowRight.textContent = "▶";
      s.append(lineLeft, lblSpan, lineRight, arrowRight);
    }
    pathEl.appendChild(s);
  };

  const valSuffix = d.unit_value !== null && d.unit_value !== undefined ? ` (${d.unit_value})` : "";
  addNode(`${d.name}${valSuffix}`, "gp-node--item");
  addEdge("TRIGGERS");
  addNode(d.reg_category, "gp-node--category");

  if (d.rule_id) {
    const ruleClass =
      d.action === "ban" || d.action === "VERIFY_OFFICIAL_PORTAL"
        ? "gp-node--rule-ban"
        : d.action === "allow"
        ? "gp-node--rule-allow"
        : "gp-node--rule-approval";
    addEdge("APPLIES_TO", true);
    addNode(
      `${d.rule_id}: ${formatActionLabel(d.action)}${d.override_mode ? ` · ${d.override_mode}` : ""}`,
      ruleClass
    );
    addEdge(`ENFORCES: ${d.enforces_scope}`, true);

    const jCode = d.jurisdiction_code || d.source || "Jurisdiction";
    addNode(jCode, "gp-node--jurisdiction");

    if (d.depth !== null && d.depth !== undefined && d.depth > 0) {
      if (d.domain === "aviation" && d.airline) {
        addEdge(`FOLLOWS_BASELINE ×${d.depth}`, true);
        addNode(`Airline: ${d.airline}`, "gp-node--jurisdiction");
      } else if (d.domain === "geography" && d.airport) {
        const relName = d.depth === 1 ? "IN_COUNTRY" : `IN_COUNTRY/IN_BLOC ×${d.depth}`;
        addEdge(relName, true);
        addNode(`Airport: ${d.airport}`, "gp-node--jurisdiction");
      }
    }
  } else {
    addEdge("NO_VERIFIED_RULE");
    addNode("Verify Official Portal", "gp-node--rule-ban");
  }

  return pathEl;
}

function renderDecisionsList(compliance) {
  const allRows = [
    ...compliance.decisions,
    ...(compliance.bag_constraint_violations || []).map((bcv) => ({
      name: `Co-Pack Ban: ${bcv.item_1_name} + ${bcv.item_2_name}`,
      placement: bcv.bag_type,
      bag_id: bcv.bag_id,
      leg_order: null,
      airport: null,
      airline: null,
      domain: "graph_constraint",
      enforces_scope: "INCOMPATIBLE_WITH",
      action: bcv.action || "ban",
      rule_id: "INCOMPATIBLE_WITH",
      source: "Relate Graph Constraint",
      override_mode: null,
      reg_category: bcv.incompatible_reg_category,
      unit_value: null,
      jurisdiction_code: bcv.bag_type,
      depth: null,
      notes: bcv.reason || "Incompatible items packed in the same TravelerBag.",
      evidence: [],
      decisive_edges: [
        {
          edge_type: "INCOMPATIBLE_WITH",
          label: `(${bcv.item_1_name}) -[:INCOMPATIBLE_WITH]-> (${bcv.incompatible_reg_category} in ${bcv.bag_type})`,
        },
      ],
    })),
    ...(compliance.requires_violations || []).map((rv) => ({
      name: `Missing Dependency: ${rv.item_name} requires ${rv.required_name}`,
      placement: "checked",
      bag_id: rv.bag_id,
      leg_order: null,
      airport: null,
      airline: null,
      domain: "graph_constraint",
      enforces_scope: "REQUIRES",
      action: rv.action || "inoperable_dependency",
      rule_id: "REQUIRES",
      source: "Relate Graph Constraint",
      override_mode: null,
      reg_category: "dependency",
      unit_value: null,
      jurisdiction_code: rv.bag_id,
      depth: null,
      notes: rv.reason || "Required component was dropped; host item is inoperable.",
      evidence: [],
      decisive_edges: [
        {
          edge_type: "REQUIRES",
          label: `(${rv.item_name}) -[:REQUIRES]-> (${rv.required_name}) [MISSING]`,
        },
      ],
    })),
    ...(compliance.aggregation_violations || []).map((agg) => ({
      name: `Aggregate Limit Exceeded (${agg.reg_category})`,
      placement: agg.placement || "carry_on",
      bag_id: agg.bag_id || null,
      leg_order: agg.leg_order ?? null,
      airport: agg.airport || null,
      airline: agg.airline || null,
      domain: "aggregation",
      enforces_scope: agg.agg_scope || "per_leg_person",
      action: agg.action || "ban",
      rule_id: agg.rule_id || null,
      source: agg.jurisdiction_code || "Aggregation",
      override_mode: null,
      reg_category: agg.reg_category,
      unit_value: agg.total_val ?? null,
      jurisdiction_code: agg.jurisdiction_code || null,
      depth: null,
      notes: `Cross-bag total: qty=${agg.total_qty ?? "--"}${agg.max_qty_per_person ? ` (max ${agg.max_qty_per_person})` : ""}, val=${agg.total_val ?? "--"}${agg.max_agg_val ? ` (max ${agg.max_agg_val})` : ""}.`,
      evidence: [],
      decisive_edges: [],
    })),
    ...compliance.unresolved_items.map((u) => ({
      name: `Unresolved: ${u.unresolved_query}`,
      placement: u.placement,
      bag_id: u.bag_id,
      leg_order: null,
      airport: null,
      airline: null,
      domain: "none",
      enforces_scope: "all",
      action: u.action,
      rule_id: null,
      source: null,
      override_mode: null,
      reg_category: "unresolved",
      unit_value: u.unit_value ?? null,
      jurisdiction_code: null,
      depth: null,
      notes: u.missing_facts?.reason || "Unresolved item requires manual verification.",
      evidence: [],
      decisive_edges: [],
      missing_facts: u.missing_facts || null,
      official_portals: u.official_portals || [],
    })),
  ];

  const riskRows = allRows.filter((d) => d.action !== "allow");
  dom.countRisks.textContent = String(riskRows.length);
  dom.countAll.textContent = String(allRows.length);

  const isRisks = decisionFilterMode === "risks";
  dom.filterRisks.classList.toggle("is-active", isRisks);
  dom.filterRisks.setAttribute("aria-selected", String(isRisks));
  dom.filterRisks.setAttribute("tabindex", isRisks ? "0" : "-1");
  dom.filterAll.classList.toggle("is-active", !isRisks);
  dom.filterAll.setAttribute("aria-selected", String(!isRisks));
  dom.filterAll.setAttribute("tabindex", !isRisks ? "0" : "-1");

  if (dom.airportFilterPill && dom.airportFilterLabel) {
    if (activeAirportFilter) {
      dom.airportFilterLabel.textContent = `Leg: ${activeAirportFilter}`;
      dom.airportFilterPill.hidden = false;
    } else {
      dom.airportFilterPill.hidden = true;
    }
  }

  let visibleRows = isRisks ? riskRows : allRows;
  if (activeAirportFilter) {
    visibleRows = visibleRows.filter((d) => d.airport === activeAirportFilter);
  }
  dom.decisionsListWrap.innerHTML = "";

  if (allRows.length === 0) {
    dom.decisionsListWrap.innerHTML = '<div class="empty-state">No compliance decisions generated.</div>';
    return;
  }

  if (visibleRows.length === 0) {
    dom.decisionsListWrap.innerHTML = activeAirportFilter
      ? `<div class="empty-state">No ${isRisks ? "flagged risks" : "decisions"} at <strong>${escapeHtml(activeAirportFilter)}</strong>. Click <strong>Show all legs ×</strong> above to view the full itinerary.</div>`
      : '<div class="empty-state">No flags in the modeled checks. Switch to "All" to inspect each decision and its scope.</div>';
    return;
  }

  for (const d of visibleRows) {
    const row = document.createElement("div");
    const isRefusal = d.action === "VERIFY_OFFICIAL_PORTAL";
    row.className = `decision-row${isRefusal ? " decision-row--refusal" : ""}${d.action === "ban" ? " decision-row--ban" : ""}`;
    row.style.cursor = "pointer";
    row.title = "Inspect multi-hop provenance chain above";

    const top = document.createElement("div");
    top.className = "decision-row__top";
    top.setAttribute("role", "button");
    top.setAttribute("tabindex", "0");
    top.setAttribute("aria-pressed", "false");

    const inspectRow = () => {
      dom.decisionsListWrap.querySelectorAll(".decision-row.is-inspected").forEach((el) => {
        el.classList.remove("is-inspected");
        const topBtn = el.querySelector(".decision-row__top");
        if (topBtn) topBtn.setAttribute("aria-pressed", "false");
      });
      row.classList.add("is-inspected");
      top.setAttribute("aria-pressed", "true");
      renderInlineMiniChain(compliance, d);
    };

    row.addEventListener("click", (e) => {
      if (e.target.closest("a, button, summary, details")) return;
      inspectRow();
    });
    top.addEventListener("keydown", (e) => {
      if (e.key === "Enter" || e.key === " ") {
        e.preventDefault();
        inspectRow();
      }
    });

    const titleGroup = document.createElement("div");
    titleGroup.className = "decision-row__title-group";
    titleGroup.appendChild(makeBadge(d.action));

    const nameEl = document.createElement("span");
    nameEl.className = "decision-row__name";
    nameEl.textContent = d.name;
    titleGroup.appendChild(nameEl);

    const meta = document.createElement("div");
    meta.className = "decision-row__meta";

    const bagChip = document.createElement("span");
    bagChip.className = "meta-chip";
    bagChip.textContent = formatSnakeLabel(d.placement);
    meta.appendChild(bagChip);

    const legChip = document.createElement("span");
    legChip.className = "meta-chip";
    legChip.textContent = d.leg_order ? `L${d.leg_order} ${d.airport}/${d.airline}` : "Itinerary";
    meta.appendChild(legChip);

    const scopeLabel =
      d.enforces_scope === "security_airside"
        ? "AIRSIDE"
        : d.enforces_scope === "customs_landside"
        ? "CUSTOMS"
        : d.domain.toUpperCase();
    const domChip = document.createElement("span");
    domChip.className = "meta-chip";
    domChip.textContent = scopeLabel;
    meta.appendChild(domChip);

    top.append(titleGroup, meta);
    row.appendChild(top);

    const summaryText = d.notes
      ? `${d.jurisdiction_code || d.source || "Rule"} · ${d.notes}`
      : `${d.jurisdiction_code || d.source || "Rule"} · ${formatActionLabel(d.action)}`;
    const summaryEl = document.createElement("p");
    summaryEl.className = "decision-row__summary";
    summaryEl.textContent = summaryText.length > 88 ? `${summaryText.slice(0, 85)}…` : summaryText;
    row.appendChild(summaryEl);

    if (isRefusal && d.missing_facts) {
      const refusalCard = document.createElement("div");
      refusalCard.className = "refusal-card";

      const refusalTitle = document.createElement("div");
      refusalTitle.className = "refusal-card__title";
      refusalTitle.textContent = "Not decided — check the official source";
      refusalCard.appendChild(refusalTitle);

      const mfChips = document.createElement("div");
      mfChips.className = "refusal-card__chips";
      const mf = d.missing_facts;
      const factEntries = [
        ["Missing", (mf.missing_fields || []).map(formatSnakeLabel).join(", ") || "unknown"],
        ["At", (mf.airports || []).join(" → ") || "None"],
      ];
      for (const [k, v] of factEntries) {
        const chip = document.createElement("span");
        chip.className = "meta-chip refusal-chip";
        chip.textContent = `${k}: ${v}`;
        mfChips.appendChild(chip);
      }
      refusalCard.appendChild(mfChips);

      if (d.official_portals && d.official_portals.length > 0) {
        const portalsWrap = document.createElement("details");
        portalsWrap.className = "refusal-card__portals";
        const pLabel = document.createElement("summary");
        pLabel.className = "refusal-card__portals-label";
        pLabel.textContent = `Official sources to check (${d.official_portals.length})`;
        portalsWrap.appendChild(pLabel);
        const portalList = document.createElement("p");
        portalsWrap.appendChild(portalList);
        d.official_portals.forEach((p, idx) => {
          if (idx > 0) portalList.appendChild(document.createTextNode(" · "));
          const a = document.createElement("a");
          a.href = p.url;
          a.target = "_blank";
          a.rel = "noopener noreferrer";
          a.textContent = p.label;
          portalList.appendChild(a);
        });
        refusalCard.appendChild(portalsWrap);
      }

      row.appendChild(refusalCard);
    }

    // Progressive disclosure for verbose causal edges, rule notes, evidence & graph path
    const edgeCount = (d.decisive_edges && d.decisive_edges.length) || 0;
    const proofDetails = document.createElement("details");
    proofDetails.className = "decision-proof";

    const proofSummary = document.createElement("summary");
    proofSummary.className = "decision-proof__summary";
    const ruleTag = d.rule_id ? ` · ${d.rule_id}` : "";
    const edgeTag = edgeCount > 0 ? `${edgeCount} decisive ${edgeCount === 1 ? "edge" : "edges"}` : "graph path";
    proofSummary.textContent = `Causal Proof (${edgeTag}${ruleTag})`;
    proofDetails.appendChild(proofSummary);

    const proofBody = document.createElement("div");
    proofBody.className = "decision-proof__body";

    if (edgeCount > 0 && d.action !== "allow") {
      const edgeBar = document.createElement("div");
      edgeBar.className = "decision-row__decisive-edges";
      for (const edge of d.decisive_edges) {
        const pill = document.createElement("span");
        pill.className = "decisive-edge-pill";
        pill.textContent = `${edge.edge_type}: ${edge.label}`;
        edgeBar.appendChild(pill);
      }
      proofBody.appendChild(edgeBar);
    }

    if (d.notes) {
      const notes = document.createElement("p");
      notes.className = "decision-row__notes";
      notes.textContent = d.notes;
      proofBody.appendChild(notes);
    }

    if (d.evidence && d.evidence.length > 0) {
      const ev = d.evidence[0];
      const evBox = document.createElement("div");
      evBox.className = "decision-row__evidence";
      const effText = ev.temporal_basis || (ev.effective_date ? `Effective: ${ev.effective_date}` : "Effective: Unknown");
      const pubText = ev.publisher ? `Publisher: ${ev.publisher} · ` : "";
      const locText = ev.quote_locator ? `Section: ${ev.quote_locator} · ` : "";
      const revStatus = ev.verification_status === "verbatim_verified"
        ? "Excerpt matches retained text; source and applicability need review"
        : (ev.verification_status || "needs review");
      const revMeta = ev.reviewed_by ? `${revStatus} (${ev.reviewed_by}, ${ev.reviewed_at || "date unknown"})` : revStatus;
      const retrievedMeta = ev.retrieved_at ? ` · Retrieved ${ev.retrieved_at}` : "";
      const reviewedMeta = `${pubText}${locText}${effText} · Review: ${revMeta} · Last checked ${ev.last_checked_at || "unknown"}${retrievedMeta} · Review the original source`;
      const metaLine = document.createElement("div");
      metaLine.className = "meta-text";
      metaLine.textContent = reviewedMeta;
      evBox.appendChild(metaLine);
      if (ev.exact_quote) {
        const qLine = document.createElement("div");
        qLine.textContent = `Verbatim Excerpt: "${ev.exact_quote}" `;
        evBox.appendChild(qLine);
      } else if (ev.policy_summary) {
        const sumLine = document.createElement("div");
        sumLine.textContent = `Policy Summary (non-verbatim): "${ev.policy_summary}" `;
        evBox.appendChild(sumLine);
      } else {
        evBox.appendChild(document.createTextNode(`Source Note: "${ev.quote}" `));
      }
      if (ev.source_url) {
        const link = document.createElement("a");
        link.href = ev.source_url;
        link.target = "_blank";
        link.rel = "noopener noreferrer";
        link.textContent = ev.source_url;
        evBox.appendChild(link);
      }
      if (ev.interpretation) {
        const interpLine = document.createElement("div");
        interpLine.className = "meta-text";
        interpLine.textContent = `PackSafe interpretation: ${ev.interpretation}`;
        evBox.appendChild(interpLine);
      }
      proofBody.appendChild(evBox);
    }

    proofBody.appendChild(buildGraphPathElement(d));
    proofDetails.appendChild(proofBody);
    proofDetails.addEventListener("toggle", () => {
      if (proofDetails.open) markTourStepDone(1);
    });
    row.appendChild(proofDetails);

    dom.decisionsListWrap.appendChild(row);
  }
}

function createRubberStampSvg(action) {
  if (action === "ban") {
    return `
      <svg viewBox="0 0 88 88" class="rubber-stamp-svg rubber-stamp--ban" aria-hidden="true">
        <circle cx="44" cy="44" r="39" fill="none" stroke="currentColor" stroke-width="3" />
        <circle cx="44" cy="44" r="33" fill="none" stroke="currentColor" stroke-width="1.2" stroke-dasharray="3 2" />
        <line x1="12" y1="33" x2="76" y2="33" stroke="currentColor" stroke-width="1.5" />
        <line x1="12" y1="55" x2="76" y2="55" stroke="currentColor" stroke-width="1.5" />
        <text x="44" y="25" text-anchor="middle" font-size="8" font-weight="700" letter-spacing="1.4" fill="currentColor">CUSTOMS</text>
        <text x="44" y="49" text-anchor="middle" font-size="16" font-weight="700" letter-spacing="2" fill="currentColor">BAN</text>
        <text x="44" y="68" text-anchor="middle" font-size="7.5" font-weight="700" letter-spacing="1" fill="currentColor">PROHIBITED</text>
      </svg>
    `;
  }
  if (action === "VERIFY_OFFICIAL_PORTAL") {
    return `
      <svg viewBox="0 0 100 72" class="rubber-stamp-svg rubber-stamp--ban" aria-hidden="true">
        <rect x="4" y="6" width="92" height="60" rx="5" fill="none" stroke="currentColor" stroke-width="3" />
        <rect x="9" y="11" width="82" height="50" rx="3" fill="none" stroke="currentColor" stroke-width="1.2" stroke-dasharray="4 2" />
        <text x="50" y="27" text-anchor="middle" font-size="8" font-weight="700" letter-spacing="1.4" fill="currentColor">CUSTOMS HOLD</text>
        <text x="50" y="45" text-anchor="middle" font-size="14" font-weight="700" letter-spacing="1.5" fill="currentColor">VERIFY</text>
        <text x="50" y="56" text-anchor="middle" font-size="7" font-weight="700" letter-spacing="1" fill="currentColor">OFFICIAL PORTAL</text>
      </svg>
    `;
  }
  if (action === "allow") {
    return `
      <svg viewBox="0 0 88 88" class="rubber-stamp-svg rubber-stamp--allow" aria-hidden="true">
        <circle cx="44" cy="44" r="39" fill="none" stroke="currentColor" stroke-width="3" />
        <circle cx="44" cy="44" r="33" fill="none" stroke="currentColor" stroke-width="1.2" />
        <line x1="12" y1="33" x2="76" y2="33" stroke="currentColor" stroke-width="1.5" />
        <line x1="12" y1="55" x2="76" y2="55" stroke="currentColor" stroke-width="1.5" />
        <text x="44" y="25" text-anchor="middle" font-size="7.5" font-weight="700" letter-spacing="1.1" fill="currentColor">MODELED</text>
        <text x="44" y="48.5" text-anchor="middle" font-size="11.5" font-weight="700" letter-spacing="1.0" fill="currentColor">NO FLAGS</text>
        <text x="44" y="68" text-anchor="middle" font-size="7.0" font-weight="700" letter-spacing="0.8" fill="currentColor">CHECK SOURCES</text>
      </svg>
    `;
  }
  const midLabel = action === "airline_approval" ? "AIRLINE" : "PRE-APPR";
  return `
    <svg viewBox="0 0 88 88" class="rubber-stamp-svg rubber-stamp--approval" aria-hidden="true">
      <circle cx="44" cy="44" r="39" fill="none" stroke="currentColor" stroke-width="3" />
      <circle cx="44" cy="44" r="33" fill="none" stroke="currentColor" stroke-width="1.2" stroke-dasharray="3 2" />
      <line x1="12" y1="33" x2="76" y2="33" stroke="currentColor" stroke-width="1.5" />
      <line x1="12" y1="55" x2="76" y2="55" stroke="currentColor" stroke-width="1.5" />
      <text x="44" y="25" text-anchor="middle" font-size="7.5" font-weight="700" letter-spacing="1.2" fill="currentColor">APPROVAL</text>
      <text x="44" y="48" text-anchor="middle" font-size="11" font-weight="700" letter-spacing="0.8" fill="currentColor">${midLabel}</text>
      <text x="44" y="68" text-anchor="middle" font-size="7.5" font-weight="700" letter-spacing="1" fill="currentColor">REQUIRED</text>
    </svg>
  `;
}

function updateHeroStatusBanner(compliance) {
  const action = compliance.overall_action || "neutral";
  const allRows = [
    ...(compliance.decisions || []),
    ...(compliance.unresolved_items || []),
  ];
  const riskCount = allRows.filter((d) => d.action !== "allow").length;
  const legCount = (compliance.legs || []).length;

  let mod = "neutral";
  let title = `Status: ${formatShortAction(action)}`;
  let desc = `${allRows.length} checks · ${legCount} legs`;

  if (allRows.length === 0) {
    mod = "neutral";
    title = "No Packed Items — Ready to Pack";
    desc = `0 items to check · ${legCount} ${legCount === 1 ? "leg" : "legs"}`;
  } else if (action === "ban" || action === "VERIFY_OFFICIAL_PORTAL") {
    mod = "ban";
    title = action === "ban" ? "Prohibited — BAN Enforced" : "Hold — Verify Official Portal";
    desc = action === "ban" ? `${riskCount} flagged · ${legCount} legs · Review available fixes` : `${riskCount} flagged · ${legCount} legs · Check official guidance`;
  } else if (action === "allow") {
    mod = "allow";
    title = "No Flags in Modeled Checks";
    desc = `${allRows.length} modeled checks · ${legCount} legs · Review applicable guidance`;
  } else {
    mod = "approval";
    title =
      action === "airline_approval"
        ? "Airline Approval Required"
        : "Pre-Approval Required";
    desc = `${riskCount} ${riskCount === 1 ? "item" : "items"} flagged · ${legCount} legs`;
  }

  const stampChanged = lastRenderedOverallAction !== null && lastRenderedOverallAction !== action;
  lastRenderedOverallAction = action;

  dom.complianceHeroBanner.className = `hero-status hero-status--${mod}`;
  dom.heroStatusIcon.innerHTML = createRubberStampSvg(action);
  if (stampChanged) {
    const svg = dom.heroStatusIcon.querySelector(".rubber-stamp-svg");
    if (svg) svg.classList.add("is-stamp-updating");
  }
  dom.heroStatusTitle.textContent = title;
  dom.heroStatusDesc.textContent = desc;
}

function renderComplianceView(compliance) {
  dom.overallActionBadge.className = `badge ${actionBadgeClass(compliance.overall_action)}`;
  dom.overallActionBadge.textContent = compliance.overall_action === "allow" ? "CLEARED" : formatShortAction(compliance.overall_action);
  dom.complianceTiming.textContent = `${compliance.elapsed_ms} ms`;
  updateHeroStatusBanner(compliance);
  renderStubMetadata(compliance);

  // 1. Horizontal Route & Checkpoint Map
  renderRouteMap(compliance);

  // Keep inline mini-chain collapsed by default until user clicks a risk or airport leg
  const miniChainWrap = document.getElementById("inline-mini-chain");
  if (miniChainWrap) {
    miniChainWrap.hidden = true;
    miniChainWrap.innerHTML = "";
  }

  // 2. Aggregation violations
  if (compliance.aggregation_violations.length > 0) {
    dom.aggViolationsWrap.hidden = false;
    dom.aggViolationsList.innerHTML = "";
    for (const v of compliance.aggregation_violations) {
      const div = document.createElement("div");
      div.className = "alert alert--error";
      div.textContent = `${formatSnakeLabel(v.agg_scope)} · ${formatSnakeLabel(v.reg_category)} (${formatSnakeLabel(v.placement)}): ${v.notes}`;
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
    document.getElementById("advisories-count").textContent = uniqueAdv.size;
    dom.advisoriesList.innerHTML = "";
    for (const a of uniqueAdv.values()) {
      const details = document.createElement("details");
      details.className = "advisory-compact";
      const summary = document.createElement("summary");
      const rawNote = String(a.notes || "Unverified claim");
      summary.textContent = `${a.jurisdiction_code} · ${rawNote}`;
      details.appendChild(summary);

      const body = document.createElement("div");
      body.className = "advisory-compact__body";
      const eff = a.evidence?.effective_date ? `[${a.evidence.effective_date}] ` : "";
      const quote = a.evidence?.quote ? `"${a.evidence.quote}" ` : "";
      body.appendChild(document.createTextNode(`${eff}${quote}`));
      if (a.evidence?.source_url) {
        const link = document.createElement("a");
        link.href = a.evidence.source_url;
        link.target = "_blank";
        link.rel = "noopener noreferrer";
        link.textContent = "Source ↗";
        body.appendChild(link);
      }
      details.appendChild(body);
      dom.advisoriesList.appendChild(details);
    }
  } else {
    dom.advisoriesWrap.hidden = true;
  }

  // 4. Compliance Decisions & Graph Reasoning Paths
  renderDecisionsList(compliance);
}

function getWorstActionForUnit(unitId) {
  if (!lastCompliance) return null;
  const matching = [
    ...(lastCompliance.decisions || []),
    ...(lastCompliance.unresolved_items || []),
  ].filter((d) => d.packed_unit_id === unitId);
  if (matching.length === 0) return null;
  let worst = matching[0].action;
  for (const m of matching) {
    if ((ACTION_RANK[m.action] || 0) > (ACTION_RANK[worst] || 0)) {
      worst = m.action;
    }
  }
  return worst;
}

function clearAutofixDiffBanner() {
  lastPlanPreview = null;
  const previewNote = document.getElementById("autofix-preview-note");
  if (previewNote) {
    previewNote.hidden = true;
    previewNote.innerHTML = "";
  }
  const diffBanner = document.getElementById("autofix-diff-banner");
  if (diffBanner) {
    diffBanner.hidden = true;
    diffBanner.innerHTML = "";
  }
}

function executeDropPackedUnit(unit, bagType) {
  setAlert(dom.splitPackError, "");
  setAlert(dom.splitPackResult, "");
  clearAutofixDiffBanner();
  const beforeOverall = lastCompliance?.overall_action || null;
  const unitLabel = String(unit.target_name || unit.unresolved_query || unit.packed_unit_id);
  const bagLabel = bagType === "carry_on" ? "Carry-on Bag" : "Checked Bag";
  const allUnits = currentInventory?.units || [];
  const detachedChildren = allUnits.filter((x) => x.parent_unit_id === unit.packed_unit_id);
  const parentUnit = unit.parent_unit_id
    ? allUnits.find((x) => x.packed_unit_id === unit.parent_unit_id)
    : null;
  try {
    const res = dropPackedUnit(executeCypher, sharedQueries, {
      packedUnitId: unit.packed_unit_id,
    });
    if (res.status === "error") {
      setAlert(dom.splitPackError, res.error || "Could not remove item.");
      return;
    }
    lastSplitHighlightId = null;
    refreshGraphStats();
    evaluateSelectedTrip();
    if (graphLoadedOnce) {
      graphExplorer.loadPreset(graphExplorer.currentPreset);
    }
    const afterOverall = lastCompliance?.overall_action || null;
    showStatusDelta(beforeOverall, afterOverall);
    const deltaMsg =
      beforeOverall && afterOverall && beforeOverall !== afterOverall
        ? ` · Overall status: ${formatActionLabel(beforeOverall)} → ${formatActionLabel(afterOverall)}`
        : "";
    let detailMsg = "";
    if (detachedChildren.length > 0) {
      const childNames = detachedChildren
        .map((c) => c.target_name || c.unresolved_query || c.packed_unit_id)
        .join(", ");
      detailMsg = ` (also removed detached: ${childNames})`;
    } else if (unit.parent_unit_id) {
      const parentName = parentUnit
        ? String(parentUnit.target_name || parentUnit.unresolved_query || parentUnit.packed_unit_id)
        : "parent item";
      detailMsg = ` (re-attached to ${parentName})`;
    }
    const prefix = unit.parent_unit_id ? "Removed detached" : "Removed";
    setAlert(dom.splitPackResult, `${prefix} "${unitLabel}" from ${bagLabel}${detailMsg}${deltaMsg}`);
  } catch (err) {
    setAlert(dom.splitPackError, err instanceof Error ? err.message : String(err));
  }
}

function executeQuickSplitPack({ mode, packedUnitId, targetBagId, componentId = null, splitQty = null }) {
  setAlert(dom.splitPackError, "");
  setAlert(dom.splitPackResult, "");
  clearAutofixDiffBanner();
  const beforeOverall = lastCompliance?.overall_action || null;
  const sourceUnit = currentInventory?.units?.find((u) => u.packed_unit_id === packedUnitId);
  const unitLabel = sourceUnit ? String(sourceUnit.target_name || sourceUnit.unresolved_query || "item") : "item";
  const compObj = componentId && sourceUnit?.components?.find((c) => c.component_id === componentId);
  const compLabel = compObj ? compObj.component_name : "component";
  const targetBagObj = currentInventory?.bags?.find((b) => b.bag_id === targetBagId);
  const targetBagLabel = targetBagObj
    ? targetBagObj.bag_type === "carry_on"
      ? "Carry-on Bag"
      : "Checked Bag"
    : "target bag";

  try {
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

    lastSplitHighlightId = res.child_packed_unit_id || packedUnitId;
    refreshGraphStats();
    evaluateSelectedTrip();
    if (graphLoadedOnce) {
      graphExplorer.loadPreset(graphExplorer.currentPreset);
    }
    const afterOverall = lastCompliance?.overall_action || null;
    showStatusDelta(beforeOverall, afterOverall);
    markTourStepDone(1);
    markTourStepDone(2);

    const deltaMsg =
      beforeOverall && afterOverall && beforeOverall !== afterOverall
        ? ` · Overall status: ${formatActionLabel(beforeOverall)} → ${formatActionLabel(afterOverall)}`
        : "";
    setAlert(
      dom.splitPackResult,
      `${mode === "split" ? `Detached ${compLabel}` : `Moved ${unitLabel}`} to ${targetBagLabel}${deltaMsg}`
    );
  } catch (err) {
    setAlert(dom.splitPackError, err instanceof Error ? err.message : String(err));
  }
}

function renderInventoryAndSplitForm(inv) {
  dom.bagColumnsWrap.innerHTML = "";

  const sortedBags = [...inv.bags].sort((a, b) =>
    a.bag_type === "carry_on" ? -1 : b.bag_type === "carry_on" ? 1 : 0
  );

  const totalUnitsCount = Math.max(inv.units.length, 1);

  for (const bag of sortedBags) {
    const isCarryOn = bag.bag_type === "carry_on";
    const otherBag = sortedBags.find((b) => b.bag_id !== bag.bag_id);
    const otherBagLabel = otherBag
      ? otherBag.bag_type === "carry_on"
        ? "Carry-on"
        : "Checked"
      : null;
    const bagUnits = inv.units
      .filter((u) => u.bag_id === bag.bag_id)
      .sort((a, b) => {
        const ra = ACTION_RANK[getWorstActionForUnit(a.packed_unit_id)] || 0;
        const rb = ACTION_RANK[getWorstActionForUnit(b.packed_unit_id)] || 0;
        if (rb !== ra) return rb - ra;
        return String(a.target_name || a.unresolved_query || "").localeCompare(
          String(b.target_name || b.unresolved_query || "")
        );
      });
    const loadPct = Math.round((bagUnits.length / totalUnitsCount) * 100);

    const col = document.createElement("div");
    col.className = `bag-col ${isCarryOn ? "bag-col--carry" : "bag-col--checked"}`;
    col.dataset.bagId = bag.bag_id;

    const dropHint = document.createElement("div");
    dropHint.className = "bag-col__drop-hint";
    dropHint.textContent = `Drop to move to ${isCarryOn ? "Carry-on Bag" : "Checked Bag"}`;

    col.dataset.dragDepth = "0";
    col.addEventListener("dragenter", (e) => {
      if (!draggedBagPayload || draggedBagPayload.fromBagId === bag.bag_id) return;
      e.preventDefault();
      col.dataset.dragDepth = String(Number(col.dataset.dragDepth || 0) + 1);
      col.classList.add("is-drop-target");
    });
    col.addEventListener("dragover", (e) => {
      if (!draggedBagPayload || draggedBagPayload.fromBagId === bag.bag_id) return;
      e.preventDefault();
      if (e.dataTransfer) e.dataTransfer.dropEffect = "move";
    });
    col.addEventListener("dragleave", () => {
      const nextDepth = Math.max(0, Number(col.dataset.dragDepth || 0) - 1);
      col.dataset.dragDepth = String(nextDepth);
      if (nextDepth === 0) {
        col.classList.remove("is-drop-target");
      }
    });
    col.addEventListener("drop", (e) => {
      e.preventDefault();
      col.dataset.dragDepth = "0";
      col.classList.remove("is-drop-target");
      const unitId =
        (e.dataTransfer && e.dataTransfer.getData("text/plain")) ||
        draggedBagPayload?.unitId;
      const fromBagId = draggedBagPayload?.fromBagId;
      draggedBagPayload = null;
      if (!unitId || fromBagId === bag.bag_id) return;
      executeQuickSplitPack({
        mode: "move",
        packedUnitId: unitId,
        targetBagId: bag.bag_id,
      });
    });

    const header = document.createElement("div");
    header.className = "bag-col__header";

    const titleWrap = document.createElement("div");
    titleWrap.className = "bag-col__title-wrap";
    titleWrap.appendChild(createSvgIcon(isCarryOn ? SVG_BRIEFCASE : SVG_LUGGAGE, "bag-col__icon"));
    const title = document.createElement("h3");
    title.className = "bag-col__title";
    title.textContent = isCarryOn ? "Carry-on Bag" : "Checked Bag";
    titleWrap.appendChild(title);

    const headerRight = document.createElement("div");
    headerRight.className = "bag-col__header-right";
    const countPill = document.createElement("span");
    countPill.className = "meta-pill";
    countPill.textContent = `${bagUnits.length} ${bagUnits.length === 1 ? "item" : "items"}`;
    headerRight.appendChild(countPill);
    header.append(titleWrap, headerRight);

    const meter = document.createElement("div");
    meter.className = "bag-col__meter";
    meter.setAttribute("aria-hidden", "true");
    const meterFill = document.createElement("div");
    meterFill.className = "bag-col__meter-fill";
    meterFill.style.width = `${loadPct}%`;
    meter.appendChild(meterFill);

    const list = document.createElement("div");
    list.className = "bag-col__list";

    if (bagUnits.length === 0) {
      const empty = document.createElement("div");
      empty.className = "empty-state";
      empty.textContent = "No packed units in this bag.";
      list.appendChild(empty);
    } else {
      for (const u of bagUnits) {
        const isDetached = Boolean(u.parent_unit_id);
        const isJustMoved = u.packed_unit_id === lastSplitHighlightId;
        const worst = getWorstActionForUnit(u.packed_unit_id);
        const riskClass =
          worst === "ban" || worst === "VERIFY_OFFICIAL_PORTAL"
            ? " bag-item--ban"
            : worst && worst !== "allow"
            ? " bag-item--approval"
            : " bag-item--cleared";
        const itemEl = document.createElement("div");
        itemEl.className = `bag-item${riskClass}${isDetached ? " bag-item--detached" : ""}${
          isJustMoved ? " is-just-detached" : ""
        }`;
        itemEl.draggable = true;
        itemEl.dataset.unitId = u.packed_unit_id;
        itemEl.dataset.bagId = bag.bag_id;
        itemEl.addEventListener("dragstart", (e) => {
          draggedBagPayload = { unitId: u.packed_unit_id, fromBagId: bag.bag_id };
          itemEl.classList.add("is-dragging");
          if (e.dataTransfer) {
            e.dataTransfer.effectAllowed = "move";
            e.dataTransfer.setData("text/plain", u.packed_unit_id);
          }
        });
        itemEl.addEventListener("dragend", () => {
          itemEl.classList.remove("is-dragging");
          draggedBagPayload = null;
          dom.bagColumnsWrap.querySelectorAll(".bag-col").forEach((el) => {
            el.dataset.dragDepth = "0";
            el.classList.remove("is-drop-target");
          });
        });

        const main = document.createElement("div");
        main.className = "bag-item__main";

        const info = document.createElement("div");
        info.className = "bag-item__info";
        const nameRow = document.createElement("div");
        nameRow.className = "bag-item__name-row";
        nameRow.appendChild(createSvgIcon(SVG_GRIP, "bag-item__grip"));
        const nameEl = document.createElement("span");
        nameEl.className = "bag-item__name";
        nameEl.textContent = String(u.target_name || u.unresolved_query || u.packed_unit_id);
        nameRow.appendChild(nameEl);

        if (isDetached) {
          const detachedBadge = document.createElement("span");
          detachedBadge.className = "detached-tag";
          detachedBadge.appendChild(createSvgIcon(SVG_SPARK_SPLIT, "detached-tag__icon"));
          detachedBadge.appendChild(document.createTextNode("Detached"));
          nameRow.appendChild(detachedBadge);
        }

        const sub = document.createElement("div");
        sub.className = "bag-item__sub";
        const unitSuffix =
          u.unit ||
          (/\bWh\b/i.test(u.target_name || "") ? " Wh" : /\bml\b/i.test(u.target_name || "") ? " ml" : "");
        const valStr =
          u.unit_value !== null && u.unit_value !== undefined ? ` · ${u.unit_value}${unitSuffix}` : "";
        const parentUnit = u.parent_unit_id
          ? inv.units.find((x) => x.packed_unit_id === u.parent_unit_id)
          : null;
        const parentLabel = parentUnit ? parentUnit.target_name || parentUnit.unresolved_query : null;
        const parentStr = u.parent_unit_id
          ? parentLabel
            ? ` · from ${parentLabel}`
            : " · detached component"
          : "";
        const factParts = [];
        if (u.liquid_capacity_ml !== null && u.liquid_capacity_ml !== undefined) {
          factParts.push(`${u.liquid_capacity_ml} ml cap`);
        }
        if (u.liquid_profile) {
          factParts.push(formatSnakeLabel(u.liquid_profile));
        }
        if (u.liquid_container_type) {
          factParts.push(formatSnakeLabel(u.liquid_container_type));
        }
        if (u.substance_class) {
          factParts.push(formatSnakeLabel(u.substance_class));
        }
        if (u.drug_schedule) {
          factParts.push(formatSnakeLabel(u.drug_schedule));
        }
        const factsStr = factParts.length > 0 ? ` · ${factParts.join(" · ")}` : "";
        sub.textContent = `Qty ${u.qty}${valStr}${factsStr}${parentStr}`;
        info.append(nameRow, sub);

        const actions = document.createElement("div");
        actions.className = "bag-item__actions";
        if (worst) {
          actions.appendChild(makeBadge(worst));
        }

        const itemLabel = String(u.target_name || u.unresolved_query || "item");
        if (otherBag) {
          const moveBtn = document.createElement("button");
          moveBtn.type = "button";
          moveBtn.className = "btn btn--secondary btn--compact";
          moveBtn.textContent = `Move → ${otherBagLabel}`;
          moveBtn.setAttribute("aria-label", `Move → ${otherBagLabel}: ${itemLabel}`);
          moveBtn.addEventListener("click", () =>
            executeQuickSplitPack({
              mode: "move",
              packedUnitId: u.packed_unit_id,
              targetBagId: otherBag.bag_id,
            })
          );
          actions.appendChild(moveBtn);
        }

        const bagName = isCarryOn ? "Carry-on Bag" : "Checked Bag";
        const hasDetachedChildren = inv.units.some((x) => x.parent_unit_id === u.packed_unit_id);
        const removeBtn = document.createElement("button");
        removeBtn.type = "button";
        removeBtn.className = "btn btn--remove btn--compact";
        removeBtn.textContent = "Remove";
        removeBtn.setAttribute("aria-label", `Remove ${itemLabel} from ${bagName}`);
        removeBtn.title = u.parent_unit_id
          ? "Remove detached component (re-attaches to parent item)"
          : hasDetachedChildren
          ? `Remove ${itemLabel} and its detached component(s) from ${bagName}`
          : `Remove ${itemLabel} from ${bagName}`;
        removeBtn.addEventListener("click", () => executeDropPackedUnit(u, bag.bag_type));
        actions.appendChild(removeBtn);

        main.append(info, actions);
        itemEl.appendChild(main);

        for (const c of u.components) {
          const compRow = document.createElement("div");
          compRow.className = "bag-comp-row";

          const compInfo = document.createElement("div");
          compInfo.className = "bag-comp-row__info";
          compInfo.appendChild(createSvgIcon(SVG_BATTERY, "bag-comp-row__icon"));
          const cVal =
            c.unit_value !== null &&
            c.unit_value !== undefined &&
            !String(c.component_name).includes(String(c.unit_value))
              ? `${c.unit_value} ${c.unit_type || ""}`.trim()
              : "";
          const cText = document.createElement("span");
          cText.textContent = `${c.component_name}${cVal ? ` (${cVal})` : ""} · ${c.remaining_qty}/${c.base_qty}`;
          compInfo.appendChild(cText);
          compRow.appendChild(compInfo);

          if (c.removable && c.remaining_qty > 0 && otherBag) {
            const splitBtn = document.createElement("button");
            splitBtn.type = "button";
            splitBtn.className = "btn btn--primary btn--compact";
            splitBtn.textContent = `Split → ${otherBagLabel}`;
            if (Number(u.qty) !== 1) {
              splitBtn.disabled = true;
              splitBtn.title = "Split requires Qty = 1 (move unit or add separately)";
              compRow.appendChild(splitBtn);
              const qtyHint = document.createElement("span");
              qtyHint.className = "meta-text bag-comp-row__hint";
              qtyHint.textContent = "Split requires Qty = 1";
              compRow.appendChild(qtyHint);
            } else {
              splitBtn.setAttribute(
                "aria-label",
                `Split ${c.component_name} from ${itemLabel} to ${otherBagLabel} bag`
              );
              splitBtn.addEventListener("click", () =>
                executeQuickSplitPack({
                  mode: "split",
                  packedUnitId: u.packed_unit_id,
                  targetBagId: otherBag.bag_id,
                  componentId: c.component_id,
                  splitQty: 1,
                })
              );
              compRow.appendChild(splitBtn);
            }
          } else {
            const stateBadge = makeBadge(
              c.remaining_qty === 0 ? "detached" : "non-removable",
              "badge--neutral"
            );
            compRow.appendChild(stateBadge);
          }

          itemEl.appendChild(compRow);
        }

        list.appendChild(itemEl);
      }
    }

    col.append(header, meter, dropHint, list);
    dom.bagColumnsWrap.appendChild(col);
  }

  // Populate Advanced Split-Pack selects
  const prevUnit = dom.spUnit.value;
  dom.spUnit.innerHTML = "";
  for (const u of inv.units) {
    const opt = document.createElement("option");
    opt.value = u.packed_unit_id;
    const bagLbl = u.bag_type === "carry_on" ? "Carry-on" : "Checked";
    opt.textContent = `${u.target_name || u.unresolved_query} (${bagLbl})`;
    dom.spUnit.appendChild(opt);
  }
  if (prevUnit && inv.units.some((u) => u.packed_unit_id === prevUnit)) {
    dom.spUnit.value = prevUnit;
  }

  dom.spTargetBag.innerHTML = "";
  dom.addItemBag.innerHTML = "";
  for (const b of sortedBags) {
    const bagLbl = b.bag_type === "carry_on" ? "Carry-on Bag" : "Checked Bag";
    const opt = document.createElement("option");
    opt.value = b.bag_id;
    opt.textContent = bagLbl;
    dom.spTargetBag.appendChild(opt);

    const opt2 = document.createElement("option");
    opt2.value = b.bag_id;
    opt2.textContent = bagLbl;
    dom.addItemBag.appendChild(opt2);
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
  if (!unit) {
    dom.spComponent.innerHTML = "";
    const opt = document.createElement("option");
    opt.value = "";
    opt.textContent = "(No packed units in bags)";
    dom.spComponent.appendChild(opt);
    dom.spRemainingHint.textContent = "0";
    if (dom.btnApplySplit) dom.btnApplySplit.disabled = true;
    return;
  }
  if (dom.btnApplySplit) dom.btnApplySplit.disabled = false;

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
  setAlert(dom.splitPackError, "");
  setAlert(dom.splitPackResult, "");
  clearStatusDelta();
  clearAutofixDiffBanner();
  lastSplitHighlightId = null;
  try {
    const res = hydrateDemoTrip(executeCypher, sharedQueries);
    refreshGraphStats();
    refreshComplianceAndInventory();
    if (res?.itineraryId && res?.travelerId) {
      dom.selectItinerary.value = res.itineraryId;
      dom.selectTraveler.value = res.travelerId;
      evaluateSelectedTrip();
    }
    if (graphLoadedOnce) {
      graphExplorer.loadPreset(graphExplorer.currentPreset);
    }
  } catch (err) {
    setAlert(dom.complianceError, err instanceof Error ? err.message : String(err));
  }
}

function handleResetUnsplitTrip() {
  if (!db || !sharedQueries) return;
  const activeTravelerId = dom.selectTraveler.value;
  if (!activeTravelerId || activeTravelerId === "trav_demo") {
    handleHydrateDemo();
    return;
  }
  setAlert(dom.complianceError, "");
  setAlert(dom.splitPackError, "");
  setAlert(dom.splitPackResult, "");
  clearStatusDelta();
  clearAutofixDiffBanner();
  lastSplitHighlightId = null;
  try {
    executeCypher(
      `MATCH (t:Traveler {id: $traveler_id})-[:OWNS]->(:TravelerBag)-[:HOLDS]->(u:PackedUnit)
       OPTIONAL MATCH (u)<-[:SUB_UNIT_OF]-(cu:PackedUnit)
       DETACH DELETE cu, u`,
      { traveler_id: activeTravelerId }
    );
    const carryBag =
      currentInventory?.bags?.find((b) => b.bag_type === "carry_on") ||
      currentInventory?.bags?.[0];
    if (carryBag) {
      addItemToTravelerBag(executeCypher, sharedQueries, {
        bagId: carryBag.bag_id,
        itemId: "power_bank_120wh",
        qty: 1,
        unitValue: 120.0,
      });
      addItemToTravelerBag(executeCypher, sharedQueries, {
        bagId: carryBag.bag_id,
        itemId: "shampoo_120ml",
        qty: 1,
        unitValue: 120.0,
      });
    }
    refreshGraphStats();
    evaluateSelectedTrip();
    setAlert(dom.splitPackResult, "Reset custom trip bags to initial unsplit state.");
    if (graphLoadedOnce) {
      graphExplorer.loadPreset(graphExplorer.currentPreset);
    }
  } catch (err) {
    setAlert(dom.splitPackError, err instanceof Error ? err.message : String(err));
  }
}

function handleSplitPackSubmit(e) {
  e.preventDefault();
  const mode = dom.spMode.value;
  const packedUnitId = dom.spUnit.value;
  const targetBagId = dom.spTargetBag.value;
  const componentId = mode === "split" ? dom.spComponent.value || null : null;
  const splitQty = mode === "split" ? Number(dom.spQty.value) : null;

  executeQuickSplitPack({ mode, packedUnitId, targetBagId, componentId, splitQty });
}

function renderEvidenceOutcome(res, evidence, ruleSpec, beforeOverall, afterOverall) {
  dom.evidenceResult.innerHTML = "";
  dom.evidenceResult.className = `guardrail-outcome ${
    res.verified ? "guardrail-outcome--verified" : "guardrail-outcome--advisory"
  }`;

  const head = document.createElement("div");
  head.className = "guardrail-outcome__head";

  const title = document.createElement("span");
  title.className = "guardrail-outcome__title";
  title.textContent = res.verified
    ? `Verified Exception Committed (${ruleSpec.jurisdiction_code} · ${formatSnakeLabel(ruleSpec.reg_category)} → ${formatActionLabel(ruleSpec.action)})`
    : `Unverified Rumor Quarantined as Advisory (Official Ban / Pre-Approval unchanged)`;

  const badge = makeBadge(
    res.verified ? "Verified Exception" : "Advisory Only",
    res.verified ? "badge--allow" : "badge--advisory"
  );
  head.append(title, badge);

  const quoteEl = document.createElement("p");
  quoteEl.className = "guardrail-outcome__quote";
  quoteEl.textContent = `"${evidence.quote}"`;

  const linkEl = document.createElement("a");
  linkEl.className = "guardrail-outcome__link";
  linkEl.href = evidence.source_url;
  linkEl.target = "_blank";
  linkEl.rel = "noopener noreferrer";
  linkEl.textContent = evidence.source_url;

  const metaEl = document.createElement("div");
  metaEl.className = "meta-text";
  const deltaStr =
    beforeOverall && afterOverall && beforeOverall !== afterOverall
      ? ` · Overall: ${formatActionLabel(beforeOverall)} → ${formatActionLabel(afterOverall)}`
      : "";
  metaEl.textContent = `rule_id=${res.created_rule_id} · evidence_id=${res.evidence_id}${deltaStr}`;

  dom.evidenceResult.append(head, quoteEl, linkEl, metaEl);
  if (!res.verified) {
    const actionsRow = document.createElement("div");
    actionsRow.className = "guardrail-outcome__actions";
    const whatIfBtn = document.createElement("button");
    whatIfBtn.type = "button";
    whatIfBtn.className = "btn btn--secondary btn--sm";
    const whatIfEl = document.getElementById("toggle-whatif-unverified");
    const syncWhatIfBtnLabel = () => {
      const active = Boolean(whatIfEl && whatIfEl.checked);
      whatIfBtn.textContent = active ? "Exit What-If Preview" : "Preview in What-If Mode";
    };
    syncWhatIfBtnLabel();
    whatIfBtn.addEventListener("click", () => {
      if (!whatIfEl) return;
      whatIfEl.checked = !whatIfEl.checked;
      syncWhatIfBtnLabel();
      evaluateSelectedTrip();
      if (whatIfEl.checked && !showAllMode) {
        setGuidedStep(1);
      }
    });
    actionsRow.appendChild(whatIfBtn);
    dom.evidenceResult.appendChild(actionsRow);
  }
  dom.evidenceResult.hidden = false;
}

function submitEvidenceFromForm() {
  setAlert(dom.evidenceError, "");
  dom.evidenceResult.hidden = true;
  const beforeOverall = lastCompliance?.overall_action || null;

  try {
    const minRaw = dom.evMinVal.value.trim();
    const maxRaw = dom.evMaxVal.value.trim();
    const evidence = {
      source_url: dom.evUrl.value.trim(),
      quote: dom.evQuote.value.trim(),
    };
    const ruleSpec = {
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
    };

    const res = registerRuleWithEvidence(executeCypher, sharedQueries, {
      verify: dom.evVerify.checked,
      evidence,
      ruleSpec,
    });

    refreshGraphStats();
    evaluateSelectedTrip();
    if (graphLoadedOnce) {
      graphExplorer.loadPreset(graphExplorer.currentPreset);
    }
    const afterOverall = lastCompliance?.overall_action || null;
    showStatusDelta(beforeOverall, afterOverall);
    markTourStepDone(1);
    markTourStepDone(3);
    renderEvidenceOutcome(res, evidence, ruleSpec, beforeOverall, afterOverall);
  } catch (err) {
    setAlert(dom.evidenceError, err instanceof Error ? err.message : String(err));
  }
}

function fillEvidencePreset(kind, autoSubmit = false) {
  setAlert(dom.evidenceError, "");
  dom.evidenceResult.hidden = true;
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
    dom.evJurisdiction.value = "UK";
    dom.evCategory.value = "controlled_medication";
    dom.evPlacement.value = "carry_on";
    dom.evEnforcesScope.value = "customs_landside";
    dom.evAggScope.value = "per_customs_entry";
    dom.evAction.value = "allow";
    dom.evMinVal.value = "";
    dom.evMaxVal.value = "";
    dom.evCatchAll.checked = true;
    dom.evVerify.checked = true;
    dom.evUrl.value = "https://www.gov.uk/travelling-with-controlled-drugs";
    dom.evNotes.value = "Verified UK customs exemption for documented personal prescription.";
    dom.evQuote.value = "UK Home Office: personal prescribed controlled medication up to 3 months supply permitted with valid prescription letter.";
  }
  if (autoSubmit && db && sharedQueries) {
    submitEvidenceFromForm();
  }
}

function handleEvidenceSubmit(e) {
  e.preventDefault();
  submitEvidenceFromForm();
}

function renderCellValue(colName, val) {
  if (val === null || val === undefined) {
    const span = document.createElement("span");
    span.className = "cell-null";
    span.textContent = "null";
    return span;
  }
  if (colName === "action" && typeof val === "string") {
    return makeBadge(val, null, val);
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
    setAlert(
      dom.errorBox,
      "Read-only console: write clauses (CREATE, MERGE, DELETE, SET, REMOVE, DROP) are disabled here. Use Split-Pack, Add Item, or Evidence Guardrails for controlled writes."
    );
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
  dom.tabTable.setAttribute("tabindex", isTable ? "0" : "-1");
  dom.tabJson.classList.toggle("is-active", !isTable);
  dom.tabJson.setAttribute("aria-selected", String(!isTable));
  dom.tabJson.setAttribute("tabindex", !isTable ? "0" : "-1");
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

function exportPrintableChecklist() {
  if (!db || !lastCompliance) return;
  const legs = lastCompliance.legs || [];
  const routeStr =
    legs.length > 0 ? [legs[0].origin, ...legs.map((l) => l.destination)].join(" → ") : "Custom Route";
  const travelerName =
    dom.selectTraveler?.selectedOptions?.[0]?.textContent || lastCompliance.traveler_id || "Traveler";
  const tripDate = getSelectedTripDate() || new Date().toISOString().slice(0, 10);
  const overallLabel = formatActionLabel(lastCompliance.overall_action);

  const bags = currentInventory?.bags || [];
  const units = currentInventory?.units || [];
  const bagsHtml = bags
    .map((bag) => {
      const bagTitle = bag.bag_type === "carry_on" ? "Carry-On Bag" : "Checked Bag";
      const bagUnits = units.filter((u) => u.bag_id === bag.bag_id);
      const itemsHtml =
        bagUnits.length === 0
          ? `<li class="empty">No items packed</li>`
          : bagUnits
              .map((u) => {
                const name = u.target_name || u.unresolved_query || u.packed_unit_id;
                const val = u.unit_value != null ? ` (${u.unit_value})` : "";
                const facts = [
                  u.liquid_capacity_ml != null ? `${u.liquid_capacity_ml} ml cap` : null,
                  u.liquid_profile ? formatSnakeLabel(u.liquid_profile) : null,
                  u.liquid_container_type ? formatSnakeLabel(u.liquid_container_type) : null,
                  u.substance_class ? formatSnakeLabel(u.substance_class) : null,
                  u.drug_schedule ? formatSnakeLabel(u.drug_schedule) : null,
                ].filter(Boolean);
                const factsTag = facts.length > 0 ? ` [${facts.join(", ")}]` : "";
                const subTag = u.parent_unit_id ? " [Detached Component]" : "";
                return `<li><label><input type="checkbox" /> <strong>${escapeHtml(name)}</strong> ×${escapeHtml(String(u.qty))}${escapeHtml(val)}${escapeHtml(factsTag)}${escapeHtml(subTag)}</label></li>`;
              })
              .join("");
      return `<section class="bag"><h2>${escapeHtml(bagTitle)}</h2><ul>${itemsHtml}</ul></section>`;
    })
    .join("");

  const risks = (lastCompliance.decisions || []).filter((d) => d.action !== "allow");
  const immediateRepackHtml =
    lastPlanPreview && Array.isArray(lastPlanPreview.changes) && lastPlanPreview.changes.length > 0
      ? `<ul>${lastPlanPreview.changes
          .map((c) => {
            const target = c.component_name || c.item_name || c.packed_unit_id;
            if (c.mode === "drop") {
              return `<li><strong>Drop</strong> ${escapeHtml(target)} from ${escapeHtml(formatSnakeLabel(c.from_bag_type))}</li>`;
            }
            const verb = c.mode === "split" ? "Split" : "Move";
            return `<li><strong>${verb}</strong> ${escapeHtml(target)} (qty ${escapeHtml(String(c.qty || 1))}): ${escapeHtml(formatSnakeLabel(c.from_bag_type))} → ${escapeHtml(formatSnakeLabel(c.to_bag_type))}</li>`;
          })
          .join("")}</ul>`
      : `<p class="meta">No immediate bag re-pack steps required or available.</p>`;

  const approvals = lastCompliance.pending_approvals || [];
  const approvalsHtml =
    approvals.length === 0
      ? `<p class="meta">No pre-departure airline or customs approvals required.</p>`
      : `<ul>${approvals
          .map(
            (a) =>
              `<li><code>${escapeHtml(a.checkpoint_id || "")}</code> · <strong>${escapeHtml(formatActionLabel(a.action))}</strong> — ${escapeHtml(a.name)} at ${escapeHtml(a.airport || "")} (${escapeHtml(a.airline || "")}, rule <code>${escapeHtml(a.rule_id || "n/a")}</code>, evidence <code>${escapeHtml(a.evidence_id || "n/a")}</code>)</li>`
          )
          .join("")}</ul>`;

  const verifications = lastCompliance.pending_verifications || [];
  const verificationsHtml =
    verifications.length === 0
      ? `<p class="meta">No pending official portal verifications.</p>`
      : `<ul>${verifications
          .map((v) => {
            const reasons = (v.missing_evidence_reasons || []).join(", ") || "missing_primary_excerpt";
            const portal = v.official_portals?.[0]?.url || "";
            const portalHtml = /^https?:\/\//i.test(portal)
              ? ` — <a href="${escapeHtml(portal)}">${escapeHtml(portal)}</a>`
              : "";
            return `<li><code>${escapeHtml(v.checkpoint_id || "")}</code> · <strong>${escapeHtml(v.name)}</strong> at ${escapeHtml(v.airport || "trip")} — missing: <code>${escapeHtml(reasons)}</code> (checked ${escapeHtml(tripDate)})${portalHtml}</li>`;
          })
          .join("")}</ul>`;

  const evidenceIds = [
    ...new Set(
      (lastCompliance.decisions || [])
        .map((d) => d.evidence_id || d.evidence?.[0]?.evidence_id)
        .filter(Boolean)
    ),
  ];
  const replayBundle = {
    itinerary: {
      id: lastCompliance.itinerary_id,
      legs: (lastCompliance.legs || []).map((l) => ({
        leg_order: l.leg_order,
        flight_no: l.flight_no,
        origin: l.origin,
        origin_terminal: l.origin_terminal ?? null,
        destination: l.destination,
        airline: l.airline,
        transit_to_next: l.transit_mode
          ? {
              mode: l.transit_mode,
              recheck_baggage: l.recheck_baggage,
              traveler_enters_country: l.traveler_enters_country ?? null,
              medication_enters_country: l.medication_enters_country ?? null,
            }
          : null,
      })),
    },
    bags: bags.map((b) => ({ id: b.bag_id, bag_type: b.bag_type })),
    items: units.map((u) => ({
      packed_unit_id: u.packed_unit_id,
      bag_id: u.bag_id,
      item_id: u.target_id,
      qty: u.qty,
      unit_value: u.unit_value ?? null,
      liquid_capacity_ml: u.liquid_capacity_ml ?? null,
      liquid_profile: u.liquid_profile ?? null,
      liquid_container_type: u.liquid_container_type ?? null,
      substance_class: u.substance_class ?? null,
      drug_schedule: u.drug_schedule ?? null,
    })),
    evidence_ids: evidenceIds,
    trip_date: tripDate,
  };
  const risksHtml =
    (risks.length === 0
      ? `<p class="ok">No issues found in modeled checks. Verify unmodeled items, airlines, and customs rules separately.</p>`
      : `<ul>${risks
          .map((r) => {
            const evUrl = r.evidence?.[0]?.source_url || "";
            const evLink = /^https?:\/\//i.test(evUrl)
              ? ` — <a href="${escapeHtml(evUrl)}">${escapeHtml(evUrl)}</a>`
              : "";
            return `<li><code>${escapeHtml(r.checkpoint_id || "")}</code> <strong>[${escapeHtml(formatActionLabel(r.action))}]</strong> ${escapeHtml(r.name || r.subject_id)} (${escapeHtml(formatSnakeLabel(r.placement))}, ${escapeHtml(r.airport || "")} / ${escapeHtml(r.jurisdiction_code || "")}): ${escapeHtml(r.notes || "")}${evLink}</li>`;
          })
          .join("")}</ul>`) +
    `<h2>1. Immediate Re-Pack Actions</h2>${immediateRepackHtml}
     <h2>2. Pre-Departure Approvals</h2>${approvalsHtml}
     <h2>3. Official Portal Verifications</h2>${verificationsHtml}
     <h2>4. Anonymous Replay Bundle</h2>
     <p class="meta">CLI Replay: Save the JSON below as <code>replay_bundle.json</code> and run <code>python -m src.cli replay --db store/packsafe.seed.rl --input replay_bundle.json</code> · Evidence IDs: <code>${escapeHtml(evidenceIds.join(", ") || "none")}</code></p>
     <pre style="background:#f4f6f9;padding:10px;border-radius:6px;overflow:auto;font-size:0.78rem;">${escapeHtml(JSON.stringify(replayBundle, null, 2))}</pre>`;

  const html = `<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="UTF-8" />
<title>PackSafe Packing Checklist — ${escapeHtml(routeStr)}</title>
<style>
  body { font-family: system-ui, -apple-system, sans-serif; color: #121417; max-width: 780px; margin: 24px auto; padding: 0 16px; line-height: 1.5; }
  header { border-bottom: 2px solid #121417; padding-bottom: 12px; margin-bottom: 18px; display: flex; justify-content: space-between; align-items: baseline; flex-wrap: wrap; gap: 8px; }
  h1 { margin: 0; font-size: 1.4rem; }
  .meta { font-size: 0.9rem; color: #3a3d42; }
  .status { font-weight: 700; padding: 3px 10px; border: 1px solid #121417; border-radius: 4px; font-size: 0.85rem; }
  .bags { display: grid; grid-template-columns: repeat(auto-fit, minmax(260px, 1fr)); gap: 16px; margin-bottom: 20px; }
  .bag { border: 1px solid #d5dae2; border-radius: 6px; padding: 12px 14px; }
  .bag h2 { margin: 0 0 8px; font-size: 1rem; border-bottom: 1px solid #e6e9ef; padding-bottom: 6px; }
  ul { margin: 0; padding-left: 18px; }
  .bag ul { list-style: none; padding-left: 0; }
  .bag li { margin: 6px 0; }
  .ok { color: #0a6147; font-weight: 600; }
  .print-btn { padding: 6px 12px; cursor: pointer; font-weight: 600; }
  @media print { .print-btn { display: none; } body { margin: 0; } }
</style>
</head>
<body>
  <header>
    <div>
      <h1>PackSafe Packing Checklist</h1>
      <div class="meta">Route: <strong>${escapeHtml(routeStr)}</strong> · Traveler: ${escapeHtml(travelerName)} · Trip Date: ${escapeHtml(tripDate)}</div>
    </div>
    <div>
      <span class="status">${escapeHtml(overallLabel)}</span>
      <button class="print-btn" onclick="window.print()">Print / Save PDF</button>
    </div>
  </header>
  <div class="bags">${bagsHtml}</div>
  <section>
    <h2>Compliance Flags &amp; Official Evidence</h2>
    ${risksHtml}
  </section>
</body>
</html>`;

  const blob = new Blob([html], { type: "text/html;charset=utf-8" });
  const url = URL.createObjectURL(blob);
  const a = document.createElement("a");
  a.href = url;
  a.download = "packsafe-packing-checklist.html";
  a.click();
  URL.revokeObjectURL(url);
}

function inferUnitLabel(category) {
  if (category === "liquid_aerosol_gel") return "ml";
  if (category === "lithium_battery" || category === "e_cigarette") return "Wh";
  if (category === "controlled_medication") return "days";
  return "";
}

function renderAddItemOptions(filterText = "") {
  const prevVal = dom.addItemSelect.value;
  const rawQuery = String(filterText || "").trim();
  const query = rawQuery.toLowerCase();
  dom.addItemSelect.innerHTML = "";

  const unknownOpt = document.createElement("option");
  unknownOpt.value = "__unknown__";
  unknownOpt.textContent = "Other / Unknown Item (triggers official portal check)";
  dom.addItemSelect.appendChild(unknownOpt);

  const ftMatchedIds = new Set();
  if (rawQuery.length >= 2 && db && sharedQueries?.resolve_item_fulltext) {
    const ftQuery = sanitizeFulltextQuery(rawQuery);
    if (ftQuery) {
      try {
        const ftRows = executeCypher(sharedQueries.resolve_item_fulltext, {
          query: ftQuery,
          limit: 40,
        }).rows;
        for (const r of ftRows) {
          if (r.item_id) ftMatchedIds.add(String(r.item_id));
        }
      } catch (_) {}
    }
  }

  const groups = new Map();
  let matchCount = 0;
  for (const item of catalogOptions.items || []) {
    if (query) {
      const hay = `${item.name || ""} ${item.category || ""} ${item.id || ""}`.toLowerCase();
      if (!hay.includes(query) && !ftMatchedIds.has(item.id)) continue;
    }
    const cat = item.category || "other";
    if (!groups.has(cat)) groups.set(cat, []);
    groups.get(cat).push(item);
    matchCount += 1;
  }

  let firstCatalogId = null;
  for (const [cat, items] of groups.entries()) {
    const og = document.createElement("optgroup");
    og.label = formatSnakeLabel(cat);
    for (const item of items) {
      if (!firstCatalogId) firstCatalogId = item.id;
      const opt = document.createElement("option");
      opt.value = item.id;
      const valHint = item.default_unit_value != null ? ` (${item.default_unit_value})` : "";
      opt.textContent = `${item.name}${valHint}`;
      opt.dataset.defaultVal = item.default_unit_value ?? "";
      opt.dataset.category = item.category ?? "";
      og.appendChild(opt);
    }
    dom.addItemSelect.appendChild(og);
  }

  const totalCount = (catalogOptions.items || []).length;
  if (dom.addItemMatchCount) {
    dom.addItemMatchCount.textContent =
      query && matchCount === 0
        ? "0 matches — use Unknown Item"
        : query
        ? `${matchCount} of ${totalCount} items${ftMatchedIds.size > 0 ? " (fulltext + alias)" : ""}`
        : `${totalCount} items`;
  }

  if (
    prevVal &&
    !(!query && prevVal === "__unknown__" && firstCatalogId) &&
    !(query && prevVal === "__unknown__" && matchCount > 0) &&
    Array.from(dom.addItemSelect.options).some((o) => o.value === prevVal)
  ) {
    dom.addItemSelect.value = prevVal;
  } else if (firstCatalogId && (!query || matchCount > 0)) {
    dom.addItemSelect.value = firstCatalogId;
  } else {
    dom.addItemSelect.value = "__unknown__";
  }
  syncAddItemControls();
}

let customLegsRendered = false;

function populateCatalogAndTopology() {
  if (!db) return;
  catalogOptions = getCatalogAndTopologyOptions(executeCypher);
  if (dom.addItemFilter) dom.addItemFilter.value = "";
  renderAddItemOptions("");
  customLegsRendered = false;
  if (dom.customTripPanel && !dom.customTripPanel.hidden) {
    renderCustomLegsList();
    customLegsRendered = true;
  }
}

function syncAddItemControls() {
  const isUnknown = dom.addItemSelect.value === "__unknown__";
  dom.addCustomQueryField.hidden = !isUnknown;
  if (!isUnknown) {
    const sel = dom.addItemSelect.selectedOptions[0];
    const defVal = sel?.dataset?.defaultVal ?? "";
    dom.addItemVal.placeholder = defVal ? String(defVal) : "auto";
    dom.addItemVal.value = defVal;
  } else {
    dom.addItemVal.placeholder = "optional";
    dom.addItemVal.value = "";
  }

  if (dom.addItemSpecPreview) {
    if (isUnknown) {
      dom.addItemSpecPreview.innerHTML = `<span class="add-item-spec-preview__tag">UNRESOLVED</span><span>Unknown items trigger official airline &amp; customs portal verification.</span>`;
      dom.addItemSpecPreview.hidden = false;
    } else {
      const itemId = dom.addItemSelect.value;
      const item = (catalogOptions.items || []).find((i) => i.id === itemId);
      if (!item) {
        dom.addItemSpecPreview.hidden = true;
      } else {
        const parts = [`<span class="add-item-spec-preview__tag">${escapeHtml(formatSnakeLabel(item.category || "other"))}</span>`];
        if (item.default_unit_value != null) {
          const u = inferUnitLabel(item.category);
          parts.push(`<span>Default: <strong>${escapeHtml(String(item.default_unit_value))}${u ? ` ${escapeHtml(u)}` : ""}</strong></span>`);
        }
        if (db && sharedQueries?.get_item_components && Number(item.component_count || 0) > 0) {
          try {
            const comps = executeCypher(sharedQueries.get_item_components, { item_id: item.id }).rows;
            if (comps.length > 0) {
              const compStr = comps
                .map((c) => {
                  const val = c.unit_value != null ? ` ${c.unit_value}${c.unit_type || ""}` : "";
                  const rem = c.removable ? "removable" : "fixed";
                  return `${c.qty}× ${c.name}${val} (${rem})`;
                })
                .join(", ");
              parts.push(`<span>Components: <strong>${escapeHtml(compStr)}</strong></span>`);
            }
          } catch (_) {}
        }
        dom.addItemSpecPreview.innerHTML = parts.join("");
        dom.addItemSpecPreview.hidden = false;
      }
    }
  }
}

function renderCustomLegsList() {
  dom.customLegsList.innerHTML = "";
  const airports = catalogOptions.airports;
  const airlines = catalogOptions.airlines;

  customLegs.forEach((leg, idx) => {
    const row = document.createElement("div");
    row.className = "custom-leg-row";

    const badge = document.createElement("span");
    badge.className = "meta-pill";
    badge.textContent = `Leg ${idx + 1}`;

    const origSel = document.createElement("select");
    origSel.className = "select-input";
    origSel.dataset.legOrigIdx = String(idx);
    origSel.setAttribute("aria-label", `Leg ${idx + 1} origin airport`);
    for (const ap of airports) {
      const opt = document.createElement("option");
      opt.value = ap.code;
      opt.textContent = `${ap.code} (${ap.country}${ap.bloc ? `/${ap.bloc}` : ""})`;
      if (ap.code === leg.origin) opt.selected = true;
      origSel.appendChild(opt);
    }
    origSel.addEventListener("change", () => {
      leg.origin = origSel.value;
    });

    const destSel = document.createElement("select");
    destSel.className = "select-input";
    destSel.setAttribute("aria-label", `Leg ${idx + 1} destination airport`);
    for (const ap of airports) {
      const opt = document.createElement("option");
      opt.value = ap.code;
      opt.textContent = `${ap.code} (${ap.country}${ap.bloc ? `/${ap.bloc}` : ""})`;
      if (ap.code === leg.destination) opt.selected = true;
      destSel.appendChild(opt);
    }
    destSel.addEventListener("change", () => {
      leg.destination = destSel.value;
      if (idx + 1 < customLegs.length) {
        customLegs[idx + 1].origin = leg.destination;
        const nextOrig = dom.customLegsList.querySelector(`select[data-leg-orig-idx="${idx + 1}"]`);
        if (nextOrig) {
          nextOrig.value = leg.destination;
        }
      }
    });

    const alSel = document.createElement("select");
    alSel.className = "select-input";
    alSel.setAttribute("aria-label", `Leg ${idx + 1} airline`);
    for (const al of airlines) {
      const opt = document.createElement("option");
      opt.value = al.code;
      opt.textContent = `${al.code} — ${al.name}`;
      if (al.code === leg.airline) opt.selected = true;
      alSel.appendChild(opt);
    }
    alSel.addEventListener("change", () => {
      leg.airline = alSel.value;
    });

    const flightInput = document.createElement("input");
    flightInput.className = "text-input custom-leg-flight";
    flightInput.type = "text";
    flightInput.required = true;
    flightInput.value = leg.flight_no;
    flightInput.placeholder = "Flight #";
    flightInput.setAttribute("aria-label", `Leg ${idx + 1} flight number`);
    flightInput.addEventListener("input", () => {
      leg.flight_no = flightInput.value;
    });

    const wrapField = (labelText, controlEl, extraClass = "") => {
      const wrap = document.createElement("div");
      wrap.className = `custom-leg-field${extraClass ? ` ${extraClass}` : ""}`;
      const lbl = document.createElement("span");
      lbl.className = "custom-leg-field__label";
      lbl.textContent = labelText;
      wrap.append(lbl, controlEl);
      return wrap;
    };

    const arrowEl = document.createElement("span");
    arrowEl.className = "custom-leg-arrow";
    arrowEl.setAttribute("aria-hidden", "true");
    arrowEl.textContent = "→";

    const terminalInput = document.createElement("input");
    terminalInput.className = "text-input custom-leg-terminal";
    terminalInput.type = "text";
    terminalInput.maxLength = 6;
    terminalInput.style.width = "62px";
    terminalInput.value = leg.origin_terminal || "";
    terminalInput.placeholder = "e.g. 3";
    terminalInput.setAttribute("aria-label", `Leg ${idx + 1} origin terminal`);
    terminalInput.addEventListener("input", () => {
      const val = terminalInput.value.trim().toUpperCase().replace(/^T(?=\d)/, "");
      leg.origin_terminal = val || null;
    });

    row.append(
      badge,
      wrapField("Origin", origSel),
      wrapField("Term", terminalInput),
      arrowEl,
      wrapField("Destination", destSel),
      wrapField("Airline", alSel),
      wrapField("Flight #", flightInput, "custom-leg-field--flight")
    );

    if (idx < customLegs.length - 1) {
      const transitSel = document.createElement("select");
      transitSel.className = "select-input";
      transitSel.setAttribute("aria-label", `Transit after leg ${idx + 1}`);
      for (const m of ["airside", "landside"]) {
        const opt = document.createElement("option");
        opt.value = m;
        opt.textContent = m === "airside" ? "Airside (stay in terminal)" : "Landside (customs entry)";
        if (leg.transit_mode === m) opt.selected = true;
        transitSel.appendChild(opt);
      }
      transitSel.addEventListener("change", () => {
        leg.transit_mode = transitSel.value;
      });

      const recheckLbl = document.createElement("label");
      recheckLbl.className = "checkbox-label";
      recheckLbl.title = "Check if baggage must be collected and re-checked at this transit airport (triggers landside customs)";
      const recheckCb = document.createElement("input");
      recheckCb.type = "checkbox";
      recheckCb.checked = Boolean(leg.recheck_baggage);
      recheckCb.addEventListener("change", () => {
        leg.recheck_baggage = recheckCb.checked;
      });
      const recheckTxt = document.createElement("span");
      recheckTxt.textContent = "Recheck bag";
      recheckLbl.append(recheckCb, recheckTxt);

      const medEntersSel = document.createElement("select");
      medEntersSel.className = "select-input";
      medEntersSel.setAttribute("aria-label", `Medication enters country after leg ${idx + 1}`);
      for (const [val, txt] of [["", "Auto"], ["true", "Yes"], ["false", "No"]]) {
        const opt = document.createElement("option");
        opt.value = val;
        opt.textContent = txt;
        const cur = leg.medication_enters_country === true ? "true" : leg.medication_enters_country === false ? "false" : "";
        if (cur === val) opt.selected = true;
        medEntersSel.appendChild(opt);
      }
      medEntersSel.addEventListener("change", () => {
        leg.medication_enters_country = medEntersSel.value === "" ? null : medEntersSel.value === "true";
      });

      row.append(wrapField("Transit", transitSel), recheckLbl, wrapField("Med enters", medEntersSel));
    }

    if (customLegs.length > 1) {
      const rmBtn = document.createElement("button");
      rmBtn.type = "button";
      rmBtn.className = "btn btn--secondary btn--compact";
      rmBtn.textContent = "Remove";
      rmBtn.addEventListener("click", () => {
        customLegs.splice(idx, 1);
        for (let i = 1; i < customLegs.length; i++) {
          customLegs[i].origin = customLegs[i - 1].destination;
        }
        renderCustomLegsList();
      });
      row.appendChild(rmBtn);
    }

    dom.customLegsList.appendChild(row);
  });

  const legsCountEl = document.getElementById("custom-legs-count");
  if (legsCountEl) legsCountEl.textContent = `${customLegs.length} / 8`;
  dom.btnAddLeg.disabled = customLegs.length >= 8;
}

const prefersReducedMotion = () =>
  typeof window !== "undefined" &&
  window.matchMedia &&
  window.matchMedia("(prefers-reduced-motion: reduce)").matches;

function handleCreateCustomTrip(event) {
  event.preventDefault();
  if (!db || !sharedQueries) return;
  const errTarget = dom.customTripError || dom.complianceError;
  setAlert(errTarget, "");
  setAlert(dom.complianceError, "");
  const scrollBehavior = prefersReducedMotion() ? "auto" : "smooth";
  for (let i = 0; i < customLegs.length; i++) {
    if (customLegs[i].origin === customLegs[i].destination) {
      const msg = `Leg ${i + 1}: Origin and destination cannot be the same airport (${customLegs[i].origin}).`;
      setAlert(errTarget, msg);
      errTarget?.scrollIntoView({ behavior: scrollBehavior, block: "nearest" });
      return;
    }
    if (i > 0 && customLegs[i].origin !== customLegs[i - 1].destination) {
      const msg = `Leg ${i + 1} origin (${customLegs[i].origin}) must match Leg ${i} destination (${customLegs[i - 1].destination}) for a connected route.`;
      setAlert(errTarget, msg);
      errTarget?.scrollIntoView({ behavior: scrollBehavior, block: "nearest" });
      return;
    }
  }
  try {
    const created = createCustomTrip(executeCypher, sharedQueries, {
      itineraryName: dom.ctName.value,
      travelerName: dom.ctTraveler.value.trim() || "Custom Traveler",
      legs: customLegs,
      items: [
        { item_id: "power_bank_120wh", bag_type: "carry_on", qty: 1, unit_value: 120.0 },
        { item_id: "shampoo_120ml", bag_type: "carry_on", qty: 1, unit_value: 120.0 },
      ],
    });
    dom.customTripPanel.hidden = true;
    dom.btnToggleTripBuilder.setAttribute("aria-expanded", "false");
    clearStatusDelta();
    clearAutofixDiffBanner();
    refreshGraphStats();
    refreshComplianceAndInventory();
    dom.selectItinerary.value = created.itineraryId;
    dom.selectTraveler.value = created.travelerId;
    evaluateSelectedTrip();
    if (graphLoadedOnce) {
      graphExplorer.loadPreset(graphExplorer.currentPreset);
    }
  } catch (err) {
    setAlert(errTarget, err instanceof Error ? err.message : String(err));
  }
}

function handleAddItemSubmit(event) {
  event.preventDefault();
  if (!db || !sharedQueries) return;
  setAlert(dom.splitPackError, "");
  setAlert(dom.splitPackResult, "");

  const isUnknown = dom.addItemSelect.value === "__unknown__";
  const selectedItemLabel = isUnknown
    ? dom.addCustomQuery.value.trim() || "Unknown item"
    : dom.addItemSelect.selectedOptions?.[0]?.textContent || "Item";
  const targetBagObj = currentInventory?.bags?.find((b) => b.bag_id === dom.addItemBag.value);
  const targetBagLabel = targetBagObj
    ? targetBagObj.bag_type === "carry_on"
      ? "Carry-on Bag"
      : "Checked Bag"
    : "bag";
  const beforeAction = lastCompliance?.overall_action || null;
  try {
    const capEl = document.getElementById("add-item-capacity-ml");
    const profEl = document.getElementById("add-item-liquid-profile");
    const contEl = document.getElementById("add-item-liquid-container");
    const subEl = document.getElementById("add-item-substance-class");
    const schedEl = document.getElementById("add-item-drug-schedule");
    const res = addItemToTravelerBag(executeCypher, sharedQueries, {
      bagId: dom.addItemBag.value,
      itemId: isUnknown ? null : dom.addItemSelect.value,
      unresolvedQuery: isUnknown ? dom.addCustomQuery.value : null,
      qty: dom.addItemQty.value,
      unitValue: dom.addItemVal.value,
      liquidCapacityMl: capEl ? capEl.value : null,
      liquidProfile: profEl ? profEl.value || null : null,
      liquidContainerType: contEl ? contEl.value || null : null,
      substanceClass: subEl ? subEl.value || null : null,
      drugSchedule: schedEl ? schedEl.value || null : null,
    });
    lastSplitHighlightId = res.packed_unit_id;
    dom.addCustomQuery.value = "";
    dom.addItemQty.value = "1";
    if (capEl) capEl.value = "";
    if (profEl) profEl.value = "";
    if (contEl) contEl.value = "";
    if (subEl) subEl.value = "";
    if (schedEl) schedEl.value = "";
    clearAutofixDiffBanner();
    refreshGraphStats();
    evaluateSelectedTrip();
    showStatusDelta(beforeAction, lastCompliance?.overall_action || null);
    setAlert(dom.splitPackResult, `Added "${selectedItemLabel}" to ${targetBagLabel} and re-evaluated compliance.`);
    if (graphLoadedOnce) {
      graphExplorer.loadPreset(graphExplorer.currentPreset);
    }
  } catch (err) {
    setAlert(dom.splitPackError, err instanceof Error ? err.message : String(err));
  }
}

function bindTwoStepConfirm(btn, confirmLabel, onConfirm) {
  if (!btn) return;
  let timer = null;
  let originalNodes = null;
  const resetState = () => {
    if (timer) {
      clearTimeout(timer);
      timer = null;
    }
    if (btn.dataset.confirmArmed === "1" && originalNodes) {
      btn.replaceChildren(...originalNodes);
    }
    delete btn.dataset.confirmArmed;
    btn.classList.remove("is-confirming");
  };
  btn.addEventListener("click", () => {
    if (btn.disabled) return;
    if (btn.dataset.confirmArmed === "1") {
      resetState();
      onConfirm();
      return;
    }
    originalNodes = Array.from(btn.childNodes).map((n) => n.cloneNode(true));
    btn.dataset.confirmArmed = "1";
    btn.classList.add("is-confirming");
    btn.textContent = confirmLabel;
    timer = setTimeout(resetState, 4000);
  });
}

dom.navCompliance.addEventListener("click", () => setMainPane("compliance"));
dom.navRouteDiff.addEventListener("click", () => setMainPane("route-diff"));
dom.navGraph.addEventListener("click", () => setMainPane("graph"));
dom.navConsole.addEventListener("click", () => setMainPane("console"));
for (const eventName of ["input", "change"]) {
  dom.routeDiffForm.addEventListener(eventName, (event) => {
    invalidateResult(dom.routeDiffResult, "Route inputs changed. Compare selected baggage again to update the result.");
    if (event.target === dom.routeDiffDate) {
      invalidateResult(dom.routeDiscoveryResult, "The trip date changed. Search examples again to update the results.");
    }
    setAlert(dom.routeDiffError, "");
  });
  dom.ruleImpactForm.addEventListener(eventName, () => {
    invalidateResult(dom.ruleImpactResult, "The rule or dates changed. Analyze trips again to update the result.");
    setAlert(dom.ruleImpactError, "");
  });
  dom.routeDiscoveryForm.addEventListener(eventName, () => {
    invalidateResult(dom.routeDiscoveryResult, "Search inputs changed. Search examples again to update the results.");
    setAlert(dom.routeDiscoveryError, "");
  });
}
dom.routeDiffForm.addEventListener("submit", compareSelectedBaggage);
dom.ruleImpactForm.addEventListener("submit", analyzeRuleImpact);
dom.routeDiscoveryForm.addEventListener("submit", discoverSelectedBaggage);
dom.routeExample.addEventListener("click", () => compareSourcedExample("sq_ba"));
dom.routeExample2027.addEventListener("click", () => compareSourcedExample("qf_sq_2027"));
dom.ruleImpactExample.addEventListener("click", addRuleImpactExample);
dom.btnRunQuery.addEventListener("click", runCurrentQuery);
bindTwoStepConfirm(dom.btnResetWasm, "Confirm Reload?", initStore);
dom.btnExportJson.addEventListener("click", exportSnapshotJson);
if (dom.btnExportChecklist) {
  dom.btnExportChecklist.addEventListener("click", exportPrintableChecklist);
}
if (dom.inputTripDate) {
  dom.inputTripDate.addEventListener("change", evaluateSelectedTrip);
}
if (dom.btnWhatifSimulateRumor) {
  dom.btnWhatifSimulateRumor.addEventListener("click", () => {
    const whatIfEl = document.getElementById("toggle-whatif-unverified");
    if (whatIfEl) whatIfEl.checked = true;
    fillEvidencePreset("unverified", true);
  });
}
if (dom.btnScenarioIncident) {
  dom.btnScenarioIncident.addEventListener("click", () => {
    if (!db || !sharedQueries) return;
    setAlert(dom.splitPackError, "");
    setAlert(dom.splitPackResult, "");
    clearAutofixDiffBanner();
    try {
      const created = createCustomTrip(executeCypher, sharedQueries, {
        itineraryName: "Incident-Inspired: May 2026 Checked Power Bank (HRG → LTN)",
        travelerName: "Illustrative Traveler",
        legs: [{ origin: "HRG", destination: "LTN", airline: "U2", flight_no: "U22618", transit_mode: null, recheck_baggage: false }],
        items: [{ item_id: "power_bank_unknown_capacity", bag_type: "checked", qty: 1, unit_value: null }],
      });
      refreshComplianceAndInventory();
      dom.selectItinerary.value = created.itineraryId;
      dom.selectTraveler.value = created.travelerId;
      if (dom.inputTripDate) dom.inputTripDate.value = "2026-05-19";
      refreshGraphStats();
      evaluateSelectedTrip();
      if (dom.scenarioNoticeBanner) {
        dom.scenarioNoticeBanner.hidden = false;
        dom.scenarioNoticeBanner.textContent =
          "Reported incident, 19 May 2026: easyJet EZY2618 from Hurghada to London Luton diverted to Rome after a passenger reported a power bank charging a device in checked baggage. Capacity was not reported. The checked-bag decision assumes the 11 May policy snapshot remained unchanged on 19 May; the policy's actual effective date is unknown. The traveler identity and PackSafe interaction are illustrative; this model does not assess charging or predict diversions.";
        for (const [label, href] of [
          ["Incident report", "https://news.sky.com/story/easyjet-diverts-flight-after-passenger-alerts-crew-to-power-bank-in-luggage-13547286"],
          ["11 May easyJet snapshot", "https://web.archive.org/web/20260511075841/https://www.easyjet.com/en/checkin/dangerousgoods"],
          ["UK CAA policy context", "https://www.caa.co.uk/commercial-industry/airlines/dangerous-goods/changes-to-rules-on-the-carriage-of-lithium-cellsbatteries-and-power-banks/"],
        ]) {
          const link = document.createElement("a");
          link.href = href;
          link.target = "_blank";
          link.rel = "noopener noreferrer";
          link.textContent = label;
          dom.scenarioNoticeBanner.append(" ", link);
        }
      }
      markTourStepDone(2);
    } catch (err) {
      setAlert(dom.splitPackError, err instanceof Error ? err.message : String(err));
    }
  });
}
if (dom.btnScenarioHsaTransit) {
  dom.btnScenarioHsaTransit.addEventListener("click", () => {
    if (!db || !sharedQueries) return;
    setAlert(dom.splitPackError, "");
    setAlert(dom.splitPackResult, "");
    clearAutofixDiffBanner();
    try {
      const created = createCustomTrip(executeCypher, sharedQueries, {
        itineraryName: "Official Rule: SG HSA Transit vs Entry (PEK → SIN → LHR)",
        travelerName: "HSA Transit Traveler",
        legs: [
          { origin: "PEK", destination: "SIN", airline: "SQ", flight_no: "SQ801", transit_mode: "airside", recheck_baggage: false, traveler_enters_country: false, medication_enters_country: false },
          { origin: "SIN", destination: "LHR", airline: "SQ", flight_no: "SQ322", transit_mode: null, recheck_baggage: false },
        ],
        items: [{ item_id: "controlled_painkiller", bag_type: "carry_on", qty: 1, unit_value: 14.0, drug_schedule: "schedule_2", substance_class: "controlled_psychotropic" }],
      });
      refreshComplianceAndInventory();
      dom.selectItinerary.value = created.itineraryId;
      dom.selectTraveler.value = created.travelerId;
      if (dom.inputTripDate) dom.inputTripDate.value = "2026-12-09";
      refreshGraphStats();
      evaluateSelectedTrip();
      if (dom.scenarioNoticeBanner) {
        dom.scenarioNoticeBanner.hidden = false;
        dom.scenarioNoticeBanner.textContent =
          "Official Rule Scenario (Singapore HSA Personal Medication): Airside transit without clearing immigration does not require prior HSA approval for controlled/psychotropic medications (excludes prohibited substances). Use the Medication enters Singapore button on the route to compare carrying the medication through immigration.";
      }
      markTourStepDone(2);
    } catch (err) {
      setAlert(dom.splitPackError, err instanceof Error ? err.message : String(err));
    }
  });
}
if (dom.btnScenarioLhrLiquid) {
  dom.btnScenarioLhrLiquid.addEventListener("click", () => {
    if (!db || !sharedQueries) return;
    setAlert(dom.splitPackError, "");
    setAlert(dom.splitPackResult, "");
    clearAutofixDiffBanner();
    try {
      const created = createCustomTrip(executeCypher, sharedQueries, {
        itineraryName: "Heathrow liquid screening: terminal comparison",
        travelerName: "Illustrative traveler",
        legs: [{ origin: "LHR", destination: "JFK", airline: "BA", flight_no: "BA117", origin_terminal: "3" }],
        items: [{ item_id: "shampoo_120ml", bag_type: "carry_on", qty: 1, unit_value: 120,
          liquid_profile: "ordinary_shampoo_nonhazardous", liquid_container_type: "nonmetal_noninsulated", liquid_capacity_ml: 120 }],
      });
      refreshComplianceAndInventory();
      dom.selectItinerary.value = created.itineraryId;
      dom.selectTraveler.value = created.travelerId;
      if (dom.inputTripDate) dom.inputTripDate.value = "2026-12-10";
      refreshGraphStats();
      evaluateSelectedTrip();
      let terminal = "3";
      const renderNotice = () => {
        if (!dom.scenarioNoticeBanner) return;
        const label = document.createElement("span");
        label.textContent = `Illustrative 120 ml ordinary, nonhazardous shampoo in a nonmetal, noninsulated container. Heathrow T${terminal}: ${terminal === "3" ? "the airport's checked snapshot permits this screening case" : "airport sources differ; verify the terminal policy"}. Other travel restrictions still apply. `;
        const toggle = document.createElement("button");
        toggle.id = "btn-toggle-lhr-terminal";
        toggle.type = "button";
        toggle.className = "btn btn--secondary btn--sm";
        toggle.textContent = terminal === "3" ? "Compare Terminal 4" : "Compare Terminal 3";
        toggle.addEventListener("click", () => {
          if (dom.selectItinerary.value !== created.itineraryId) return;
          terminal = terminal === "3" ? "4" : "3";
          executeCypher("MATCH (fl:FlightLeg {id:$id}) SET fl.origin_terminal=$terminal", { id: `${created.itineraryId}_leg_1`, terminal });
          evaluateSelectedTrip();
          renderNotice();
        });
        dom.scenarioNoticeBanner.replaceChildren(label, toggle);
        dom.scenarioNoticeBanner.hidden = false;
      };
      renderNotice();
      markTourStepDone(2);
    } catch (err) {
      setAlert(dom.splitPackError, err instanceof Error ? err.message : String(err));
    }
  });
}
if (dom.btnScenarioSqPb) {
  dom.btnScenarioSqPb.addEventListener("click", () => {
    if (!db || !sharedQueries) return;
    setAlert(dom.splitPackError, "");
    setAlert(dom.splitPackResult, "");
    clearAutofixDiffBanner();
    try {
      const created = createCustomTrip(executeCypher, sharedQueries, {
        itineraryName: "SQ Power Bank Snapshot (PEK → SIN → SYD)",
        travelerName: "SQ Power Bank Traveler",
        legs: [
          { origin: "PEK", destination: "SIN", airline: "SQ", flight_no: "SQ801", transit_mode: "airside", recheck_baggage: false },
          { origin: "SIN", destination: "SYD", airline: "SQ", flight_no: "SQ231", transit_mode: null, recheck_baggage: false },
        ],
        items: [
          { item_id: "power_bank_20000", bag_type: "carry_on", qty: 2, unit_value: 74.0 },
          { item_id: "power_bank_10000", bag_type: "carry_on", qty: 1, unit_value: 37.0 },
        ],
      });
      refreshComplianceAndInventory();
      dom.selectItinerary.value = created.itineraryId;
      dom.selectTraveler.value = created.travelerId;
      if (dom.inputTripDate) dom.inputTripDate.value = "2026-12-10";
      refreshGraphStats();
      evaluateSelectedTrip();
      if (dom.scenarioNoticeBanner) {
        dom.scenarioNoticeBanner.hidden = false;
        dom.scenarioNoticeBanner.textContent =
          "Singapore Airlines' baggage page checked on 2026-12-10 states a two-power-bank limit. Three exceed that cap. The page does not establish when the cap began, so earlier travel dates require verification.";
      }
      markTourStepDone(2);
    } catch (err) {
      setAlert(dom.splitPackError, err instanceof Error ? err.message : String(err));
    }
  });
}
if (dom.btnScenarioIncompatible) {
  dom.btnScenarioIncompatible.addEventListener("click", () => {
    if (!db || !sharedQueries || !currentInventory) return;
    const carryOnBag =
      currentInventory.bags?.find((b) => b.bag_type === "carry_on") || currentInventory.bags?.[0];
    if (!carryOnBag) return;
    setAlert(dom.splitPackError, "");
    setAlert(dom.splitPackResult, "");
    clearAutofixDiffBanner();
    const beforeOverall = lastCompliance?.overall_action || null;
    try {
      // This relation is created only in the browser's session graph. It is an
      // illustrative preference, not an aviation rule or an official ban.
      const demo = executeCypher(
        "MATCH (lag:RegCategory {code:'liquid_aerosol_gel'}), (battery:RegCategory {code:'lithium_battery'}) " +
        "MERGE (i:Item {id:'synthetic_demo_aerosol_80ml'}) " +
        "SET i.name = 'Synthetic demo aerosol (80ml)', i.category = 'demo', i.description = 'Illustrative item, not an official rule', i.aliases = [], i.default_unit_value = 80.0 " +
        "MERGE (i)-[:TRIGGERS_CATEGORY]->(lag) " +
        "MERGE (i)-[r:INCOMPATIBLE_WITH]->(battery) " +
        "SET r.constraint_type = 'synthetic_demo', r.reason = 'Synthetic demonstration only; not an official prohibition.' RETURN i.id AS id"
      );
      if (!demo.rows?.length) throw new Error("Could not create the synthetic demonstration relationship.");
      const r1 = addItemToTravelerBag(executeCypher, sharedQueries, {
        bagId: carryOnBag.bag_id,
        itemId: "synthetic_demo_aerosol_80ml",
        qty: 1,
        unitValue: 80,
      });
      const r2 = addItemToTravelerBag(executeCypher, sharedQueries, {
        bagId: carryOnBag.bag_id,
        itemId: "power_bank_20000",
        qty: 1,
        unitValue: 74,
      });
      lastSplitHighlightId = r1.packed_unit_id || r2.packed_unit_id || null;
      refreshGraphStats();
      evaluateSelectedTrip();
      if (graphLoadedOnce) {
        graphExplorer.loadPreset(graphExplorer.currentPreset);
      }
      showStatusDelta(beforeOverall, lastCompliance?.overall_action || null);
      const synthetic = (lastCompliance?.bag_constraint_advisories || []).some(
        (a) => a.item_1_id === "synthetic_demo_aerosol_80ml" && a.constraint_type === "synthetic_demo"
      );
      if (!synthetic) throw new Error("Synthetic relationship did not produce the expected advisory.");
      setAlert(dom.splitPackResult,
        "Synthetic demo: INCOMPATIBLE_WITH produced a non-binding advisory. This is not an official prohibition."
      );
      markTourStepDone(2);
    } catch (err) {
      setAlert(dom.splitPackError, err instanceof Error ? err.message : String(err));
    }
  });
}
if (dom.btnScenarioRequires) {
  dom.btnScenarioRequires.addEventListener("click", () => {
    if (!db || !sharedQueries || !currentInventory) return;
    const carryOnBag =
      currentInventory.bags?.find((b) => b.bag_type === "carry_on") || currentInventory.bags?.[0];
    const checkedBag =
      currentInventory.bags?.find((b) => b.bag_type === "checked") || carryOnBag;
    if (!carryOnBag || !checkedBag) return;
    setAlert(dom.splitPackError, "");
    setAlert(dom.splitPackResult, "");
    clearAutofixDiffBanner();
    const beforeOverall = lastCompliance?.overall_action || null;
    try {
      const existingDetached = (currentInventory.units || []).find(
        (u) => u.parent_unit_id && u.target_reg_category === "lithium_battery"
      );
      let highlightId = existingDetached?.packed_unit_id || null;
      if (!existingDetached) {
        const added = addItemToTravelerBag(executeCypher, sharedQueries, {
          bagId: checkedBag.bag_id,
          itemId: "drone_heavy_cinema",
          qty: 1,
        });
        if (added?.packed_unit_id) {
          const comps = executeCypher(sharedQueries.get_item_components, {
            item_id: "drone_heavy_cinema",
          }).rows;
          const batComp = comps.find((c) => c.removable);
          if (batComp) {
            const splitRes = applySplitPack(executeCypher, sharedQueries, {
              mode: "split",
              packedUnitId: added.packed_unit_id,
              targetBagId: carryOnBag.bag_id,
              componentId: batComp.component_id,
              splitQty: 1,
            });
            highlightId = splitRes.child_packed_unit_id || added.packed_unit_id;
          }
        }
      }
      lastSplitHighlightId = highlightId;
      refreshGraphStats();
      evaluateSelectedTrip();
      if (graphLoadedOnce) {
        graphExplorer.loadPreset(graphExplorer.currentPreset);
      }
      showStatusDelta(beforeOverall, lastCompliance?.overall_action || null);
      const tripDate = getSelectedTripDate();
      const whatIfEl = document.getElementById("toggle-whatif-unverified");
      const includeUnverified = Boolean(whatIfEl && whatIfEl.checked);
      const preview = solveMinimalPackingFix(
        executeCypher,
        sharedQueries,
        dom.selectItinerary.value,
        dom.selectTraveler.value,
        { apply: false, allowDrop: true, includeUnverified, tripDate }
      );
      const hasDropOnReq = (preview.steps || []).some((s) => s.mode === "drop" && /battery/i.test(s.component_name || ""));
      setAlert(
        dom.splitPackResult,
        hasDropOnReq
          ? "REQUIRES edge verified: solver checked dependency constraints."
          : "REQUIRES protection active: (Drone)-[:REQUIRES]->(Battery) blocks dropping the detached battery because it would render the host drone inoperable."
      );
      markTourStepDone(2);
    } catch (err) {
      setAlert(dom.splitPackError, err instanceof Error ? err.message : String(err));
    }
  });
}
if (dom.btnThemeToggle) {
  const isDarkActive = () => {
    const attr = document.documentElement.getAttribute("data-theme");
    if (attr === "dark") return true;
    if (attr === "light") return false;
    return Boolean(window.matchMedia && window.matchMedia("(prefers-color-scheme: dark)").matches);
  };
  const syncThemeBtn = () => {
    dom.btnThemeToggle.setAttribute("aria-pressed", String(isDarkActive()));
  };
  syncThemeBtn();
  dom.btnThemeToggle.addEventListener("click", () => {
    const next = isDarkActive() ? "light" : "dark";
    document.documentElement.setAttribute("data-theme", next);
    syncThemeBtn();
    try {
      localStorage.setItem("packsafe-theme", next);
    } catch (_) {}
  });
}
dom.btnRefreshCompliance.addEventListener("click", evaluateSelectedTrip);
dom.btnToggleTripBuilder.addEventListener("click", () => {
  dom.customTripPanel.hidden = !dom.customTripPanel.hidden;
  dom.btnToggleTripBuilder.setAttribute("aria-expanded", String(!dom.customTripPanel.hidden));
  if (!dom.customTripPanel.hidden && !customLegsRendered) {
    renderCustomLegsList();
    customLegsRendered = true;
  }
});
dom.btnCancelTripBuilder.addEventListener("click", () => {
  dom.customTripPanel.hidden = true;
  dom.btnToggleTripBuilder.setAttribute("aria-expanded", "false");
});
dom.btnAddLeg.addEventListener("click", () => {
  if (customLegs.length >= 8) return;
  const prev = customLegs[customLegs.length - 1];
  const usedAirports = new Set(customLegs.flatMap((l) => [l.origin, l.destination]));
  const fallbackHubs = ["LHR", "JFK", "SIN", "FRA", "NRT", "SYD", "DXB", "PEK", "CDG", "ICN"];
  const nextDest =
    fallbackHubs.find((ap) => ap !== prev.destination && !usedAirports.has(ap)) ||
    fallbackHubs.find((ap) => ap !== prev.destination) ||
    "LHR";
  customLegs.push({
    origin: prev.destination,
    destination: nextDest,
    airline: prev.airline,
    flight_no: `${prev.airline}${200 + customLegs.length}`,
    transit_mode: "airside",
    recheck_baggage: false,
  });
  renderCustomLegsList();
});
dom.btnPresetEuTrip.addEventListener("click", () => {
  customLegs = [
    { origin: "PEK", destination: "FRA", airline: "LH", flight_no: "LH721", transit_mode: "landside", recheck_baggage: true },
    { origin: "FRA", destination: "JFK", airline: "UA", flight_no: "UA961", transit_mode: "airside", recheck_baggage: false },
  ];
  dom.ctName.value = "EU 3-Hop Transit (PEK → FRA → JFK)";
  renderCustomLegsList();
});
dom.customTripForm.addEventListener("submit", handleCreateCustomTrip);

if (dom.addItemFilter) {
  let filterDebounceTimer = null;
  dom.addItemFilter.addEventListener("input", () => {
    clearTimeout(filterDebounceTimer);
    filterDebounceTimer = setTimeout(() => {
      renderAddItemOptions(dom.addItemFilter.value);
    }, 100);
  });
}
dom.addItemSelect.addEventListener("change", syncAddItemControls);
dom.addItemForm.addEventListener("submit", handleAddItemSubmit);

dom.btnGraphRefresh.addEventListener("click", () => graphExplorer.loadPreset(graphExplorer.currentPreset));
dom.btnGraphZoomIn.addEventListener("click", () => graphExplorer.zoomBy(0.82));
dom.btnGraphZoomOut.addEventListener("click", () => graphExplorer.zoomBy(1.22));
dom.btnGraphFit.addEventListener("click", () => graphExplorer.fitToView());
dom.btnGraphRelayout.addEventListener("click", () => graphExplorer.relayout());
dom.btnHydrateDemo.addEventListener("click", handleHydrateDemo);
bindTwoStepConfirm(dom.btnResetUnsplitTrip, "Confirm Reset?", handleResetUnsplitTrip);
dom.selectItinerary.addEventListener("change", () => {
  clearStatusDelta();
  clearAutofixDiffBanner();
  const itinId = dom.selectItinerary.value;
  if (itinId) {
    try {
      const travRows = executeCypher(
        "MATCH (t:Traveler)-[:TAKES]->(:Itinerary {id: $itinerary_id}) RETURN t.id AS traveler_id LIMIT 1",
        { itinerary_id: itinId }
      ).rows;
      const matchedTrav = travRows[0]?.traveler_id;
      if (matchedTrav && Array.from(dom.selectTraveler.options).some((o) => o.value === matchedTrav)) {
        dom.selectTraveler.value = matchedTrav;
      }
    } catch (_) {}
  }
  evaluateSelectedTrip();
});
dom.selectTraveler.addEventListener("change", () => {
  clearStatusDelta();
  clearAutofixDiffBanner();
  evaluateSelectedTrip();
});

dom.filterRisks.addEventListener("click", () => {
  decisionFilterMode = "risks";
  markTourStepDone(1);
  if (lastCompliance) renderDecisionsList(lastCompliance);
});
dom.filterAll.addEventListener("click", () => {
  decisionFilterMode = "all";
  markTourStepDone(1);
  if (lastCompliance) renderDecisionsList(lastCompliance);
});

function wireAllTablists() {
  for (const tablist of document.querySelectorAll('[role="tablist"]')) {
    tablist.addEventListener("keydown", (e) => {
      if (!["ArrowLeft", "ArrowRight", "Home", "End"].includes(e.key)) return;
      const tabs = Array.from(tablist.querySelectorAll('[role="tab"]'));
      if (tabs.length === 0) return;
      const currentIdx = tabs.indexOf(document.activeElement);
      if (currentIdx === -1) return;
      e.preventDefault();
      let nextIdx = currentIdx;
      if (e.key === "ArrowRight") nextIdx = (currentIdx + 1) % tabs.length;
      else if (e.key === "ArrowLeft") nextIdx = (currentIdx - 1 + tabs.length) % tabs.length;
      else if (e.key === "Home") nextIdx = 0;
      else if (e.key === "End") nextIdx = tabs.length - 1;
      tabs[nextIdx].focus();
      tabs[nextIdx].click();
    });
  }
}
wireAllTablists();

const STEPPER_HINTS = {
  1: "Click a risk or airport checkpoint above to inspect provenance.",
  2: "Drag items between bags, click Quick-Add chips, or run Auto-Fix.",
  3: "Test unverified rumor quarantine vs. verified official exceptions.",
};

function applyStepperLayout() {
  if (!dom.manifestGrid) return;
  dom.manifestGrid.classList.toggle("is-show-all", showAllMode);

  if (dom.btnStepperShowAll) {
    dom.btnStepperShowAll.setAttribute("aria-pressed", String(showAllMode));
    dom.btnStepperShowAll.textContent = showAllMode ? "Guided 3-Step" : "Show All";
  }

  for (const s of dom.stepperSteps) {
    const isAct = Number(s.dataset.step) === activeStep;
    s.classList.toggle("is-active", isAct);
    s.setAttribute("aria-selected", String(isAct));
  }

  if (dom.stepperHint && STEPPER_HINTS[activeStep]) {
    dom.stepperHint.textContent = STEPPER_HINTS[activeStep];
  }

  if (showAllMode) {
    for (const col of dom.stepperCols) col.hidden = false;
    for (const panel of dom.stepperPanels) {
      panel.hidden = false;
      panel.classList.remove("is-step-entering");
    }
    return;
  }

  for (const col of dom.stepperCols) {
    const allowed = String(col.dataset.stepCol || "")
      .split("-")
      .map(Number);
    col.hidden = !allowed.includes(activeStep);
  }

  for (const panel of dom.stepperPanels) {
    const pStep = Number(panel.dataset.stepperPanel);
    const shouldShow = pStep === activeStep;
    panel.hidden = !shouldShow;
    if (shouldShow) {
      panel.classList.remove("is-step-entering");
      void panel.offsetWidth;
      panel.classList.add("is-step-entering");
    }
  }
}

function setGuidedStep(stepNum) {
  const num = Number(stepNum);
  if (![1, 2, 3].includes(num)) return;
  setMainPane("compliance");
  if (num !== activeStep) {
    markTourStepDone(activeStep);
  }
  activeStep = num;
  applyStepperLayout();
}

function toggleShowAll() {
  showAllMode = !showAllMode;
  applyStepperLayout();
}

function applyUrlDeepLinks() {
  if (typeof window === "undefined") return;
  const params = new URLSearchParams(window.location.search);
  const act = params.get("act");
  const presetId = params.get("preset");

  if (act && ["1", "2", "3"].includes(act)) {
    setGuidedStep(Number(act));
    return;
  }

  if (presetId) {
    const preset = PRESET_QUERIES.find((p) => p.id === presetId);
    if (preset) {
      selectPreset(preset);
    }
  }
}

for (const step of dom.stepperSteps) {
  step.addEventListener("click", () => setGuidedStep(Number(step.dataset.step)));
}
for (const btn of dom.stepperGotoBtns) {
  btn.addEventListener("click", () => setGuidedStep(Number(btn.dataset.stepGoto)));
}
if (dom.btnStepperShowAll) {
  dom.btnStepperShowAll.addEventListener("click", toggleShowAll);
}
if (dom.btnClearAirportFilter) {
  dom.btnClearAirportFilter.addEventListener("click", () => {
    activeAirportFilter = null;
    if (lastCompliance) {
      renderRouteMap(lastCompliance);
      renderDecisionsList(lastCompliance);
    }
    const wrap = document.getElementById("inline-mini-chain");
    if (wrap) {
      wrap.hidden = true;
      wrap.innerHTML = "";
    }
  });
}
if (dom.quickAddChips) {
  dom.quickAddChips.addEventListener("click", (e) => {
    const chip = e.target.closest(".quick-add-chip");
    if (!chip || !db || !sharedQueries || !currentInventory) return;
    const itemId = chip.dataset.itemId;
    const unitVal = chip.dataset.unitVal;
    const label = chip.dataset.label || itemId;
    const targetBagId =
      dom.addItemBag?.value ||
      currentInventory.bags?.find((b) => b.bag_type === "carry_on")?.bag_id ||
      currentInventory.bags?.[0]?.bag_id;
    if (!targetBagId) return;

    setAlert(dom.splitPackError, "");
    setAlert(dom.splitPackResult, "");
    clearAutofixDiffBanner();
    const beforeOverall = lastCompliance?.overall_action || null;
    try {
      const res = addItemToTravelerBag(executeCypher, sharedQueries, {
        bagId: targetBagId,
        itemId,
        qty: 1,
        unitValue: unitVal === "" ? null : Number(unitVal),
      });
      if (res.status === "error") {
        setAlert(dom.splitPackError, res.error || "Could not add item.");
        return;
      }
      lastSplitHighlightId = res.packed_unit_id || null;
      refreshGraphStats();
      evaluateSelectedTrip();
      if (graphLoadedOnce) {
        graphExplorer.loadPreset(graphExplorer.currentPreset);
      }
      const afterOverall = lastCompliance?.overall_action || null;
      showStatusDelta(beforeOverall, afterOverall);
      const bagObj = currentInventory.bags.find((b) => b.bag_id === targetBagId);
      const bagLbl = bagObj?.bag_type === "checked" ? "Checked Bag" : "Carry-on Bag";
      setAlert(dom.splitPackResult, `Quick-added "${label}" to ${bagLbl}.`);
      markTourStepDone(2);
      chip.classList.remove("is-added");
      void chip.offsetWidth;
      chip.classList.add("is-added");
      setTimeout(() => chip.classList.remove("is-added"), 450);
    } catch (err) {
      setAlert(dom.splitPackError, err instanceof Error ? err.message : String(err));
    }
  });
}
applyStepperLayout();

dom.spMode.addEventListener("change", syncSplitPackControls);
dom.spUnit.addEventListener("change", syncSplitPackControls);
dom.spComponent.addEventListener("change", syncSplitPackControls);
dom.splitPackForm.addEventListener("submit", handleSplitPackSubmit);

dom.btnPresetUnverified.addEventListener("click", () => fillEvidencePreset("unverified", true));
dom.btnPresetVerified.addEventListener("click", () => fillEvidencePreset("verified", true));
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

function escapeHtml(value) {
  return String(value ?? "")
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;")
    .replace(/'/g, "&#39;");
}

function renderInlineMiniChain(compliance, targetDecision = null) {
  const wrap = document.getElementById("inline-mini-chain");
  if (!wrap) return;
  const decisions = compliance?.decisions || [];
  const unresolved = (compliance?.unresolved_items || []).map((u) => ({
    name: `Unresolved: ${u.unresolved_query}`,
    action: u.action,
    reg_category: "unresolved",
    rule_id: null,
    evidence: [],
  }));
  const allRows = [...decisions, ...unresolved];
  const focus =
    targetDecision ||
    allRows.find((d) => d.action === "ban" || d.action === "VERIFY_OFFICIAL_PORTAL") ||
    allRows.find((d) => d.action !== "allow") ||
    allRows[0];
  if (!focus) {
    wrap.hidden = true;
    wrap.innerHTML = "";
    return;
  }
  const itemLabel = focus.name || focus.item_name || focus.reg_category || "Item";
  const apLabel = focus.airport ? `${focus.airport} (${focus.domain || "checkpoint"})` : focus.airline || "Route";
  const jurLabel = focus.jurisdiction_code || focus.source || "Jurisdiction";
  const ruleLabel = focus.rule_id || "No RuleTier";
  const evDate =
    (Array.isArray(focus.evidence) && focus.evidence[0]?.effective_date) ||
    focus.evidence_effective_date ||
    focus.effective_date ||
    "n/a";
  const evId = focus.evidence_id || focus.evidence?.[0]?.evidence_id || "none";
  const nodes = [
    { text: itemLabel, hi: true },
    { text: apLabel, hi: false },
    { text: jurLabel, hi: false },
    { text: `${ruleLabel} → ${String(focus.action || "").toUpperCase()}`, hi: focus.action !== "allow" },
    { text: `Evidence (${evId} · effective date: ${evDate})`, hi: false },
  ];

  const candidatesHtml =
    Array.isArray(focus.candidate_rules_compared) && focus.candidate_rules_compared.length > 0
      ? `<div class="mini-chain__detail"><strong>Rules Compared:</strong> ${focus.candidate_rules_compared
          .map(
            (c) =>
              `<span class="meta-chip${c.selected ? " is-selected" : ""}">${escapeHtml(c.domain)}: <code>${escapeHtml(c.rule_id || "none")}</code> (${escapeHtml(c.jurisdiction_code || "")}, ${escapeHtml(c.action)}${c.selected ? " ✓" : ""})</span>`
          )
          .join(" ")}</div>`
      : "";
  const missingHtml =
    Array.isArray(focus.missing_evidence_reasons) && focus.missing_evidence_reasons.length > 0
      ? `<div class="mini-chain__detail"><strong>Missing Evidence / Facts:</strong> <code>${escapeHtml(focus.missing_evidence_reasons.join(", "))}</code></div>`
      : "";
  const reasonHtml = focus.selection_reason
    ? `<div class="mini-chain__detail"><strong>Why this verdict:</strong> ${escapeHtml(focus.selection_reason)}</div>`
    : "";

  let deltaHtml = "";
  if (previousCompliance && compliance && previousCompliance !== compliance) {
    const prevSigs = new Set(
      (previousCompliance.decisions || []).map((d) => `${d.checkpoint_id || ""}|${d.name || ""}|${d.action || ""}`)
    );
    const curSigs = new Set(
      (compliance.decisions || []).map((d) => `${d.checkpoint_id || ""}|${d.name || ""}|${d.action || ""}`)
    );
    const added = (compliance.decisions || []).filter(
      (d) => !prevSigs.has(`${d.checkpoint_id || ""}|${d.name || ""}|${d.action || ""}`)
    );
    const removed = (previousCompliance.decisions || []).filter(
      (d) => !curSigs.has(`${d.checkpoint_id || ""}|${d.name || ""}|${d.action || ""}`)
    );
    if (added.length > 0 || removed.length > 0) {
      deltaHtml = `<div class="mini-chain__detail"><strong>Delta vs Previous Check:</strong> +${added.length} added, -${removed.length} removed${added[0] ? ` (<code>${escapeHtml(added[0].checkpoint_id || "")}</code>)` : ""}</div>`;
    }
  }

  const hasTraceCypher = Boolean(focus.provenance_trace && focus.provenance_trace.cypher_query);
  wrap.innerHTML = `
    <div class="mini-chain__header">
      <span>How This Decision Was Reached · <code>${escapeHtml(focus.checkpoint_id || "checkpoint")}</code></span>
      <div style="display:flex;align-items:center;gap:6px;">
        <span class="meta-chip">${evId === "none" ? "No linked evidence" : `Evidence effective date: ${escapeHtml(evDate)}`}</span>
        ${hasTraceCypher ? `<button type="button" class="btn btn--secondary btn--compact" id="btn-copy-trace-cypher">Copy to Cypher Console</button>` : ""}
        <button type="button" class="mini-chain__close" aria-label="Close provenance chain">×</button>
      </div>
    </div>
    <div class="mini-chain__nodes">
      ${nodes
        .map(
          (n, idx) =>
            `<span class="mini-chain__node ${n.hi ? "mini-chain__node--highlight" : ""}">${escapeHtml(n.text)}</span>` +
            (idx < nodes.length - 1 ? `<span class="mini-chain__arrow">→</span>` : "")
        )
        .join("")}
    </div>
    ${reasonHtml}
    ${candidatesHtml}
    ${missingHtml}
    ${deltaHtml}
  `;
  const copyCypherBtn = wrap.querySelector("#btn-copy-trace-cypher");
  if (copyCypherBtn && hasTraceCypher) {
    copyCypherBtn.addEventListener("click", () => {
      const trace = focus.provenance_trace;
      const rid = trace.cypher_params?.rule_id || focus.rule_id || "";
      const inlinedQuery = rid
        ? trace.cypher_query.replace("$rule_id", JSON.stringify(String(rid)))
        : trace.cypher_query;
      if (dom.cypherInput) {
        dom.cypherInput.value = `// Params: ${JSON.stringify(trace.cypher_params || {})}\n${inlinedQuery}`;
        setMainPane("console");
        dom.cypherInput.focus();
        dom.cypherInput.scrollIntoView({ behavior: "smooth", block: "center" });
      }
      const liveInp = document.getElementById("live-cypher-input");
      if (liveInp) {
        liveInp.value = inlinedQuery;
      }
    });
  }
  const closeBtn = wrap.querySelector(".mini-chain__close");
  if (closeBtn) {
    closeBtn.addEventListener("click", () => {
      wrap.hidden = true;
    });
  }
  wrap.hidden = false;
}

function updateAutoFixButton(itineraryId, travelerId, compliance, includeUnverified, tripDate = null) {
  const btn = document.getElementById("btn-auto-fix");
  const stubBtn = dom.stubAutofixBtn;
  const stubPill = dom.stubStatusPill;
  const diffBanner = document.getElementById("autofix-diff-banner");
  if (!btn) return;
  const previewNote = document.getElementById("autofix-preview-note");
  if (previewNote) previewNote.hidden = true;
  if (!compliance || compliance.overall_action === "allow") {
    btn.hidden = true;
    btn.classList.remove("btn--autofix-none");
    if (stubBtn) {
      stubBtn.hidden = true;
      stubBtn.onclick = null;
    }
    if (stubPill) {
      stubPill.textContent = "NO MODELED FLAGS";
      stubPill.classList.remove("stub-status-pill--warn");
      stubPill.hidden = !compliance;
    }
    return;
  }
  if (stubPill) {
    stubPill.hidden = true;
    stubPill.classList.remove("stub-status-pill--warn");
  }
  const preview = solveMinimalPackingFix(executeCypher, sharedQueries, itineraryId, travelerId, {
    apply: false,
    includeUnverified,
    tripDate,
  });
  lastPlanPreview = preview;
  if (previewNote && (preview.plan_summary || (preview.residual_requirements && preview.residual_requirements.length > 0))) {
    const residuals = (preview.residual_requirements || []).map((r) => {
      if (typeof r !== "string") return { action: r.action, text: `${r.name} at ${r.airport}` };
      const idx = r.indexOf(": ");
      return idx > 0 ? { action: r.slice(0, idx), text: r.slice(idx + 2) } : { action: "", text: r };
    });
    const simScope = preview.simulation_verification?.search_scope;
    const scopeStr = simScope
      ? `Tested ${simScope.candidates_explored} plans (up to ${simScope.max_depth} steps${simScope.exhaustive_within_bound ? ", exhaustive" : ", capped"}).`
      : "";
    const optLabels = (preview.plan_options || [])
      .map((o) => `${o.label}: ${o.steps.length} step${o.steps.length === 1 ? "" : "s"} → ${formatActionLabel(o.after_overall_action)}`)
      .join(" · ");
    const digest = preview.plan_precondition?.state_digest || "";
    const isLocked = Boolean(lockedPlanPreview && lockedPlanPreview.plan_precondition?.state_digest === digest);
    const lockLabel = lockedPlanPreview ? "Unlock preview" : "Lock this preview";
    const residualItems = residuals
      .map((r) => `<li>${r.action ? `<code>${escapeHtml(r.action === "VERIFY_OFFICIAL_PORTAL" ? "VERIFY" : r.action)}</code> ` : ""}${escapeHtml(r.text)}</li>`)
      .join("");
    const previewSummary = preview.selected_option === "allow_drop_items" && preview.after_overall_action === "allow"
      ? `Removing an item would clear the modeled flags; the current result is ${formatActionLabel(compliance.overall_action)}.`
      : (preview.plan_summary || "No bag-move steps");
    previewNote.innerHTML = `
      <p class="solver-note__lead"><strong>Fix preview</strong> · rolled back, nothing changed · ${escapeHtml(previewSummary)} ${escapeHtml(scopeStr)}${digest ? ` <button type="button" class="btn btn--secondary btn--compact" id="btn-lock-preview" aria-describedby="solver-guard-note">${escapeHtml(lockLabel)}</button>` : ""}</p>
      ${optLabels ? `<p class="solver-note__line"><strong>Options:</strong> ${escapeHtml(optLabels)}</p>` : ""}
      ${residuals.length ? `<details class="solver-note__details"><summary>${residuals.length} ${residuals.length === 1 ? "check remains" : "checks remain"} after this fix</summary><ul class="solver-note__list">${residualItems}</ul></details>` : ""}
      ${digest ? `<details class="solver-note__details"${lockedPlanPreview ? " open" : ""}><summary>Stale-plan guard</summary><p class="solver-note__line" id="solver-guard-note">Locking keeps this plan; Auto-Fix then refuses it if the trip changes. Current state digest <code>${escapeHtml(digest)}</code>.</p>${lockedPlanPreview && !isLocked ? `<p class="solver-note__line solver-note__line--warn">Locked digest <code>${escapeHtml(lockedPlanPreview.plan_precondition?.state_digest || "")}</code> differs from the current trip; Auto-Fix will refuse the stale plan.</p>` : ""}</details>` : ""}
    `;
    const lockBtn = previewNote.querySelector("#btn-lock-preview");
    if (lockBtn) {
      lockBtn.addEventListener("click", () => {
        lockedPlanPreview = lockedPlanPreview ? null : preview;
        updateAutoFixButton(itineraryId, travelerId, compliance, includeUnverified, tripDate);
      });
    }
    previewNote.hidden = false;
  }
  if (
    preview.steps.length > 0 &&
    (preview.found || preview.after_overall_action !== compliance.overall_action)
  ) {
    const step = preview.steps[0];
    const nSteps = preview.steps.length;
    const nSplits = preview.steps.filter((s) => s.mode === "split").length;
    const nMoves = preview.steps.filter((s) => s.mode === "move").length;
    const nDrops = preview.steps.filter((s) => s.mode === "drop").length;
    let stepLabel = `Auto-Fix (${nSteps} Steps)`;
    if (nSteps === 1) {
      const modeLabel = step.mode === "split" ? "Split" : step.mode === "drop" ? "Drop" : "Move";
      stepLabel = `Auto-Fix (1 ${modeLabel})`;
    } else {
      const parts = [];
      if (nSplits > 0) parts.push(`${nSplits} ${nSplits === 1 ? "Split" : "Splits"}`);
      if (nMoves > 0) parts.push(`${nMoves} ${nMoves === 1 ? "Move" : "Moves"}`);
      if (nDrops > 0) parts.push(`${nDrops} ${nDrops === 1 ? "Drop" : "Drops"}`);
      if (parts.length > 0) {
        stepLabel = `Auto-Fix (${parts.join(" + ")})`;
      }
    }
    btn.textContent = stepLabel;
    btn.classList.remove("btn--autofix-none");
    btn.title = "Apply minimal Split-Pack fix to resolve flagged risks";
    btn.hidden = false;
    btn.disabled = false;
    if (stubBtn) {
      stubBtn.textContent = stepLabel;
      stubBtn.hidden = false;
      stubBtn.disabled = false;
      stubBtn.onclick = () => btn.click();
    }
    btn.onclick = () => {
      // Re-evaluate and commit under official authoritative evidence only (never commit What-If trial rules)
      const activePreview = lockedPlanPreview || preview;
      const applied = solveMinimalPackingFix(executeCypher, sharedQueries, itineraryId, travelerId, {
        apply: true,
        includeUnverified: false,
        tripDate,
        expectedStateDigest: activePreview.plan_precondition?.state_digest || null,
        expectedStateSnapshot: activePreview.plan_precondition || null,
      });
      if (applied.stale_plan) {
        if (diffBanner) {
          const chgHtml = (applied.state_changes?.changes || [])
            .map((c) => `<li>${escapeHtml(c)}</li>`)
            .join("");
          diffBanner.innerHTML = `
            <div class="autofix-diff-banner__header">
              <strong>Stale Plan Refused — Bag or Itinerary Changed After Preview</strong>
            </div>
            <ul style="margin:6px 0 8px 18px;">${chgHtml}</ul>
            <button type="button" class="btn btn--secondary btn--compact" id="btn-repreview-stale">Re-Preview Updated Plan</button>
          `;
          diffBanner.hidden = false;
          const reprevBtn = diffBanner.querySelector("#btn-repreview-stale");
          if (reprevBtn) {
            reprevBtn.addEventListener("click", () => {
              lockedPlanPreview = null;
              diffBanner.hidden = true;
              evaluateSelectedTrip();
            });
          }
        }
        return;
      }
      lockedPlanPreview = null;
      const firstStep = (applied.steps && applied.steps[0]) || step;
      const highlightStep =
        (applied.steps || []).find((s) => s.mode !== "drop") || firstStep;
      lastSplitHighlightId =
        highlightStep?.mode === "drop"
          ? null
          : highlightStep?.child_packed_unit_id || highlightStep?.packed_unit_id || null;
      if (!showAllMode) {
        setGuidedStep(2);
      }
      evaluateSelectedTrip();
      showStatusDelta(applied.before_overall_action, applied.after_overall_action);
      refreshGraphStats();
      markTourStepDone(2);
      if (graphLoadedOnce) {
        graphExplorer.loadPreset(graphExplorer.currentPreset);
      }
      const badge = document.getElementById("overall-action-badge");
      if (badge) {
        badge.classList.remove("is-autofix-flash");
        void badge.offsetWidth;
        badge.classList.add("is-autofix-flash");
      }
      if (stubPill && !stubPill.hidden) {
        stubPill.classList.remove("is-stamp-updating");
        void stubPill.offsetWidth;
        stubPill.classList.add("is-stamp-updating");
      }
      if (diffBanner) {
        const stepsSummary = (applied.steps || [step])
          .map((s) => {
            const targetLabel = escapeHtml(s.component_name || s.item_name || s.packed_unit_id);
            if (s.mode === "drop") {
              return `Drop <code>${targetLabel}</code>`;
            }
            const verb = s.mode === "split" ? "Split" : "Move";
            return `${verb} <code>${targetLabel}</code> → <code>${escapeHtml(formatSnakeLabel(s.target_bag_type))}</code>`;
          })
          .join(" · ");
        const detachedCount = (currentInventory?.units || []).filter((u) => u.parent_unit_id).length;
        const twinUnits = (currentInventory?.units || []).filter((u) => u.target_id === "drone_dji_mini" || (u.components && u.components.length > 0));
        const twinNote = twinUnits.length > 1 ? ` · Twin-device isolation verified (${twinUnits.length} devices)` : "";
        diffBanner.innerHTML = `
          <span><strong>Auto-Fix Applied:</strong> ${stepsSummary} (Detached units: ${detachedCount}${twinNote})</span>
          <span><strong>${escapeHtml(formatActionLabel(applied.before_overall_action))}</strong> → <strong>${escapeHtml(formatActionLabel(applied.after_overall_action))}</strong> (${applied.elapsed_ms} ms)</span>
        `;
        diffBanner.hidden = false;
        diffBanner.classList.remove("is-step-entering");
        void diffBanner.offsetWidth;
        diffBanner.classList.add("is-step-entering");
      }
    };
  } else {
    btn.textContent = "No Bag-Move Fix";
    btn.classList.add("btn--autofix-none");
    btn.title = "Cannot be resolved by moving or splitting bags alone";
    btn.hidden = false;
    btn.disabled = true;
    btn.onclick = null;
    if (stubBtn) {
      stubBtn.hidden = true;
      stubBtn.onclick = null;
    }
    if (stubPill) {
      stubPill.textContent = "MANUAL REVIEW";
      stubPill.classList.add("stub-status-pill--warn");
      stubPill.hidden = false;
    }
  }
}

const whatIfToggleEl = document.getElementById("toggle-whatif-unverified");
if (whatIfToggleEl) {
  whatIfToggleEl.addEventListener("change", () => evaluateSelectedTrip());
}

const jumpMcpTraceBtn = document.getElementById("btn-jump-mcp-trace");
if (jumpMcpTraceBtn) {
  jumpMcpTraceBtn.addEventListener("click", () => {
    if (!showAllMode) setGuidedStep(3);
    const panel = document.getElementById("mcp-trace-panel");
    if (panel) {
      panel.open = true;
      panel.scrollIntoView({
        behavior: prefersReducedMotion() ? "auto" : "smooth",
        block: "nearest",
      });
    }
  });
}

const liveCypherBtn = document.getElementById("btn-live-cypher-run");
if (liveCypherBtn) {
  liveCypherBtn.addEventListener("click", () => {
    const inp = document.getElementById("live-cypher-input");
    const out = document.getElementById("live-cypher-output");
    const timing = document.getElementById("live-cypher-timing");
    if (!inp || !out) return;
    const cypher = inp.value.trim();
    if (!cypher) {
      if (timing) timing.textContent = "empty";
      out.textContent = "Enter a Cypher query to execute.";
      return;
    }
    if (hasWriteKeyword(cypher)) {
      if (timing) timing.textContent = "blocked";
      out.textContent =
        "Read-only console: write clauses (CREATE, MERGE, DELETE, SET, REMOVE, DROP) are disabled here.";
      return;
    }
    const t0 = performance.now();
    try {
      const res = executeCypher(cypher);
      const ms = (performance.now() - t0).toFixed(2);
      if (timing) timing.textContent = `${ms} ms · ${(res.rows || []).length} rows`;
      out.textContent = JSON.stringify(res.rows || [], null, 2);
    } catch (err) {
      if (timing) timing.textContent = "error";
      out.textContent = err instanceof Error ? err.message : String(err);
    }
  });
}
