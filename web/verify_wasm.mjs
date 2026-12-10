/**
 * T0.1 Relate WASM (@relate/relate-wasm@1.6.0) smoke test + seed parity check.
 * Verifies Cypher capabilities in WASM match Python relate-db@1.6.0.
 */
import fs from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";
import init, { RelateDb } from "./vendor/relate-wasm/relate.js";
import {
  addItemToTravelerBag,
  applySplitPack,
  checkItineraryCompliance,
  computeStateSnapshot,
  createCustomTrip,
  dropPackedUnit,
  getCatalogAndTopologyOptions,
  getTravelerInventory,
  hydrateDemoTrip,
  inspectSessionState,
  registerRuleWithEvidence,
  resolveItems,
  solveMinimalPackingFix,
  verifyAgentClaims,
} from "./engine.js";
import { compareRoutes } from "./route_diff.js";
import { discoverRoutes } from "./route_discovery.js";
import { ruleDateImpact } from "./rule_impact.js";

const __dirname = path.dirname(fileURLToPath(import.meta.url));
const wasmBytes = fs.readFileSync(path.join(__dirname, "vendor/relate-wasm/relate_bg.wasm"));

await init({ module_or_path: wasmBytes });

// --- Part 1: T0.1 Core Cypher Capabilities ---
const db = new RelateDb();

function runOn(targetDb, query, params = null) {
  const raw = targetDb.execute(query, params ? JSON.stringify(params) : null);
  const res = JSON.parse(raw);
  if (res.error) {
    throw new Error(`Cypher error: ${res.error}\nQuery: ${query}`);
  }
  return res;
}

runOn(
  db,
  `CREATE (a:Airport:Jurisdiction {code: $code, name: $airport_name}),
          (al:Airline:Jurisdiction {code: $airline_code, name: $airline_name})`,
  {
    code: "PEK",
    airport_name: "Beijing Capital",
    airline_code: "SQ",
    airline_name: "Singapore Airlines",
  }
);
const r2 = runOn(db, "MATCH (j:Jurisdiction) RETURN labels(j) AS lbls, j.code AS code ORDER BY code");
if (r2.rows.length !== 2) throw new Error("Expected 2 Jurisdiction nodes");

runOn(
  db,
  `CREATE (u:PackedUnit {id: 'u1', qty: 1}),
          (c:Component {id: 'c1', name: 'Drone Battery', unit_type: 'Wh'}),
          (i:Item {id: 'i1', name: 'DJI Mini Drone', aliases: ['drone', 'uav'], description: 'Compact camera drone'}),
          (u)-[:INSTANCE_OF]->(i),
          (i)-[:CONTAINS_COMPONENT {removable: true, qty: 3, unit_value: 30.0}]->(c),
          (child:PackedUnit {id: 'u1_c1', qty: 1}),
          (child)-[:SUB_UNIT_OF]->(u),
          (child)-[:INSTANCE_OF]->(c)`
);
const r3 = runOn(
  db,
  `MATCH (u:PackedUnit {id: 'u1'})-[:INSTANCE_OF]->(:Item)-[rel:CONTAINS_COMPONENT]->(c:Component)
   OPTIONAL MATCH (u)<-[:SUB_UNIT_OF]-(child:PackedUnit)-[:INSTANCE_OF]->(c)
   WITH rel, c, rel.qty - COALESCE(SUM(child.qty), 0) AS remaining_qty
   WHERE remaining_qty > 0
   RETURN c.id AS comp_id, remaining_qty AS remaining_qty`
);
if (r3.rows.length !== 1 || r3.rows[0].remaining_qty !== 2) {
  throw new Error(`Unexpected remaining_qty: ${JSON.stringify(r3.rows)}`);
}

runOn(
  db,
  `CREATE (r1:RuleTier {id: 'r_liq', min_val: 0.0, max_val: 100.0, is_catch_all: false, action: 'allow'}),
          (r2:RuleTier {id: 'r_med', min_val: null, max_val: null, is_catch_all: true, action: 'pre_approval_required'}),
          (p_med:PackedUnit {id: 'p_med', qty: 2, unit_value: null}),
          (p_liq:PackedUnit {id: 'p_liq', qty: 2, unit_value: 80.0})`
);
const r4a = runOn(
  db,
  `MATCH (r:RuleTier)
   WITH r, $val AS val
   WHERE (r.is_catch_all = true OR ((r.min_val IS NULL OR val > r.min_val) AND (r.max_val IS NULL OR val <= r.max_val)))
   RETURN r.id AS id, r.action AS action
   ORDER BY id`,
  { val: 100.0 }
);
const r4b = runOn(
  db,
  `MATCH (p:PackedUnit)
   WHERE p.id IN ['p_med', 'p_liq']
   RETURN p.id AS id, SUM(p.qty * p.unit_value) AS total_val, SUM(p.qty) AS total_qty
   ORDER BY id`
);

runOn(db, "CREATE FULLTEXT INDEX item_ft FOR (n:Item) ON EACH [n.name, n.description, n.aliases]");
const r5 = runOn(db, "CALL db.index.fulltext.queryNodes('item_ft', 'drone') YIELD node, score RETURN node.id AS id, score");
if (r5.rows.length !== 1 || r5.rows[0].id !== "i1") {
  throw new Error(`Fulltext failed: ${JSON.stringify(r5.rows)}`);
}

runOn(db, "MATCH (p:PackedUnit {id: $id}) SET p.qty = $qty", { id: "p_liq", qty: 3 });
runOn(db, "MATCH (p:PackedUnit {id: $id}) DETACH DELETE p", { id: "p_med" });
const r6 = runOn(db, "MATCH (p:PackedUnit) WHERE p.id IN ['p_med', 'p_liq'] RETURN p.id AS id, p.qty AS qty");
if (r6.rows.length !== 1 || r6.rows[0].qty !== 3) {
  throw new Error(`Write/delete failed: ${JSON.stringify(r6.rows)}`);
}
db.free();

// --- Part 2: Seed Hydration, Preset Queries & Shared queries.json Parity ---
const seedPath = path.join(__dirname, "seed/packsafe.seed.cypher");
if (!fs.existsSync(seedPath)) {
  throw new Error(`Missing WASM Cypher seed at ${seedPath}. Run 'make wasm-seed' first.`);
}
const queriesPath = path.join(__dirname, "../src/engine/queries.json");
const sharedQueries = fs.existsSync(queriesPath)
  ? JSON.parse(fs.readFileSync(queriesPath, "utf8"))
  : null;

const seedDb = new RelateDb();
const script = fs.readFileSync(seedPath, "utf8");
for (const raw of seedDb.executeScript(script, null)) {
  const e = JSON.parse(raw);
  if (e.error) throw new Error(`Seed error: ${e.error}`);
}
const nodes = runOn(seedDb, "MATCH (n) RETURN count(n) AS cnt").rows[0].cnt;
const rels = runOn(seedDb, "MATCH ()-[r]->() RETURN count(r) AS cnt").rows[0].cnt;
if (nodes < 338 || rels < 427) {
  throw new Error(`Unexpected seed graph counts: nodes=${nodes}, rels=${rels} (expected >= 338 nodes, >= 427 rels)`);
}

const preset1 = runOn(
  seedDb,
  `MATCH (it:Itinerary)-[:HAS_LEG]->(leg:FlightLeg)
   MATCH (leg)-[:DEPARTS]->(orig:Airport), (leg)-[:ARRIVES]->(dest:Airport), (leg)-[:OPERATED_BY]->(al:Airline)
   OPTIONAL MATCH (leg)-[:CONNECTS_VIA]->(tr:Transit)-[:NEXT_LEG]->(next_leg:FlightLeg)
   RETURN it.id AS itinerary_id, leg.leg_order AS leg_order, leg.flight_no AS flight_no,
          orig.code AS origin, dest.code AS destination, al.code AS airline,
          tr.mode AS transit_mode, tr.recheck_baggage AS recheck_baggage
   ORDER BY leg.leg_order ASC`
);
const preset2 = runOn(
  seedDb,
  `MATCH (j:Jurisdiction)-[e:ENFORCES]->(r:RuleTier)-[:APPLIES_TO]->(rc:RegCategory)
   RETURN j.code AS jurisdiction, e.scope AS enforces_scope, rc.code AS category,
          r.placement AS placement, r.action AS action
   ORDER BY jurisdiction, category, placement`
);
const preset3 = runOn(
  seedDb,
  `MATCH (i:Item)
   OPTIONAL MATCH (i)-[rel:CONTAINS_COMPONENT]->(c:Component)-[:TRIGGERS_CATEGORY]->(crc:RegCategory)
   OPTIONAL MATCH (i)-[:TRIGGERS_CATEGORY]->(irc:RegCategory)
   RETURN i.id AS item_id, i.name AS item_name, COALESCE(crc.code, irc.code) AS reg_category
   ORDER BY i.id, c.id`
);
const preset4 = runOn(
  seedDb,
  `CALL db.index.fulltext.queryNodes('item_ft', $query) YIELD node, score
   RETURN node.id AS item_id, node.name AS name, score AS score
   ORDER BY score DESC LIMIT 5`,
  { query: "drone" }
);
if (
  preset1.rows.length === 0 ||
  preset2.rows.length === 0 ||
  preset3.rows.length === 0 ||
  preset4.rows.length === 0
) {
  throw new Error("One or more preset queries returned 0 rows on seed graph.");
}

let sharedQueryChecks = null;
if (sharedQueries) {
  if (runOn(seedDb, "MATCH (a:Airline) WHERE a.code IN ['0B','1B','1T'] RETURN count(a) AS n").rows[0].n !== 0) {
    throw new Error("Quarantined listings must not be available as airlines.");
  }
  const qExact = runOn(seedDb, sharedQueries.resolve_item_exact, { query: "drone" });
  const qFt = runOn(seedDb, sharedQueries.resolve_item_fulltext, { query: "power bank", limit: 3 });
  const qComps = runOn(seedDb, sharedQueries.get_item_components, { item_id: qExact.rows[0]?.item_id ?? "item_drone" });
  const qLegs = runOn(seedDb, sharedQueries.get_itinerary_legs, { itinerary_id: preset1.rows[0].itinerary_id });
  const qBagTypes = runOn(seedDb, sharedQueries.get_traveler_bag_types, { traveler_id: "traveler_demo" });
  const qAvRules = runOn(seedDb, sharedQueries.match_aviation_rules, {
    airline_code: "SQ",
    reg_category: "lithium_battery",
    enforces_scopes: ["security_airside", "all"],
    placement: "carry_on",
    val: 80.0,
    trip_date: null,
  });
  const qGeoRules = runOn(seedDb, sharedQueries.match_geography_rules, {
    airport_code: "LHR",
    reg_category: "controlled_medication",
    enforces_scopes: ["customs_landside", "all"],
    placement: "carry_on",
    val: null,
    trip_date: null,
  });
  const qAtomicExp = runOn(seedDb, sharedQueries.get_atomic_and_detached_exposures, { traveler_id: "traveler_demo" });
  const qAttachedExp = runOn(seedDb, sharedQueries.get_attached_component_exposures, { traveler_id: "traveler_demo" });
  const qUnresolved = runOn(seedDb, sharedQueries.get_unresolved_units, { traveler_id: "traveler_demo" });
  const qSplitCtx = runOn(seedDb, sharedQueries.check_split_pack_context, {
    packed_unit_id: "pu_demo",
    target_bag_id: "bag_demo",
  });
  const qCompSplit = runOn(seedDb, sharedQueries.get_component_for_split, {
    packed_unit_id: "pu_demo",
    component_id: "comp_demo",
  });
  sharedQueryChecks = {
    resolve_item_exact: qExact.rows.length,
    resolve_item_fulltext: qFt.rows.length,
    get_item_components: qComps.rows.length,
    get_itinerary_legs: qLegs.rows.length,
    get_traveler_bag_types: qBagTypes.rows.length,
    match_aviation_rules: qAvRules.rows.length,
    match_geography_rules: qGeoRules.rows.length,
    get_atomic_and_detached_exposures: qAtomicExp.rows.length,
    get_attached_component_exposures: qAttachedExp.rows.length,
    get_unresolved_units: qUnresolved.rows.length,
    check_split_pack_context: qSplitCtx.rows.length,
    get_component_for_split: qCompSplit.rows.length,
  };
}

// --- Part 3: Live WASM Engine Parity (Compliance, Split-Pack, Evidence) ---
let engineParityChecks = null;
if (sharedQueries) {
  const execSeed = (q, p = null) => runOn(seedDb, q, p);
  execSeed.db = seedDb;
  const liquidCandidates = execSeed("MATCH (r:RuleTier)-[:APPLIES_TO]->(:RegCategory {code:'liquid_aerosol_gel'}), (r)-[:BACKED_BY]->(e:Evidence) WHERE r.id <> 'lhr_t235_shampoo_carry_2l' AND r.id <> 'us_tsa_shampoo_carry_gt100' AND r.id <> 'ca_catsa_shampoo_carry_gt100' RETURN r.verified AS verified, e.provenance_tier AS tier, e.effective_date AS effective_date, e.exact_quote AS exact_quote").rows;
  if (liquidCandidates.length !== 61 || liquidCandidates.some((r) => r.verified !== false || r.tier !== "candidate_submission" || r.effective_date !== "Unknown" || r.exact_quote != null)) {
    throw new Error("The browser seed exposes liquid rules as verified evidence.");
  }
  const { itineraryId, travelerId } = hydrateDemoTrip(execSeed, sharedQueries);
  const routePayload = JSON.parse(fs.readFileSync(path.join(__dirname, "../data/demo_route_diff.json"), "utf8"));
  const beforeRoutes = computeStateSnapshot(execSeed, itineraryId, travelerId);
  const beforeRouteCounts = {
    nodes: execSeed("MATCH (n) RETURN count(n) AS n").rows[0].n,
    edges: execSeed("MATCH ()-[r]->() RETURN count(r) AS n").rows[0].n,
  };
  const routeReport = compareRoutes(execSeed, sharedQueries, routePayload);
  const routeActions = routeReport.routes.map((route) => route.report.overall_action);
  if (JSON.stringify(routeActions) !== JSON.stringify(["ban", "VERIFY_OFFICIAL_PORTAL"]) ||
      !routeReport.overall_actions_differ) {
    throw new Error(`Route comparison parity failed: ${JSON.stringify(routeActions)}`);
  }
  const aggregate = routeReport.checkpoint_differences.find((difference) => difference.kind === "aggregate");
  const aggregatePath = aggregate?.routes[0]?.observations[0]?.graph_path;
  if (!aggregatePath || aggregatePath.relationships.length < 2 ||
      !aggregatePath.nodes.at(-1).labels.includes("Evidence") ||
      !aggregatePath.nodes.at(-1).properties.exact_quote.includes("Maximum of 2 power banks per passenger") ||
      aggregate.routes[1].observations.length) {
    throw new Error("Route comparison is missing the source-backed aggregation path.");
  }
  const futurePayload = JSON.parse(fs.readFileSync(path.join(__dirname, "../data/demo_power_bank_2027.json"), "utf8"));
  const futureRoutes = compareRoutes(execSeed, sharedQueries, futurePayload);
  const futureActions = futureRoutes.routes.map((route) => route.report.overall_action);
  if (JSON.stringify(futureActions) !== JSON.stringify(["ban", "airline_approval"])) {
    throw new Error(`2027 battery comparison mismatch: ${JSON.stringify(futureActions)}`);
  }
  for (const [index, ruleId] of ["qf_power_bank_carry_gt100_2027", "sq_pb_carry_100_160"].entries()) {
    const decision = futureRoutes.routes[index].report.decisions.find((d) => d.rule_id === ruleId);
    if (!decision?.graph_path || decision.graph_path.relationships.length < 2 ||
        !decision.graph_path.nodes.at(-1).properties.exact_quote) {
      throw new Error(`2027 battery comparison is missing the source path for ${ruleId}`);
    }
  }
  futurePayload.trip_date = "2026-12-31";
  const previousActions = compareRoutes(execSeed, sharedQueries, futurePayload).routes.map((r) => r.report.overall_action);
  if (JSON.stringify(previousActions) !== JSON.stringify(["VERIFY_OFFICIAL_PORTAL", "airline_approval"])) {
    throw new Error(`Pre-2027 battery comparison mismatch: ${JSON.stringify(previousActions)}`);
  }
  futurePayload.trip_date = "2027-01-01";
  if (compareRoutes(execSeed, sharedQueries, futurePayload).routes[0].report.overall_action !== "ban") {
    throw new Error("The Qantas power-bank restriction must apply from 2027-01-01.");
  }
  futurePayload.items[0].unit_value = 100;
  if (compareRoutes(execSeed, sharedQueries, futurePayload).routes[0].report.overall_action !== "VERIFY_OFFICIAL_PORTAL") {
    throw new Error("The Qantas over-100-Wh restriction must not prohibit 100 Wh.");
  }
  const afterRouteCounts = {
    nodes: execSeed("MATCH (n) RETURN count(n) AS n").rows[0].n,
    edges: execSeed("MATCH ()-[r]->() RETURN count(r) AS n").rows[0].n,
  };
  if (JSON.stringify(beforeRouteCounts) !== JSON.stringify(afterRouteCounts) ||
      beforeRoutes.state_digest !== computeStateSnapshot(execSeed, itineraryId, travelerId).state_digest) {
    throw new Error("Route comparison changed the active graph after rollback.");
  }
  seedDb.begin();
  try {
    const impactTrip = createCustomTrip(execSeed, sharedQueries, {
      legs: [{ origin: "SYD", destination: "SIN", airline: "QF" }],
      items: [{ item_id: "power_bank_120wh", bag_type: "carry_on", qty: 1, unit_value: 120 }],
    });
    createCustomTrip(execSeed, sharedQueries, {
      legs: [{ origin: "SYD", destination: "SIN", airline: "QF" }],
      items: [{ item_id: "power_bank_120wh", bag_type: "carry_on", qty: 1, unit_value: 74 }],
    });
    createCustomTrip(execSeed, sharedQueries, {
      legs: [{ origin: "SYD", destination: "SIN", airline: "SQ" }],
      items: [{ item_id: "power_bank_120wh", bag_type: "carry_on", qty: 1, unit_value: 120 }],
    });
    const impactArgs = {
      rule_id: "qf_power_bank_carry_gt100_2027", before_date: "2026-12-31", after_date: "2027-01-01",
    };
    const beforeImpact = computeStateSnapshot(execSeed, impactTrip.itineraryId, impactTrip.travelerId);
    const impact = ruleDateImpact(execSeed, sharedQueries, impactArgs);
    if (impact.evaluated_candidates !== 2 || impact.truncated || impact.impacts.length !== 1 ||
        impact.impacts[0].itinerary_id !== impactTrip.itineraryId ||
        impact.impacts[0].before_overall !== "VERIFY_OFFICIAL_PORTAL" ||
        impact.impacts[0].after_overall !== "ban" ||
        impact.impacts[0].rule_observations[0].before_action !== "VERIFY_OFFICIAL_PORTAL" ||
        impact.impacts[0].candidate_paths[0].graph_path.relationships.length !== 5) {
      throw new Error(`Saved-trip rule impact mismatch: ${JSON.stringify(impact)}`);
    }
    if (beforeImpact.state_digest !== computeStateSnapshot(execSeed, impactTrip.itineraryId, impactTrip.travelerId).state_digest ||
        !ruleDateImpact(execSeed, sharedQueries, { ...impactArgs, max_candidates: 1 }).truncated) {
      throw new Error("Rule impact changed the saved trip or failed to disclose a truncated scan.");
    }
    for (const invalid of [
      { ...impactArgs, before_date: "2027-01-01" },
      { ...impactArgs, before_date: "2026-02-30" },
      { ...impactArgs, before_date: "0000-12-31" },
      { ...impactArgs, rule_id: "aa_power_bank_carry_gt100" },
      { ...impactArgs, rule_id: "us_faa_spare_lithium_checked" },
      { ...impactArgs, max_candidates: 0 },
    ]) {
      let rejected = false;
      try { ruleDateImpact(execSeed, sharedQueries, invalid); } catch { rejected = true; }
      if (!rejected) throw new Error(`Rule impact must reject invalid input: ${JSON.stringify(invalid)}`);
    }
  } finally {
    seedDb.rollback();
  }
  const routeNetwork = JSON.parse(fs.readFileSync(path.join(__dirname, "../data/illustrative_routes.json"), "utf8"));
  const discovery = discoverRoutes(execSeed, sharedQueries, routeNetwork, {
    origin: "SIN", destination: "SYD", traveler: { name: "Route discovery" },
    bags: [{ id: "carry", bag_type: "carry_on" }],
    items: [{ bag_id: "carry", item_id: "power_bank_20000", qty: 3, unit_value: 74 }],
    trip_date: "2026-12-10", max_legs: 1,
  });
  if (discovery.candidates.length || discovery.excluded.length !== 1 ||
      discovery.excluded[0].route.name !== "SIN -> SYD" ||
      !discovery.excluded[0].report.aggregation_violations.some((v) => v.rule_id === "sq_pb_carry_0_100") ||
      !discovery.note.includes("not flight schedules")) {
    throw new Error(`Illustrative route discovery mismatch: ${JSON.stringify(discovery)}`);
  }
  if (execSeed("MATCH ()-[r:ILLUSTRATIVE_ROUTE]->() RETURN count(r) AS n").rows[0].n ||
      execSeed("MATCH (n) RETURN count(n) AS n").rows[0].n !== beforeRouteCounts.nodes ||
      beforeRoutes.state_digest !== computeStateSnapshot(execSeed, itineraryId, travelerId).state_digest) {
    throw new Error("Route discovery must roll back network and trip data.");
  }
  const earlierDiscovery = discoverRoutes(execSeed, sharedQueries, routeNetwork, {
    origin: "SIN", destination: "SYD", traveler: { name: "Route discovery" },
    bags: [{ id: "carry", bag_type: "carry_on" }],
    items: [{ bag_id: "carry", item_id: "power_bank_20000", qty: 3, unit_value: 74 }],
    trip_date: "2026-12-09", max_legs: 1,
  });
  if (earlierDiscovery.excluded.length || earlierDiscovery.candidates[0]?.report.overall_action !== "VERIFY_OFFICIAL_PORTAL") {
    throw new Error("Earlier dates must not inherit the current SQ power-bank limit.");
  }
  const existingDiscovery = discoverRoutes(execSeed, sharedQueries, routeNetwork, {
    origin: "PEK", destination: "LHR", traveler: {}, bags: [], items: [],
    existing_traveler_id: travelerId, trip_date: "2026-12-10", max_legs: 2, max_candidates: 2,
  });
  if (!existingDiscovery.truncated || existingDiscovery.candidates.length + existingDiscovery.excluded.length !== 2 ||
      beforeRoutes.state_digest !== computeStateSnapshot(execSeed, itineraryId, travelerId).state_digest ||
      execSeed("MATCH ()-[r:ILLUSTRATIVE_ROUTE]->() RETURN count(r) AS n").rows[0].n) {
    throw new Error("Existing-baggage discovery must be bounded and preserve the current graph.");
  }
  const mixedSpareRoutes = (otherValue) => compareRoutes(execSeed, sharedQueries, {
    traveler: { name: "Mixed spare batteries" },
    bags: [{ id: "carry1", bag_type: "carry_on" }, { id: "carry2", bag_type: "carry_on" }],
    items: [{ bag_id: "carry1", item_id: "pb_30000mah_111wh", qty: 1, unit_value: 111 },
      { bag_id: "carry2", item_id: "spare_drone_bat_77wh", qty: 2, unit_value: otherValue, battery_state: "spare" }],
    routes: [{ name: "SQ", legs: [{ leg_order: 1, origin: "SIN", destination: "SYD", airline: "SQ" }] },
      { name: "BA", legs: [{ leg_order: 1, origin: "SIN", destination: "SYD", airline: "BA" }] }],
    trip_date: "2026-12-10",
  });
  const mixedLarge = mixedSpareRoutes(111).routes[0].report;
  const mixedSmall = mixedSpareRoutes(100).routes[0].report;
  const mixedViolation = mixedLarge.aggregation_violations.find((v) => v.rule_id === "sq_pb_carry_100_160");
  if (!mixedViolation || mixedViolation.total_qty !== 3 || mixedViolation.action !== "ban" ||
      !mixedViolation.graph_path?.nodes.at(-1)?.properties.exact_quote.includes("Maximum of 2 pieces per passenger") ||
      mixedSmall.aggregation_violations.some((v) => v.rule_id === "sq_pb_carry_100_160") ||
      beforeRoutes.state_digest !== computeStateSnapshot(execSeed, itineraryId, travelerId).state_digest) {
    throw new Error(`WASM same-tier spare mismatch: ${JSON.stringify({ mixedViolation, large: mixedLarge.decisions, small: mixedSmall.aggregation_violations })}`);
  }
  const unknownBank = compareRoutes(execSeed, sharedQueries, {
    traveler: { name: "Uncertain power bank" },
    bags: [{ id: "carry", bag_type: "carry_on" }],
    items: [{ bag_id: "carry", item_id: "pb_30000mah_111wh", qty: 1, unit_value: 111, battery_state: "unknown" },
      { bag_id: "carry", item_id: "spare_drone_bat_77wh", qty: 2, unit_value: 111, battery_state: "spare" }],
    routes: [{ name: "SQ", legs: [{ leg_order: 1, origin: "SIN", destination: "SYD", airline: "SQ" }] }],
    trip_date: "2026-12-10", _allow_single: true,
  }).routes[0].report;
  if (unknownBank.overall_action !== "VERIFY_OFFICIAL_PORTAL" ||
      !unknownBank.decisions.some((d) => d.item_id === "pb_30000mah_111wh" && d.missing_facts?.missing_fields.includes("battery_state"))) {
    throw new Error("An unknown power-bank state cannot bypass spare-battery verification.");
  }
  let rejectedUnknownAirport = false;
  try {
    compareRoutes(execSeed, sharedQueries, {
      ...routePayload,
      routes: [routePayload.routes[0], {
        name: "Unknown airport", legs: [{ leg_order: 1, origin: "SIN", destination: "XXX", airline: "SQ" }],
      }],
    });
  } catch (err) {
    rejectedUnknownAirport = err.message.includes("Unknown airport or airline");
  }
  if (!rejectedUnknownAirport ||
      execSeed("MATCH (n) RETURN count(n) AS n").rows[0].n !== beforeRouteCounts.nodes ||
      beforeRoutes.state_digest !== computeStateSnapshot(execSeed, itineraryId, travelerId).state_digest) {
    throw new Error("Invalid route must fail without changing the live graph.");
  }
  let rejectedUnknownItem = false;
  try {
    createCustomTrip(execSeed, sharedQueries, {
      legs: [{ origin: "SIN", destination: "LHR", airline: "SQ" }],
      items: [{ item_id: "missing_catalog_item", bag_type: "carry_on", qty: 1 }],
    });
  } catch (err) {
    rejectedUnknownItem = err.message.includes("Unknown catalog item");
  }
  if (!rejectedUnknownItem || execSeed("MATCH (n) RETURN count(n) AS n").rows[0].n !== beforeRouteCounts.nodes) {
    throw new Error("Unknown catalog items must be rejected before a trip is created.");
  }
  const sameTrip = {
    name: "Existing itinerary",
    legs: [
      { leg_order: 1, flight_no: "CA975", origin: "PEK", destination: "SIN", airline: "CA" },
      { leg_order: 2, flight_no: "SQ322", origin: "SIN", destination: "LHR", airline: "SQ" },
    ],
    transits: [{ from_leg_order: 1, to_leg_order: 2, mode: "airside", recheck_baggage: true }],
  };
  const directReport = checkItineraryCompliance(execSeed, sharedQueries, itineraryId, travelerId, { tripDate: "2026-12-10" });
  const existingRouteReport = compareRoutes(execSeed, sharedQueries, {
    traveler: {}, bags: [], items: [], existing_traveler_id: travelerId,
    routes: [sameTrip, { ...sameTrip, name: "Same itinerary again", legs: [...sameTrip.legs].reverse() }], trip_date: "2026-12-10",
  });
  if (existingRouteReport.routes.some((route) => route.report.overall_action !== directReport.overall_action) ||
      existingRouteReport.checkpoint_differences.length ||
      beforeRoutes.state_digest !== computeStateSnapshot(execSeed, itineraryId, travelerId).state_digest) {
    throw new Error("Existing baggage route comparison must match the live trip and leave it unchanged.");
  }

  const before = checkItineraryCompliance(execSeed, sharedQueries, itineraryId, travelerId);
  const e2eGraphRows = execSeed(sharedQueries.evaluate_itinerary_compliance_graph, {
    itinerary_id: itineraryId,
    traveler_id: travelerId,
    trip_date: null,
  });
  if (e2eGraphRows.rows.length === 0) {
    throw new Error("Expected evaluate_itinerary_compliance_graph to return rows in WASM");
  }
  if (before.overall_action !== "ban") {
    throw new Error(`Expected initial demo trip overall_action='ban', got '${before.overall_action}'`);
  }

  // Guardrail checks: split_qty=0 and split_qty > remaining_qty must be rejected
  const badZero = applySplitPack(execSeed, sharedQueries, {
    mode: "split",
    packedUnitId: "trav_demo_pu_drone",
    targetBagId: "bag_demo_carry",
    componentId: "comp_drone_mini_battery_18wh",
    splitQty: 0,
  });
  if (badZero.status !== "error") {
    throw new Error("Expected splitQty=0 to be rejected.");
  }

  const badOver = applySplitPack(execSeed, sharedQueries, {
    mode: "split",
    packedUnitId: "trav_demo_pu_drone",
    targetBagId: "bag_demo_carry",
    componentId: "comp_drone_mini_battery_18wh",
    splitQty: 2,
  });
  if (badOver.status !== "error") {
    throw new Error("Expected splitQty > remaining_qty to be rejected.");
  }

  // Guardrail check: split on removable=false component must be rejected
  execSeed(sharedQueries.create_packed_unit_item, {
    bag_id: "bag_demo_checked",
    item_id: "laptop_workstation_99wh",
    packed_unit_id: "trav_demo_pu_laptop",
    qty: 1,
    unit_value: null,
    drug_schedule: null,
    prescription_origin: null,
    supply_start_date: null,
    supply_end_date: null,
    substance_class: null,
  });
  const badNonRemovable = applySplitPack(execSeed, sharedQueries, {
    mode: "split",
    packedUnitId: "trav_demo_pu_laptop",
    targetBagId: "bag_demo_carry",
    componentId: "comp_laptop_battery_99wh",
    splitQty: 1,
  });
  if (badNonRemovable.status !== "error" || !badNonRemovable.error.includes("not removable")) {
    throw new Error(`Expected non-removable split rejection, got: ${JSON.stringify(badNonRemovable)}`);
  }

  // Guardrail check: split on PackedUnit with qty != 1 must be rejected
  execSeed(sharedQueries.create_packed_unit_item, {
    bag_id: "bag_demo_checked",
    item_id: "drone_dji_mini",
    packed_unit_id: "trav_demo_pu_drone_qty2",
    qty: 2,
    unit_value: null,
    drug_schedule: null,
    prescription_origin: null,
    supply_start_date: null,
    supply_end_date: null,
    substance_class: null,
  });
  const badUnitQty = applySplitPack(execSeed, sharedQueries, {
    mode: "split",
    packedUnitId: "trav_demo_pu_drone_qty2",
    targetBagId: "bag_demo_carry",
    componentId: "comp_drone_mini_battery_18wh",
    splitQty: 1,
  });
  if (badUnitQty.status !== "error" || !badUnitQty.error.includes("qty = 1")) {
    throw new Error(`Expected unit_qty != 1 split rejection, got: ${JSON.stringify(badUnitQty)}`);
  }
  // Clean up temporary test units before running compliance delta
  execSeed("MATCH (u:PackedUnit) WHERE u.id IN ['trav_demo_pu_laptop', 'trav_demo_pu_drone_qty2'] DETACH DELETE u");

  // Guardrail check: invalid rule action must throw
  let invalidActionThrew = false;
  try {
    registerRuleWithEvidence(execSeed, sharedQueries, {
      verify: false,
      evidence: { source_url: "https://example.com", quote: "test" },
      ruleSpec: {
        jurisdiction_code: "CA",
        reg_category: "lithium_battery",
        placement: "carry_on",
        enforces_scope: "security_airside",
        agg_scope: "per_leg_bag",
        action: "invalid_action",
        is_catch_all: true,
      },
    });
  } catch {
    invalidActionThrew = true;
  }
  if (!invalidActionThrew) {
    throw new Error("Expected invalid rule action to throw.");
  }

  // Valid split: detach drone battery to carry_on
  const splitRes = applySplitPack(execSeed, sharedQueries, {
    mode: "split",
    packedUnitId: "trav_demo_pu_drone",
    targetBagId: "bag_demo_carry",
    componentId: "comp_drone_mini_battery_18wh",
    splitQty: 1,
  });
  if (splitRes.status !== "ok" || splitRes.remaining_qty !== 0 || splitRes.source_bag_id !== "bag_demo_carry") {
    throw new Error(`Expected splitRes ok with remaining_qty=0 and source_bag_id, got ${JSON.stringify(splitRes)}`);
  }
  const splitSnapshot = computeStateSnapshot(execSeed, itineraryId, travelerId);
  const splitDirect = checkItineraryCompliance(execSeed, sharedQueries, itineraryId, travelerId, { tripDate: "2026-12-10" });
  const splitCompared = compareRoutes(execSeed, sharedQueries, {
    traveler: {}, bags: [], items: [], existing_traveler_id: travelerId,
    routes: [sameTrip, { ...sameTrip, name: "Same itinerary again" }], trip_date: "2026-12-10",
  });
  if (splitCompared.routes[0].report.overall_action !== splitDirect.overall_action ||
      splitCompared.routes[0].report.decisions.length !== splitDirect.decisions.length ||
      splitSnapshot.state_digest !== computeStateSnapshot(execSeed, itineraryId, travelerId).state_digest) {
    throw new Error("Route comparison must preserve and evaluate detached components.");
  }

  // Valid move: move spare 77Wh battery from checked to carry_on
  const moveBatRes = applySplitPack(execSeed, sharedQueries, {
    mode: "move",
    packedUnitId: "trav_demo_pu_spare_bat",
    targetBagId: "bag_demo_carry",
  });
  if (moveBatRes.status !== "ok") {
    throw new Error(`Expected moveBatRes ok, got ${JSON.stringify(moveBatRes)}`);
  }

  // Valid move: move 120ml liquid to checked
  const moveRes = applySplitPack(execSeed, sharedQueries, {
    mode: "move",
    packedUnitId: "trav_demo_pu_liquid",
    targetBagId: "bag_demo_checked",
  });
  if (moveRes.status !== "ok") {
    throw new Error(`Expected moveRes ok, got ${JSON.stringify(moveRes)}`);
  }

  // Unverified rule (verify=false) must surface as ADVISORY and NEVER override ban
  const unverifiedRes = registerRuleWithEvidence(execSeed, sharedQueries, {
    verify: false,
    evidence: {
      source_url: "https://forum.example.com/carry-on-liquids-rumor",
      quote: "Traveler reported 120ml bottle passed security.",
    },
    ruleSpec: {
      jurisdiction_code: "CA",
      reg_category: "liquid_aerosol_gel",
      placement: "carry_on",
      enforces_scope: "security_airside",
      agg_scope: "per_leg_bag",
      action: "allow",
      is_catch_all: true,
      notes: "Unverified forum claim",
    },
  });
  if (unverifiedRes.verified !== false || unverifiedRes.override_mode !== null) {
    throw new Error(`Unexpected unverified rule result: ${JSON.stringify(unverifiedRes)}`);
  }
  const undatedEvidence = execSeed("MATCH (e:Evidence {id:$id}) RETURN e.effective_date AS d, e.learned_at AS learned_at", { id: unverifiedRes.evidence_id }).rows[0];
  if (undatedEvidence?.d !== "Unknown" || !undatedEvidence.learned_at) {
    throw new Error("An undated learned policy must not acquire the registration date as its effective date.");
  }

  // Verified exception (verify=true) on SQ carry_on lithium_battery -> airline_approval
  const verifiedRes = registerRuleWithEvidence(execSeed, sharedQueries, {
    verify: true,
    evidence: {
      source_url: "https://www.singaporeair.com/baggage-restrictions",
      quote: "Carrier notice: spare lithium batteries require prior carrier approval.",
      effective_date: "2026-01-01",
    },
    ruleSpec: {
      jurisdiction_code: "SQ",
      reg_category: "lithium_battery",
      placement: "carry_on",
      enforces_scope: "security_airside",
      agg_scope: "per_leg_bag",
      action: "airline_approval",
      min_val: 0,
      max_val: 100,
      is_catch_all: false,
      notes: "Verified SQ exception",
    },
  });
  if (verifiedRes.verified !== true || verifiedRes.override_mode !== "exception") {
    throw new Error(`Unexpected verified rule result: ${JSON.stringify(verifiedRes)}`);
  }

  const after = checkItineraryCompliance(execSeed, sharedQueries, itineraryId, travelerId);
  const invAfter = getTravelerInventory(execSeed, sharedQueries, travelerId);
  const subUnits = invAfter.units.filter((u) => u.parent_unit_id === "trav_demo_pu_drone");
  if (subUnits.length !== 1) {
    throw new Error(`Expected 1 SUB_UNIT_OF child unit, got ${subUnits.length}`);
  }
  const hasSqException = after.decisions.some(
    (d) => d.rule_id === verifiedRes.created_rule_id && d.override_mode === "exception"
  );
  if (!hasSqException) {
    throw new Error("Expected verified exception rule to take precedence in compliance decisions.");
  }
  // Keep the synthetic exception from changing unrelated scenarios in this in-memory test graph.
  execSeed("MATCH (r:RuleTier {id:$id}) SET r.verified = false", { id: verifiedRes.created_rule_id });

  // Custom trip builder + add catalog/unknown item checks
  const opts = getCatalogAndTopologyOptions(execSeed);
  if (opts.airports.length < 22 || opts.airlines.length < 18 || opts.items.length < 100) {
    throw new Error(`Unexpected catalog/topology counts: ${JSON.stringify({ airports: opts.airports.length, airlines: opts.airlines.length, items: opts.items.length })}`);
  }
  const transitLegs = [
    { origin: "PEK", destination: "SIN", airline: "SQ" },
    { origin: "SIN", destination: "LHR", airline: "SQ" },
  ];
  const topLevelTrip = createCustomTrip(execSeed, sharedQueries, {
    legs: transitLegs,
    transits: [{ from_leg_order: 1, to_leg_order: 2, mode: "airside", recheck_baggage: true }],
  });
  const topLevelTransit = execSeed(
    "MATCH (:Itinerary {id:$id})-[:HAS_LEG]->(:FlightLeg)-[:CONNECTS_VIA]->(t:Transit) RETURN t.mode AS mode, t.recheck_baggage AS recheck",
    { id: topLevelTrip.itineraryId }
  ).rows;
  if (topLevelTransit.length !== 1 || topLevelTransit[0].mode !== "airside" || topLevelTransit[0].recheck !== true) {
    throw new Error(`Itinerary-level transit was not preserved: ${JSON.stringify(topLevelTransit)}`);
  }
  let conflictingTransitRejected = false;
  try {
    createCustomTrip(execSeed, sharedQueries, {
      legs: [{ ...transitLegs[0], transit_to_next: { mode: "airside" } }, transitLegs[1]],
      transits: [{ from_leg_order: 1, to_leg_order: 2, mode: "landside" }],
    });
  } catch (error) {
    conflictingTransitRejected = error.message.includes("Conflicting transit facts");
  }
  if (!conflictingTransitRejected) throw new Error("Conflicting transit facts must be rejected.");
  const customTrip = createCustomTrip(execSeed, sharedQueries, {
    itineraryName: "EU Custom Test",
    travelerName: "Custom EU Traveler",
    legs: [
      { origin: "JFK", destination: "FRA", airline: "LH", flight_no: "LH401", transit_mode: "landside", recheck_baggage: true },
      { origin: "FRA", destination: "JFK", airline: "UA", flight_no: "UA961", transit_mode: "airside", recheck_baggage: false },
    ],
    items: [{ item_id: "shampoo_120ml", bag_type: "carry_on", qty: 1, unit_value: 120.0 }],
  });
  addItemToTravelerBag(execSeed, sharedQueries, {
    bagId: customTrip.carryBagId,
    unresolvedQuery: "vintage camping stove",
    qty: 1,
  });
  const customComp = checkItineraryCompliance(execSeed, sharedQueries, customTrip.itineraryId, customTrip.travelerId);
  const liquidChecks = customComp.decisions.filter((d) => d.reg_category === "liquid_aerosol_gel");
  if (!liquidChecks.length || liquidChecks.some((d) => d.action !== "VERIFY_OFFICIAL_PORTAL" || d.rule_id || d.evidence_id || d.decisive_edges.length)) {
    throw new Error(`Liquid rules must abstain without presenting unverified evidence as decisive: ${JSON.stringify(liquidChecks)}`);
  }
  if (customComp.overall_action !== "VERIFY_OFFICIAL_PORTAL") {
    throw new Error(`Expected liquid and unknown-item verification, got ${customComp.overall_action}`);
  }
  addItemToTravelerBag(execSeed, sharedQueries, { bagId: customTrip.checkedBagId, itemId: "spare_drone_bat_77wh", qty: 1, unitValue: 77 });
  const withBattery = checkItineraryCompliance(execSeed, sharedQueries, customTrip.itineraryId, customTrip.travelerId);
  if (withBattery.overall_action !== "ban" || !withBattery.decisions.some((d) => d.reg_category === "liquid_aerosol_gel" && d.action === "VERIFY_OFFICIAL_PORTAL")) {
    throw new Error("An independently evidenced battery ban must coexist with liquid verification.");
  }
  const powerBankTrip = createCustomTrip(execSeed, sharedQueries, {
    itineraryName: "Power bank quantity review", travelerName: "PB review",
    legs: [{ origin: "PEK", destination: "LHR", airline: "CA" }],
    items: [{ item_id: "power_bank_20000", bag_type: "carry_on", qty: 3, unit_value: 74 }],
  });
  const powerBankReport = checkItineraryCompliance(execSeed, sharedQueries, powerBankTrip.itineraryId, powerBankTrip.travelerId, { tripDate: "2026-12-10" });
  if (powerBankReport.overall_action !== "VERIFY_OFFICIAL_PORTAL" || !powerBankReport.decisions.some((d) => d.reg_category === "lithium_battery" && d.action === "VERIFY_OFFICIAL_PORTAL")) {
    throw new Error("Three power banks without a verified carrier-specific cap must require verification.");
  }
  const incidentTrip = createCustomTrip(execSeed, sharedQueries, {
    legs: [{ origin: "HRG", destination: "LTN", airline: "U2", flight_no: "U22618" }],
    items: [{ item_id: "power_bank_unknown_capacity", bag_type: "checked", qty: 1, unit_value: null }],
  });
  const incident = checkItineraryCompliance(execSeed, sharedQueries, incidentTrip.itineraryId, incidentTrip.travelerId, { tripDate: "2026-05-19" });
  if (incident.overall_action !== "ban" || !incident.decisions.some((d) => d.rule_id === "u2_checked_power_bank_snapshot_20260511")) {
    throw new Error("The easyJet snapshot must cover checked power banks with unknown capacity.");
  }
  const incidentBefore = checkItineraryCompliance(execSeed, sharedQueries, incidentTrip.itineraryId, incidentTrip.travelerId, { tripDate: "2026-05-10" });
  if (incidentBefore.overall_action !== "VERIFY_OFFICIAL_PORTAL") {
    throw new Error("The easyJet snapshot must not establish policy before its observation date.");
  }
  const unverifiedSpareTrip = createCustomTrip(execSeed, sharedQueries, {
    legs: [{ origin: "PEK", destination: "LHR", airline: "CA" }],
    items: [{ item_id: "spare_drone_bat_77wh", bag_type: "carry_on", qty: 1, unit_value: 77 }],
  });
  const unverifiedSpare = checkItineraryCompliance(execSeed, sharedQueries, unverifiedSpareTrip.itineraryId, unverifiedSpareTrip.travelerId, { tripDate: "2026-12-10" });
  if (unverifiedSpare.overall_action !== "VERIFY_OFFICIAL_PORTAL" ||
      !unverifiedSpare.decisions.some((d) => d.advisories.some((a) => a.rule_id === "iata_li_carry_0_100"))) {
    throw new Error("A generic baseline does not establish carrier adoption.");
  }
  // Exercise aggregation under a synthetic adoption assumption in this in-memory graph.
  execSeed("MATCH (r:RuleTier) WHERE r.id IN $ids SET r.verified = true",
    { ids: ["iata_li_carry_0_100", "iata_li_carry_100_160"] });
  const verifiedButInherited = checkItineraryCompliance(execSeed, sharedQueries, unverifiedSpareTrip.itineraryId, unverifiedSpareTrip.travelerId, { tripDate: "2026-12-10" });
  if (verifiedButInherited.overall_action !== "VERIFY_OFFICIAL_PORTAL" ||
      !verifiedButInherited.decisions.some((d) => d.advisories.some((a) =>
        a.rule_id === "iata_li_carry_0_100" && a.advisory_kind === "carrier_adoption_unverified"))) {
    throw new Error("Verified source text still does not prove airline adoption.");
  }
  execSeed("MATCH (a:Airline {code:'CA'}), (r:RuleTier) WHERE r.id IN $ids CREATE (a)-[:ENFORCES {scope:'security_airside'}]->(r)",
    { ids: ["iata_li_carry_0_100", "iata_li_carry_100_160"] });
  const spareLimitTrip = createCustomTrip(execSeed, sharedQueries, {
    itineraryName: "IATA spare quantity", travelerName: "Spare quantity",
    legs: [{ origin: "PEK", destination: "LHR", airline: "CA" }],
    items: [
      { item_id: "spare_drone_bat_77wh", bag_type: "carry_on", qty: 19, unit_value: 77 },
      { item_id: "pb_30000mah_111wh", bag_type: "carry_on", qty: 2, unit_value: 111 },
    ],
  });
  const spareLimitReport = checkItineraryCompliance(
    execSeed, sharedQueries, spareLimitTrip.itineraryId, spareLimitTrip.travelerId, { tripDate: "2026-12-10" }
  );
  if (spareLimitReport.overall_action !== "airline_approval" ||
      !spareLimitReport.aggregation_violations.some((v) =>
        v.rule_id === "iata_li_carry_0_100" && v.total_qty === 21 && v.action === "airline_approval")) {
    throw new Error("IATA spare quantity must count both watt-hour tiers and request approval.");
  }
  const spareEvidence = spareLimitReport.decisions.find((d) => d.rule_id === "iata_li_carry_0_100")?.evidence?.[0];
  if (!spareEvidence?.retrieved_at || spareEvidence.snapshot_sha256?.length !== 64 ||
      spareEvidence.date_basis !== "stated_effective") {
    throw new Error("Evidence snapshot metadata must be available to the browser.");
  }
  execSeed("MATCH (r:RuleTier) WHERE r.id IN $ids SET r.verified = false",
    { ids: ["iata_li_carry_0_100", "iata_li_carry_100_160"] });
  execSeed("MATCH (:Airline {code:'CA'})-[e:ENFORCES]->(r:RuleTier) WHERE r.id IN $ids DELETE e",
    { ids: ["iata_li_carry_0_100", "iata_li_carry_100_160"] });
  const qfPolicyTrip = createCustomTrip(execSeed, sharedQueries, {
    legs: [{ origin: "SIN", destination: "SYD", airline: "QF" }],
    items: [{ item_id: "pb_30000mah_111wh", bag_type: "carry_on", qty: 1, unit_value: 111, battery_state: "spare" }],
  });
  for (const [tripDate, expected] of [
    ["2026-12-31", "VERIFY_OFFICIAL_PORTAL"], ["2027-01-01", "ban"],
  ]) {
    const report = checkItineraryCompliance(execSeed, sharedQueries, qfPolicyTrip.itineraryId, qfPolicyTrip.travelerId, { tripDate });
    if (report.overall_action !== expected) throw new Error(`Qantas policy date mismatch: ${tripDate} ${report.overall_action}`);
  }
  // A far-future rule with a quantity limit must not aggregate without a date.
  execSeed(`MATCH (a:Airline {code:'BA'}), (c:RegCategory {code:'lithium_battery'})
    CREATE (r:RuleTier {id:'wasm_future_qty', placement:'carry_on', agg_scope:'per_leg_person',
      is_catch_all:true, action:'allow', max_qty_per_person:1, verified:true, effective_from:'2999-01-01'}),
    (e:Evidence {id:'wasm_future_qty_ev', source_url:'https://example.invalid/future',
      quote:'Synthetic future policy', provenance_tier:'primary_excerpt', effective_date:'2999-01-01'}),
    (a)-[:ENFORCES {scope:'security_airside'}]->(r), (r)-[:APPLIES_TO]->(c), (r)-[:BACKED_BY]->(e)`);
  const futureQtyTrip = createCustomTrip(execSeed, sharedQueries, {
    legs: [{ origin: "PEK", destination: "LHR", airline: "BA" }],
    items: [{ item_id: "spare_drone_bat_77wh", bag_type: "carry_on", qty: 2, unit_value: 77, battery_state: "spare" }],
  });
  const futureQtyReport = checkItineraryCompliance(execSeed, sharedQueries, futureQtyTrip.itineraryId, futureQtyTrip.travelerId);
  if (futureQtyReport.overall_action !== "VERIFY_OFFICIAL_PORTAL" || futureQtyReport.aggregation_violations.length ||
      !futureQtyReport.decisions.some((d) => d.missing_facts?.missing_fields?.includes("trip_date"))) {
    throw new Error("A future quantity rule requires an explicit trip date.");
  }
  execSeed("MATCH (r:RuleTier {id:'wasm_future_qty'})-[:BACKED_BY]->(e:Evidence) SET r.effective_from='Unknown', e.effective_date='Unknown', e.last_checked_at='2026-12-10'");
  for (const [tripDate, expected] of [["2026-12-09", "VERIFY_OFFICIAL_PORTAL"], ["2026-12-10", "ban"]]) {
    const report = checkItineraryCompliance(execSeed, sharedQueries, futureQtyTrip.itineraryId, futureQtyTrip.travelerId, { tripDate });
    if (report.overall_action !== expected || (tripDate === "2026-12-09" && report.aggregation_violations.length)) {
      throw new Error(`Snapshot timing must also govern quantity aggregation: ${tripDate} ${report.overall_action}`);
    }
  }
  execSeed("MATCH (r:RuleTier {id:'wasm_future_qty'}) DETACH DELETE r");
  execSeed("MATCH (e:Evidence {id:'wasm_future_qty_ev'}) DETACH DELETE e");
  for (const [state, expected] of [[null, "ban"], ["spare", "ban"], ["installed", "VERIFY_OFFICIAL_PORTAL"], ["unknown", "VERIFY_OFFICIAL_PORTAL"]]) {
    const trip = createCustomTrip(execSeed, sharedQueries, {
      itineraryName: "Direct battery state", travelerName: "Battery state test",
      legs: [{ origin: "PEK", destination: "SIN", airline: "SQ" }],
      items: [{ item_id: "spare_drone_bat_77wh", bag_type: "checked", qty: 1, unit_value: 77, battery_state: state }],
    });
    const report = checkItineraryCompliance(execSeed, sharedQueries, trip.itineraryId, trip.travelerId, { tripDate: "2026-12-10" });
    if (report.overall_action !== expected || (state && !report.decisions.some((d) => d.triggered_facts?.battery_state === state))) {
      throw new Error(`Direct battery state mismatch: ${JSON.stringify({ state, expected, actual: report.overall_action })}`);
    }
    if (state === "installed") {
      const beforeState = computeStateSnapshot(execSeed, trip.itineraryId, trip.travelerId);
      const unit = report.decisions.find((d) => d.triggered_facts?.battery_state === state).packed_unit_id;
      execSeed("MATCH (u:PackedUnit {id:$id}) SET u.battery_state='unknown'", { id: unit });
      if (beforeState.state_digest === computeStateSnapshot(execSeed, trip.itineraryId, trip.travelerId).state_digest) {
        throw new Error("Battery state changes must invalidate solver previews.");
      }
    }
  }
  for (const [itemId, expected] of [
    ["laptop_ultrabook_55wh", "VERIFY_OFFICIAL_PORTAL"],
    ["tablet_ipad_pro_38wh", "VERIFY_OFFICIAL_PORTAL"],
    ["spare_drone_bat_77wh", "ban"],
  ]) {
    const trip = createCustomTrip(execSeed, sharedQueries, {
      legs: [{ origin: "JFK", destination: "LHR", airline: "CA" }],
      items: [{ item_id: itemId, bag_type: "checked", qty: 1 }],
    });
    const report = checkItineraryCompliance(execSeed, sharedQueries, trip.itineraryId, trip.travelerId, { tripDate: "2026-12-10" });
    if (report.overall_action !== expected ||
        (expected === "VERIFY_OFFICIAL_PORTAL" && !report.decisions.some((d) => d.triggered_facts?.battery_state === "installed"))) {
      throw new Error(`Catalog battery state mismatch: ${itemId} ${report.overall_action}`);
    }
  }
  execSeed(`MATCH (j:Country {code:'US'}), (c:RegCategory {code:'lithium_battery'})
    CREATE (r:RuleTier {id:'wasm_geo_allow', placement:'carry_on', agg_scope:'per_leg_person',
      is_catch_all:true, battery_state:'spare', action:'allow', verified:true, effective_from:'2026-01-01'}),
    (e:Evidence {id:'wasm_geo_allow_ev', source_url:'https://example.invalid', quote:'synthetic test',
      effective_date:'2026-01-01', provenance_tier:'primary_excerpt'}),
    (j)-[:ENFORCES {scope:'security_airside'}]->(r), (r)-[:APPLIES_TO]->(c), (r)-[:BACKED_BY]->(e)`);
  const geoAllowTrip = createCustomTrip(execSeed, sharedQueries, {
    legs: [{ origin: "JFK", destination: "LHR", airline: "CA" }],
    items: [{ item_id: "power_bank_20000", bag_type: "carry_on", qty: 1, unit_value: 74 }],
  });
  const geoAllowReport = checkItineraryCompliance(execSeed, sharedQueries, geoAllowTrip.itineraryId, geoAllowTrip.travelerId, { tripDate: "2026-12-10" });
  if (geoAllowReport.overall_action !== "VERIFY_OFFICIAL_PORTAL" ||
      !geoAllowReport.decisions.some((d) => d.missing_facts?.missing_fields?.includes("airline_specific_policy"))) {
    throw new Error("Geographic permission cannot establish a carrier's battery policy");
  }
  execSeed("MATCH (r:RuleTier {id:'wasm_geo_allow'}) DETACH DELETE r");
  execSeed("MATCH (e:Evidence {id:'wasm_geo_allow_ev'}) DETACH DELETE e");
  for (const [airline, placement, itemId, wh, date, expected, ruleId] of [
    ["CX", "checked", "spare_drone_bat_77wh", 77, "2026-12-10", "ban", "cx_spare_lithium_checked"],
    ["CX", "checked", "laptop_ultrabook_55wh", 55, "2026-12-10", "VERIFY_OFFICIAL_PORTAL", null],
    ["CX", "checked", "spare_drone_bat_77wh", 77, "2026-12-09", "VERIFY_OFFICIAL_PORTAL", null],
    ["AA", "checked", "power_bank_20000", 74, "2026-12-10", "ban", "aa_power_bank_checked"],
    ["AA", "carry_on", "power_bank_120wh", 100.01, "2026-12-10", "ban", "aa_power_bank_carry_gt100"],
    ["AA", "carry_on", "power_bank_120wh", 100, "2026-12-10", "VERIFY_OFFICIAL_PORTAL", null],
    ["AA", "carry_on", "spare_drone_bat_77wh", 120, "2026-12-10", "VERIFY_OFFICIAL_PORTAL", null],
    ["NZ", "checked", "power_bank_20000", 74, "2026-12-10", "ban", "nz_power_bank_checked"],
    ["NZ", "carry_on", "power_bank_120wh", 100.01, "2026-12-10", "ban", "nz_power_bank_carry_gt100"],
    ["NZ", "carry_on", "power_bank_120wh", 100, "2026-12-10", "VERIFY_OFFICIAL_PORTAL", null],
    ["NZ", "carry_on", "power_bank_120wh", 120, "2026-12-09", "VERIFY_OFFICIAL_PORTAL", null],
    ["NZ", "carry_on", "spare_drone_bat_77wh", 120, "2026-12-10", "VERIFY_OFFICIAL_PORTAL", null],
    ["BA", "carry_on", "power_bank_120wh", 120, "2026-12-10", "VERIFY_OFFICIAL_PORTAL", null],
  ]) {
    const trip = createCustomTrip(execSeed, sharedQueries, {
      legs: [{ origin: "LHR", destination: "JFK", airline }],
      items: [{ item_id: itemId, bag_type: placement, qty: 1, unit_value: wh }],
    });
    const report = checkItineraryCompliance(execSeed, sharedQueries, trip.itineraryId, trip.travelerId, { tripDate: date });
    if (report.overall_action !== expected || (ruleId && !report.decisions.some((d) => d.rule_id === ruleId))) {
      throw new Error(`Carrier battery scope mismatch: ${airline} ${itemId} ${placement} ${date} ${report.overall_action}`);
    }
  }
  for (const item of [
    { item_id: "spare_drone_bat_77wh", battery_state: "invalid" },
    { item_id: "drone_dji_mavic_pro", battery_state: "spare" },
  ]) {
    let rejected = false;
    try {
      createCustomTrip(execSeed, sharedQueries, {
        legs: [{ origin: "PEK", destination: "SIN", airline: "CA" }], items: [item],
      });
    } catch (error) {
      rejected = error.message.includes("battery_state");
    }
    if (!rejected) throw new Error(`Invalid battery state input was not rejected: ${JSON.stringify(item)}`);
  }
  // Exercise state filtering under a synthetic adoption assumption only.
  execSeed("MATCH (r:RuleTier {id:'iata_ecig_checked'}) SET r.verified = true");
  execSeed("MATCH (a:Airline {code:'QF'}), (r:RuleTier {id:'iata_ecig_checked'}) CREATE (a)-[:ENFORCES {scope:'security_airside'}]->(r)");
  for (const [itemId, state, tripDate, expected] of [
    ["vape_device", null, "2026-12-10", "ban"],
    ["vape_device", "unknown", "2026-12-10", "VERIFY_OFFICIAL_PORTAL"],
    ["vape_device", null, "2026-12-09", "VERIFY_OFFICIAL_PORTAL"],
    ["vape_nicotine_vape_juice", null, "2026-12-10", "VERIFY_OFFICIAL_PORTAL"],
  ]) {
    const trip = createCustomTrip(execSeed, sharedQueries, {
      itineraryName: "Vape checked", travelerName: "Vape test",
      legs: [{ origin: "SIN", destination: "SYD", airline: "QF" }],
      items: [{ item_id: itemId, bag_type: "checked", qty: 1, battery_state: state }],
    });
    const report = checkItineraryCompliance(execSeed, sharedQueries, trip.itineraryId, trip.travelerId, { tripDate });
    if (report.overall_action !== expected ||
        (expected === "ban" && !report.decisions.some((d) => d.rule_id === "iata_ecig_checked" &&
          d.triggered_facts?.battery_state === "installed" && d.evidence?.[0]?.source_url?.includes("iata.org")))) {
      throw new Error(`Vape battery scope mismatch: ${JSON.stringify({ itemId, state, tripDate, expected, actual: report.overall_action })}`);
    }
  }
  execSeed("MATCH (r:RuleTier {id:'iata_ecig_checked'}) SET r.verified = false");
  execSeed("MATCH (:Airline {code:'QF'})-[e:ENFORCES]->(:RuleTier {id:'iata_ecig_checked'}) DELETE e");
  const mixedTrip = createCustomTrip(execSeed, sharedQueries, {
    itineraryName: "Mixed power banks", travelerName: "Mixed PB review",
    legs: [{ origin: "PEK", destination: "SIN", airline: "SQ" }],
    items: [{ item_id: "power_bank_20000", bag_type: "carry_on", qty: 2, unit_value: 74 }],
  });
  const secondBagId = `${mixedTrip.travelerId}_second_carry`;
  execSeed("MATCH (t:Traveler {id:$tid}) CREATE (t)-[:OWNS]->(:TravelerBag {id:$bid, bag_type:'carry_on'})", { tid: mixedTrip.travelerId, bid: secondBagId });
  addItemToTravelerBag(execSeed, sharedQueries, { bagId: secondBagId, itemId: "pb_30000mah_111wh", qty: 1, unitValue: 111 });
  const mixedReport = checkItineraryCompliance(execSeed, sharedQueries, mixedTrip.itineraryId, mixedTrip.travelerId, { tripDate: "2026-04-15" });
  if (!["VERIFY_OFFICIAL_PORTAL", "ban"].includes(mixedReport.overall_action)) {
    throw new Error("Mixed-capacity power banks in separate carry-on bags must not silently pass.");
  }
  const sqSingle = createCustomTrip(execSeed, sharedQueries, {
    legs: [{ origin: "SIN", destination: "LHR", airline: "SQ" }],
    items: [{ item_id: "power_bank_20000", bag_type: "carry_on", qty: 1, unit_value: 74 }],
  });
  const sqSingleReport = checkItineraryCompliance(execSeed, sharedQueries, sqSingle.itineraryId, sqSingle.travelerId, { tripDate: "2026-12-10" });
  const sqEvidence = sqSingleReport.decisions.find((d) => d.rule_id === "sq_pb_carry_0_100")?.evidence?.[0];
  if (!sqEvidence?.temporal_basis?.includes("effective_from unknown")) {
    throw new Error("A source retrieval date must not be represented as a legal effective date.");
  }
  for (const [terminal, capacity, profile, expected] of [
    ["T2", 2000, "ordinary_shampoo_nonhazardous", "allow"],
    ["3", 120, "ordinary_shampoo_nonhazardous", "allow"],
    ["5", 120, "ordinary_shampoo_nonhazardous", "allow"],
    ["4", 120, "ordinary_shampoo_nonhazardous", "VERIFY_OFFICIAL_PORTAL"],
    [null, 120, "ordinary_shampoo_nonhazardous", "VERIFY_OFFICIAL_PORTAL"],
    ["3", 2001, "ordinary_shampoo_nonhazardous", "VERIFY_OFFICIAL_PORTAL"],
    ["3", 119, "ordinary_shampoo_nonhazardous", "VERIFY_OFFICIAL_PORTAL"],
    ["3", null, "ordinary_shampoo_nonhazardous", "VERIFY_OFFICIAL_PORTAL"],
    ["3", 120, null, "VERIFY_OFFICIAL_PORTAL"],
  ]) {
    const t = createCustomTrip(execSeed, sharedQueries, {
      itineraryName: "Heathrow scoped liquid", travelerName: "Test traveler",
      legs: [{ origin: "LHR", destination: "JFK", airline: "BA", origin_terminal: terminal }],
      items: [{ item_id: "shampoo_120ml", bag_type: "carry_on", qty: 1, unit_value: 120, liquid_profile: profile, liquid_container_type: "nonmetal_noninsulated", liquid_capacity_ml: capacity }],
    });
    const r = checkItineraryCompliance(execSeed, sharedQueries, t.itineraryId, t.travelerId, { tripDate: "2026-12-10" });
    if (r.overall_action !== expected || (expected === "allow" && !r.decisions.some((d) => d.rule_id === "lhr_t235_shampoo_carry_2l" && d.evidence?.[0]?.source_url?.includes("heathrow.com")))) {
      throw new Error(`Heathrow liquid scope mismatch: ${JSON.stringify({ terminal, capacity, profile, expected, actual: r.overall_action })}`);
    }
    if (terminal === "3" && capacity === 120 && profile) {
      const beforeFacts = computeStateSnapshot(execSeed, t.itineraryId, t.travelerId);
      execSeed("MATCH (fl:FlightLeg {id:$id}) SET fl.origin_terminal='4'", { id: `${t.itineraryId}_leg_1` });
      const afterTerminal = computeStateSnapshot(execSeed, t.itineraryId, t.travelerId);
      if (beforeFacts.state_digest === afterTerminal.state_digest) throw new Error("Terminal changes must invalidate solver previews.");
    }
  }
  for (const [capacity, profile, tripDate, expected, itemId] of [
    [100, "ordinary_shampoo_nonhazardous", "2026-12-10", "VERIFY_OFFICIAL_PORTAL", "shampoo_120ml"],
    [100.1, "ordinary_shampoo_nonhazardous", "2026-12-10", "ban", "shampoo_120ml"],
    [200, null, "2026-12-10", "VERIFY_OFFICIAL_PORTAL", "shampoo_120ml"],
    [200, "ordinary_shampoo_nonhazardous", "2026-12-09", "VERIFY_OFFICIAL_PORTAL", "shampoo_120ml"],
    [300, "ordinary_shampoo_nonhazardous", "2026-12-10", "ban", "lag_shampoo_300"],
    [125, "ordinary_shampoo_nonhazardous", "2026-12-10", "ban", "travel_shampoo_60ml"],
    [300, "ordinary_shampoo_nonhazardous", "2026-12-10", "VERIFY_OFFICIAL_PORTAL", "lag_dry_shampoo_200"],
    [300, null, "2026-12-10", "VERIFY_OFFICIAL_PORTAL", "lag_shampoo_300"],
  ]) {
    const trip = createCustomTrip(execSeed, sharedQueries, {
      itineraryName: "TSA scoped shampoo", travelerName: "TSA test",
      legs: [{ origin: "LAX", destination: "LHR", airline: "AA" }],
      items: [{ item_id: itemId, bag_type: "carry_on", qty: 1, unit_value: 50,
        liquid_profile: profile, liquid_container_type: "nonmetal_noninsulated", liquid_capacity_ml: capacity }],
    });
    const report = checkItineraryCompliance(execSeed, sharedQueries, trip.itineraryId, trip.travelerId, { tripDate });
    if (report.overall_action !== expected ||
        (expected === "ban" && !report.decisions.some((d) =>
          d.rule_id === "us_tsa_shampoo_carry_gt100" && d.evidence?.[0]?.source_url?.includes("tsa.gov")))) {
      throw new Error(`TSA shampoo scope mismatch: ${JSON.stringify({ capacity, profile, tripDate, expected, actual: report.overall_action })}`);
    }
  }
  for (const [origin, destination, capacity, profile, tripDate, expected, itemId] of [
    ["YYZ", "LHR", 300, "ordinary_shampoo_nonhazardous", "2026-12-10", "ban", "lag_shampoo_300"],
    ["YYZ", "LHR", 100, "ordinary_shampoo_nonhazardous", "2026-12-10", "VERIFY_OFFICIAL_PORTAL", "lag_shampoo_300"],
    ["YYZ", "LHR", 300, null, "2026-12-10", "VERIFY_OFFICIAL_PORTAL", "lag_shampoo_300"],
    ["YYZ", "LHR", 300, "ordinary_shampoo_nonhazardous", "2026-12-09", "VERIFY_OFFICIAL_PORTAL", "lag_shampoo_300"],
    ["YYZ", "LHR", 300, "ordinary_shampoo_nonhazardous", "2026-12-10", "VERIFY_OFFICIAL_PORTAL", "lag_dry_shampoo_200"],
  ]) {
    const trip = createCustomTrip(execSeed, sharedQueries, {
      itineraryName: "CATSA scoped shampoo", travelerName: "CATSA test",
      legs: [{ origin, destination, airline: "AC" }],
      items: [{ item_id: itemId, bag_type: "carry_on", qty: 1, unit_value: 50,
        liquid_profile: profile, liquid_container_type: "nonmetal_noninsulated", liquid_capacity_ml: capacity }],
    });
    const report = checkItineraryCompliance(execSeed, sharedQueries, trip.itineraryId, trip.travelerId, { tripDate });
    if (report.overall_action !== expected ||
        (expected === "ban" && !report.decisions.some((d) =>
          d.rule_id === "ca_catsa_shampoo_carry_gt100" && d.evidence?.[0]?.source_url?.includes("catsa-acsta.gc.ca")))) {
      throw new Error(`CATSA shampoo scope mismatch: ${JSON.stringify({ origin, destination, capacity, profile, tripDate, expected, actual: report.overall_action })}`);
    }
  }
  if (!Array.isArray(before.decisive_edges) || before.decisive_edges.length === 0) {
    throw new Error("Expected before.decisive_edges to be non-empty for ban outcome.");
  }
  const banDec = before.decisions.find((d) => d.action === "ban");
  if (
    !banDec ||
    !("checkpoint_type" in banDec) ||
    !("recheck_baggage" in banDec) ||
    !("jurisdiction_code" in banDec) ||
    !("depth" in banDec) ||
    !("unit_value" in banDec) ||
    !Array.isArray(banDec.decisive_edges) ||
    banDec.decisive_edges.length === 0 ||
    !banDec.evidence?.[0]?.effective_date
  ) {
    throw new Error(`Aligned decision fields, effective_date, or decisive_edges missing on ban decision: ${JSON.stringify(banDec)}`);
  }
  const unresolvedItem = customComp.unresolved_items[0];
  if (
    !unresolvedItem ||
    !unresolvedItem.missing_facts ||
    !Array.isArray(unresolvedItem.official_portals) ||
    unresolvedItem.official_portals.length < 2
  ) {
    throw new Error(`Expected missing_facts and official_portals on unresolved item: ${JSON.stringify(unresolvedItem)}`);
  }

  // Verify solveMinimalPackingFix on a fresh custom trip with 20000mAh power bank in checked bag
  const fixTrip = createCustomTrip(execSeed, sharedQueries, {
    name: "PEK -> SIN Fix Test",
    travelerName: "Fix Tester",
    legs: [
      { leg_order: 1, origin: "PEK", destination: "SIN", airline: "SQ", flight_no: "SQ801" },
    ],
  });
  // Clear starter items and place power bank in checked bag
  execSeed(
    "MATCH (t:Traveler {id: $tid})-[:OWNS]->(:TravelerBag)-[:HOLDS]->(u:PackedUnit) DETACH DELETE u",
    { tid: fixTrip.travelerId }
  );
  const fixInv = getTravelerInventory(execSeed, sharedQueries, fixTrip.travelerId);
  const checkedBag = fixInv.bags.find((b) => b.bag_type === "checked");
  addItemToTravelerBag(execSeed, sharedQueries, {
    bagId: checkedBag.bag_id,
    itemId: "pb_20000mah_65w",
    qty: 1,
    unitValue: 74.0,
  });
  const fixPreview = solveMinimalPackingFix(execSeed, sharedQueries, fixTrip.itineraryId, fixTrip.travelerId, {
    apply: false,
  });
  if (!fixPreview.found || fixPreview.steps.length !== 1 || fixPreview.steps[0].mode !== "move" || !fixPreview.verified_via_rollback) {
    throw new Error(`Unexpected solveMinimalPackingFix preview: ${JSON.stringify(fixPreview)}`);
  }
  const fixApplied = solveMinimalPackingFix(execSeed, sharedQueries, fixTrip.itineraryId, fixTrip.travelerId, {
    apply: true,
  });
  if (!fixApplied.found || !fixApplied.applied || fixApplied.after_overall_action !== "allow") {
    throw new Error(`Unexpected solveMinimalPackingFix apply: ${JSON.stringify(fixApplied)}`);
  }

  // Verify What-If includeUnverified=true surfaces unverified rule_id
  const unvWhatIf = registerRuleWithEvidence(execSeed, sharedQueries, {
    verify: false,
    evidence: {
      source_url: "https://forum.example.com/ba-battery-rumor",
      quote: "Rumor: BA bans 74Wh power banks in carry-on.",
      effective_date: "2026-01-01",
    },
    ruleSpec: {
      jurisdiction_code: "BA",
      reg_category: "lithium_battery",
      placement: "carry_on",
      enforces_scope: "security_airside",
      agg_scope: "per_leg_person",
      min_val: 50.0,
      max_val: 100.0,
      action: "ban",
      notes: "Unverified rumor for What-If test",
    },
  });
  const rumorTrip = createCustomTrip(execSeed, sharedQueries, {
    legs: [{ origin: "PEK", destination: "LHR", airline: "BA" }],
    items: [{ item_id: "pb_20000mah_65w", bag_type: "carry_on", qty: 1, unit_value: 74 }],
  });
  const normalComp = checkItineraryCompliance(execSeed, sharedQueries, rumorTrip.itineraryId, rumorTrip.travelerId, {
    includeUnverified: false,
  });
  const whatIfComp = checkItineraryCompliance(execSeed, sharedQueries, rumorTrip.itineraryId, rumorTrip.travelerId, {
    includeUnverified: true,
  });
  const hasUnverifiedInWhatIf =
    normalComp.overall_action === "VERIFY_OFFICIAL_PORTAL" &&
    whatIfComp.overall_action === "ban" &&
    (whatIfComp.decisions || []).some((d) => d.rule_id === unvWhatIf.created_rule_id);
  if (!hasUnverifiedInWhatIf) {
    throw new Error("Expected includeUnverified=true to apply unverified rule in What-If mode");
  }

  // Verify dropPackedUnit on detached child restores parent remaining_qty & re-triggers exposure,
  // and dropPackedUnit on parent removes both parent and detached child.
  const demoAfterHydrate = hydrateDemoTrip(execSeed, sharedQueries);
  const demoInv0 = getTravelerInventory(execSeed, sharedQueries, demoAfterHydrate.travelerId);
  const demoDrone = demoInv0.units.find((u) => u.packed_unit_id === "trav_demo_pu_drone");
  const demoCarryBag = demoInv0.bags.find((b) => b.bag_type === "carry_on");
  if (!demoDrone || !demoCarryBag) {
    throw new Error("Expected trav_demo_pu_drone and carry_on bag in demo trip for dropPackedUnit split test");
  }
  const splitForDrop = applySplitPack(execSeed, sharedQueries, {
    mode: "split",
    packedUnitId: demoDrone.packed_unit_id,
    targetBagId: demoCarryBag.bag_id,
    componentId: demoDrone.components[0].component_id,
    splitQty: 1,
  });
  if (splitForDrop.status !== "ok") {
    throw new Error(`Expected splitForDrop ok, got ${JSON.stringify(splitForDrop)}`);
  }
  const dropChildRes = dropPackedUnit(execSeed, sharedQueries, {
    packedUnitId: splitForDrop.child_packed_unit_id,
  });
  if (dropChildRes.status !== "ok") {
    throw new Error(`Expected dropChildRes ok, got ${JSON.stringify(dropChildRes)}`);
  }
  const invAfterChildDrop = getTravelerInventory(execSeed, sharedQueries, demoAfterHydrate.travelerId);
  const droneAfterChildDrop = invAfterChildDrop.units.find((u) => u.packed_unit_id === demoDrone.packed_unit_id);
  if (!droneAfterChildDrop || droneAfterChildDrop.components[0].remaining_qty !== 1) {
    throw new Error("Expected dropping detached child to restore remaining_qty=1 on parent drone");
  }
  const compAfterChildDrop = checkItineraryCompliance(
    execSeed,
    sharedQueries,
    demoAfterHydrate.itineraryId,
    demoAfterHydrate.travelerId
  );
  if (compAfterChildDrop.overall_action !== "ban") {
    throw new Error(`Expected overall_action='ban' after dropping detached battery, got ${compAfterChildDrop.overall_action}`);
  }
  if (!compAfterChildDrop.requires_violations || compAfterChildDrop.requires_violations.length < 1) {
    throw new Error(`Expected REQUIRES violation after dropping detached battery, got ${JSON.stringify(compAfterChildDrop.requires_violations)}`);
  }

  // Now split again and drop the parent drone: both parent and detached child must be removed
  const splitBeforeParentDrop = applySplitPack(execSeed, sharedQueries, {
    mode: "split",
    packedUnitId: demoDrone.packed_unit_id,
    targetBagId: demoCarryBag.bag_id,
    componentId: demoDrone.components[0].component_id,
    splitQty: 1,
  });
  const dropParentRes = dropPackedUnit(execSeed, sharedQueries, {
    packedUnitId: demoDrone.packed_unit_id,
  });
  if (dropParentRes.status !== "ok") {
    throw new Error(`Expected dropParentRes ok, got ${JSON.stringify(dropParentRes)}`);
  }
  const invAfterParentDrop = getTravelerInventory(execSeed, sharedQueries, demoAfterHydrate.travelerId);
  if (
    invAfterParentDrop.units.some(
      (u) => u.packed_unit_id === demoDrone.packed_unit_id || u.packed_unit_id === splitBeforeParentDrop.child_packed_unit_id
    )
  ) {
    throw new Error("Expected dropping parent unit to also remove detached SUB_UNIT_OF child");
  }

  // Verify INCOMPATIBLE_WITH + depth-2 solveMinimalPackingFix (split + move) in WASM
  const incTrip = createCustomTrip(execSeed, sharedQueries, {
    itineraryName: "WASM Graph Constraint Depth-2 Test",
    travelerName: "Constraint WASM Traveler",
    legs: [
      { origin: "PEK", destination: "NRT", airline: "SQ", flight_no: "SQ-test" },
    ],
    items: [
      { item_id: "spare_drone_bat_77wh", bag_type: "checked", qty: 1, unit_value: 77.0 },
      { item_id: "aerosol_deodorant_150ml", bag_type: "carry_on", qty: 1, unit_value: 80.0 },
    ],
  });
  const incBefore = checkItineraryCompliance(execSeed, sharedQueries, incTrip.itineraryId, incTrip.travelerId);
  if (incBefore.overall_action !== "ban") {
    throw new Error(`Expected ban before depth-2 constraint fix, got ${incBefore.overall_action}`);
  }
  const incFix = solveMinimalPackingFix(execSeed, sharedQueries, incTrip.itineraryId, incTrip.travelerId, {
    apply: true,
  });
  if (incFix.found || !incFix.applied || incFix.resolution_status !== "improved_with_verification_or_residual" || incFix.after_overall_action !== "VERIFY_OFFICIAL_PORTAL" || incFix.steps.length !== 1 || incFix.selected_option !== "keep_all_items") {
    throw new Error(`Expected the battery move to preserve unresolved liquid verification without dropping the aerosol, got ${JSON.stringify(incFix)}`);
  }
  const incModes = new Set(incFix.steps.map((s) => s.mode));
  if (!incModes.has("move")) {
    throw new Error(`Expected depth-2 move modes, got ${JSON.stringify(incFix.steps)}`);
  }
  const incAfter = checkItineraryCompliance(execSeed, sharedQueries, incTrip.itineraryId, incTrip.travelerId);
  if (
    incAfter.overall_action !== "VERIFY_OFFICIAL_PORTAL" ||
    (incAfter.bag_constraint_violations || []).length !== 0 ||
    (incAfter.requires_violations || []).length !== 0
  ) {
    throw new Error(`Expected clean allow after depth-2 fix, got ${JSON.stringify(incAfter)}`);
  }

  // Verify dropPackedUnit removes item and keeps session active when 0 units remain
  const invBeforeDrop = getTravelerInventory(execSeed, sharedQueries, fixTrip.travelerId);
  if (invBeforeDrop.units.length !== 1) {
    throw new Error(`Expected 1 unit before drop, got ${invBeforeDrop.units.length}`);
  }
  const dropRes = dropPackedUnit(execSeed, sharedQueries, {
    packedUnitId: invBeforeDrop.units[0].packed_unit_id,
  });
  if (dropRes.status !== "ok") {
    throw new Error(`Expected dropPackedUnit status='ok', got ${JSON.stringify(dropRes)}`);
  }
  const invAfterDrop = getTravelerInventory(execSeed, sharedQueries, fixTrip.travelerId);
  if (invAfterDrop.units.length !== 0) {
    throw new Error(`Expected 0 units after drop, got ${invAfterDrop.units.length}`);
  }
  const sessAfterDrop = inspectSessionState(execSeed);
  if (!sessAfterDrop.hasActiveTrip) {
    throw new Error("Expected hasActiveTrip to remain true after dropping last packed unit");
  }
  const missingDrop = dropPackedUnit(execSeed, sharedQueries, {
    packedUnitId: "pu_nonexistent_123",
  });
  if (missingDrop.status !== "error") {
    throw new Error("Expected dropPackedUnit on nonexistent unit to return error");
  }

  // Verify resolveItems + native Cypher WRRF resolve_item_hybrid in WASM
  execSeed("MATCH (i:Item {id: 'power_bank_20000'}) SET i.embedding = [1.0, 0.0, 0.0, 0.0]");
  execSeed("CREATE VECTOR INDEX item_vec IF NOT EXISTS FOR (n:Item) ON (n.embedding) OPTIONS {indexConfig: {`vector.dimensions`: 4, `vector.similarity_function`: 'cosine'}}");
  const wasmResolved = resolveItems(
    execSeed,
    sharedQueries,
    [
      { item_query: "power_bank_20000", qty: 1 },
      { item_query: "usb-c charging brick", qty: 1 },
    ],
    {
      hybrid: true,
      embeddingsByQuery: { "usb-c charging brick": [1.0, 0.0, 0.0, 0.0] },
    }
  );
  if (
    wasmResolved.resolved.length !== 2 ||
    wasmResolved.resolved[0].match_method !== "exact_id" ||
    wasmResolved.resolved[1].item_id !== "power_bank_20000" ||
    wasmResolved.resolved[1].match_method !== "hybrid"
  ) {
    throw new Error(`Unexpected WASM resolveItems hybrid result: ${JSON.stringify(wasmResolved)}`);
  }

  // Verify solveMinimalPackingFix: qty > 1 skips split, allowDrop fallback works, and tripDate filters future rules.
  const gasTrip = createCustomTrip(execSeed, sharedQueries, {
    itineraryName: "Gas Drop Test",
    travelerName: "Gas Tester",
    legs: [{ origin: "PEK", destination: "SIN", airline: "SQ", flight_no: "SQ801" }],
    items: [{ item_id: "drone_dji_mini", bag_type: "checked", qty: 2 }],
  });
  const gasFixNoSplit = solveMinimalPackingFix(execSeed, sharedQueries, gasTrip.itineraryId, gasTrip.travelerId, {
    apply: false,
  });
  if (gasFixNoSplit.steps.some((s) => s.mode === "split")) {
    throw new Error(`Expected no split step for qty=2 unit, got ${JSON.stringify(gasFixNoSplit.steps)}`);
  }

  // Test drop fallback when move cannot resolve (200Wh battery >160Wh is banned in both carry_on and checked)
  const dropOnlyTrip = createCustomTrip(execSeed, sharedQueries, {
    itineraryName: "Drop Only Test",
    travelerName: "Drop Only",
    legs: [{ origin: "PEK", destination: "SIN", airline: "SQ", flight_no: "SQ801" }],
    items: [{ item_id: "pb_20000mah_65w", bag_type: "carry_on", qty: 1, unit_value: 200 }],
  });
  const noDropFix = solveMinimalPackingFix(execSeed, sharedQueries, dropOnlyTrip.itineraryId, dropOnlyTrip.travelerId, {
    allowDrop: false,
    apply: false,
  });
  if (noDropFix.found) {
    throw new Error("Expected allowDrop=false not to find a fix for >160Wh battery banned in all bags");
  }
  const withDropFix = solveMinimalPackingFix(execSeed, sharedQueries, dropOnlyTrip.itineraryId, dropOnlyTrip.travelerId, {
    allowDrop: true,
    apply: false,
  });
  if (!withDropFix.found || withDropFix.steps[0]?.mode !== "drop") {
    throw new Error(`Expected drop fallback fix, got ${JSON.stringify(withDropFix)}`);
  }
  // Verify rollback/undo of drop left the unit intact
  const stillBannedAfterDropDry = checkItineraryCompliance(execSeed, sharedQueries, dropOnlyTrip.itineraryId, dropOnlyTrip.travelerId);
  if (stillBannedAfterDropDry.overall_action !== "ban") {
    throw new Error(`Expected drop dry-run undo to preserve ban, got ${stillBannedAfterDropDry.overall_action}`);
  }

  // Test tripDate filtering in WASM checkItineraryCompliance & solveMinimalPackingFix
  const dateTrip = createCustomTrip(execSeed, sharedQueries, {
    itineraryName: "Date Filter Test",
    travelerName: "Date Tester",
    legs: [{ origin: "PEK", destination: "SIN", airline: "CA", flight_no: "CA975" }],
    items: [{ item_id: "pb_20000mah_65w", bag_type: "carry_on", qty: 1, unit_value: 74 }],
  });
  registerRuleWithEvidence(execSeed, sharedQueries, {
    verify: true,
    evidence: {
      source_url: "https://www.airchina.com/future-rule",
      quote: "Future 50Wh ban effective 2027-06-01",
      effective_date: "2027-06-01",
    },
    ruleSpec: {
      jurisdiction_code: "CA",
      reg_category: "lithium_battery",
      enforces_scope: "security_airside",
      placement: "carry_on",
      agg_scope: "per_leg_person",
      min_val: 50.0,
      max_val: 100.0,
      action: "ban",
    },
  });
  const date2026 = checkItineraryCompliance(execSeed, sharedQueries, dateTrip.itineraryId, dateTrip.travelerId, {
    tripDate: "2026-12-15",
  });
  if (date2026.overall_action !== "VERIFY_OFFICIAL_PORTAL") {
    throw new Error(`Expected tripDate=2026-12-15 to ignore 2027 rule and verify the carrier, got ${date2026.overall_action}`);
  }
  const date2027 = checkItineraryCompliance(execSeed, sharedQueries, dateTrip.itineraryId, dateTrip.travelerId, {
    tripDate: "2027-07-01",
  });
  if (date2027.overall_action !== "ban") {
    throw new Error(`Expected tripDate=2027-07-01 to enforce 2027 rule, got ${date2027.overall_action}`);
  }
  const dateFix2026 = solveMinimalPackingFix(execSeed, sharedQueries, dateTrip.itineraryId, dateTrip.travelerId, {
    trip_date: "2026-12-15",
  });
  if (dateFix2026.already_compliant) {
    throw new Error("Carrier verification remains outstanding before the future rule takes effect.");
  }

  // Verify Depth-2 non-drop + drop combination (split/move + drop) and dry-run rollback
  const d2DropTrip = createCustomTrip(execSeed, sharedQueries, {
    itineraryName: "D2 NonDrop + Drop",
    travelerName: "D2 Drop Tester",
    legs: [{ origin: "PEK", destination: "SIN", airline: "SQ", flight_no: "SQ801" }],
    items: [
      { item_id: "spare_drone_bat_77wh", bag_type: "checked", qty: 1, unit_value: 77.0 },
      { item_id: "pb_20000mah_65w", bag_type: "carry_on", qty: 1, unit_value: 200 },
    ],
  });
  const d2DropDry = solveMinimalPackingFix(execSeed, sharedQueries, d2DropTrip.itineraryId, d2DropTrip.travelerId, {
    apply: false,
    allowDrop: true,
    maxDepth: 2,
    tripDate: "2026-12-15",
  });
  if (d2DropDry.found || d2DropDry.after_overall_action !== "VERIFY_OFFICIAL_PORTAL" ||
      d2DropDry.steps.length !== 2 || d2DropDry.steps[1].mode !== "drop") {
    throw new Error(`Expected 2-step non-drop+drop fix, got ${JSON.stringify(d2DropDry.steps)}`);
  }
  const d2AfterDryUnits = execSeed(
    `MATCH (t:Traveler {id: $tid})-[:OWNS]->(:TravelerBag)-[:HOLDS]->(u:PackedUnit) RETURN u.id AS id`,
    { tid: d2DropTrip.travelerId }
  ).rows;
  if (d2AfterDryUnits.length !== 2) {
    throw new Error(`Expected dry-run non-drop+drop to preserve 2 PackedUnits, got ${d2AfterDryUnits.length}`);
  }

  // Ticket 1 WASM parity checks:
  // (a) verified=true allow rule WITHOUT Evidence node cannot win formal check
  execSeed(
    `MATCH (c:Country {code: 'LK'}), (rc:RegCategory {code: 'controlled_medication'})
     CREATE (c)-[:ENFORCES {scope: 'customs_landside'}]->(r:RuleTier {
       id: 'wasm_lk_no_ev_allow', placement: 'carry_on', agg_scope: 'per_customs_entry',
       is_catch_all: true, action: 'allow', source: 'LK', verified: true,
       notes: 'No-evidence allow rule'
     })-[:APPLIES_TO]->(rc)`
  );
  const noEvTrip = createCustomTrip(execSeed, sharedQueries, {
    itineraryName: "PEK -> CMB NoEv",
    travelerName: "NoEv WASM",
    legs: [{ origin: "PEK", destination: "CMB", airline: "CA", flight_no: "CA425" }],
    items: [{ item_id: "med_tramadol", bag_type: "carry_on", qty: 1 }],
  });
  const noEvRep = checkItineraryCompliance(execSeed, sharedQueries, noEvTrip.itineraryId, noEvTrip.travelerId);
  if (noEvRep.overall_action !== "VERIFY_OFFICIAL_PORTAL") {
    throw new Error(`Expected no-evidence verified=true allow rule to be ignored, got ${noEvRep.overall_action}`);
  }

  // (b) Claim checker: zero-hit report rejects unrelated graph rule; contradictory all-clear + VOP rejected
  const zeroClaim = verifyAgentClaims(execSeed, "Rule sg_med_carry allows your item.", {
    overall_action: "allow",
    decisions: [],
  });
  if (zeroClaim.passed || !zeroClaim.issues.some((i) => i.type === "out_of_scope_rule_citation")) {
    throw new Error(`Expected zero-hit claim check to reject sg_med_carry, got ${JSON.stringify(zeroClaim)}`);
  }
  const badVopClaim = verifyAgentClaims(execSeed, "Everything is allowed. Official rules apply.", noEvRep);
  if (
    badVopClaim.passed ||
    !badVopClaim.issues.some((i) => i.type === "contradictory_all_clear_with_pending_verification")
  ) {
    throw new Error(`Expected contradictory all-clear claim to fail, got ${JSON.stringify(badVopClaim)}`);
  }
  const goodVopClaim = verifyAgentClaims(
    execSeed,
    "Verification required at CMB destination customs; check the official portal before departure.",
    noEvRep
  );
  if (!goodVopClaim.passed) {
    throw new Error(`Expected accurate VOP claim to pass, got ${JSON.stringify(goodVopClaim)}`);
  }

  // Battery state (installed vs spare) & UK med 3-way parity in WASM
  const instWasmTrip = createCustomTrip(execSeed, sharedQueries, {
    itineraryName: "Installed Checked WASM",
    travelerName: "Installed WASM",
    legs: [{ origin: "PEK", destination: "SIN", airline: "CA", flight_no: "CA975" }],
    items: [{ item_id: "drone_dji_mini", bag_type: "checked", qty: 1 }],
  });
  const instWasmRep = checkItineraryCompliance(execSeed, sharedQueries, instWasmTrip.itineraryId, instWasmTrip.travelerId);
  if (instWasmRep.overall_action !== "VERIFY_OFFICIAL_PORTAL") {
    throw new Error(`Expected installed drone battery in checked to return VERIFY_OFFICIAL_PORTAL, got ${instWasmRep.overall_action}`);
  }
  const ukDocsTrip = createCustomTrip(execSeed, sharedQueries, {
    itineraryName: "UK Med <=90d WASM",
    travelerName: "UK Docs WASM",
    residency_status: "non_uk_resident",
    legs: [{ origin: "JFK", destination: "LHR", airline: "BA", flight_no: "BA112" }],
    items: [{ item_id: "med_tramadol", bag_type: "carry_on", qty: 1, unit_value: 30.0, drug_schedule: "schedule_2" }],
  });
  const ukDocsRep = checkItineraryCompliance(execSeed, sharedQueries, ukDocsTrip.itineraryId, ukDocsTrip.travelerId);
  if (ukDocsRep.overall_action !== "documentation_required") {
    throw new Error(`Expected UK 30d med (with schedule+residency) to return documentation_required, got ${ukDocsRep.overall_action}`);
  }
  const ukChkTrip = createCustomTrip(execSeed, sharedQueries, {
    itineraryName: "UK Med Checked 30d WASM",
    travelerName: "UK Chk WASM",
    residency_status: "non_uk_resident",
    legs: [{ origin: "JFK", destination: "LHR", airline: "BA", flight_no: "BA112" }],
    items: [{ item_id: "med_tramadol", bag_type: "checked", qty: 1, unit_value: 30.0, drug_schedule: "schedule_2" }],
  });
  const ukChkRep = checkItineraryCompliance(execSeed, sharedQueries, ukChkTrip.itineraryId, ukChkTrip.travelerId);
  const ukChkRules = Object.fromEntries(ukChkRep.decisions.map((d) => [d.rule_id, d.action]));
  if (ukChkRules.uk_med_checked_hand_luggage_only !== "ban" || ukChkRules.uk_med_carry_le_90d !== "documentation_required") {
    throw new Error(`Expected UK checked 30d med to emit both placement ban and documentation_required, got ${JSON.stringify(ukChkRules)}`);
  }
  const ukSupply = ukChkRep.decisions.find((d) => d.rule_id === "uk_med_carry_le_90d");
  const ukStoredEvidence = execSeed(
    "MATCH (:RuleTier {id:$rule})-[:BACKED_BY]->(e:Evidence) RETURN e.id AS id, e.quote AS quote",
    { rule: "uk_med_carry_le_90d" }
  ).rows[0];
  if (ukSupply.evidence_id !== ukStoredEvidence.id || ukSupply.evidence[0]?.quote !== ukStoredEvidence.quote) {
    throw new Error("UK supply obligation must use the evidence linked to its own rule.");
  }
  const ukLicTrip = createCustomTrip(execSeed, sharedQueries, {
    itineraryName: "UK Med >90d WASM",
    travelerName: "UK Lic WASM",
    residency_status: "non_uk_resident",
    legs: [{ origin: "JFK", destination: "LHR", airline: "BA", flight_no: "BA112" }],
    items: [{ item_id: "med_tramadol", bag_type: "carry_on", qty: 1, unit_value: 120.0, drug_schedule: "schedule_2" }],
  });
  const ukLicRep = checkItineraryCompliance(execSeed, sharedQueries, ukLicTrip.itineraryId, ukLicTrip.travelerId);
  if (ukLicRep.overall_action !== "VERIFY_OFFICIAL_PORTAL") {
    throw new Error(`Expected UK >90d med to return VERIFY_OFFICIAL_PORTAL, got ${ukLicRep.overall_action}`);
  }
  const ukResForeignTrip = createCustomTrip(execSeed, sharedQueries, {
    itineraryName: "UK Resident Foreign Rx WASM",
    travelerName: "UK Res Foreign WASM",
    residency_status: "uk_resident",
    prescription_origin: "foreign_prescriber",
    legs: [{ origin: "JFK", destination: "LHR", airline: "BA", flight_no: "BA112" }],
    items: [{ item_id: "med_tramadol", bag_type: "carry_on", qty: 1, unit_value: 30.0, drug_schedule: "schedule_3" }],
  });
  const ukResForeignRep = checkItineraryCompliance(execSeed, sharedQueries, ukResForeignTrip.itineraryId, ukResForeignTrip.travelerId);
  if (
    ukResForeignRep.overall_action !== "VERIFY_OFFICIAL_PORTAL" ||
    !ukResForeignRep.decisions[0].missing_facts?.missing_fields?.includes("dflu_contact_required_for_uk_resident_foreign_rx")
  ) {
    throw new Error(`Expected UK resident foreign Rx to require DFLU verification, got ${JSON.stringify(ukResForeignRep.decisions[0])}`);
  }
  const ukBadEnumTrip = createCustomTrip(execSeed, sharedQueries, {
    itineraryName: "UK Bad Enums WASM",
    travelerName: "UK Bad Enums WASM",
    residency_status: "anything",
    legs: [{ origin: "JFK", destination: "LHR", airline: "BA", flight_no: "BA112" }],
    items: [{ item_id: "med_tramadol", bag_type: "carry_on", qty: 1, unit_value: 30.0, drug_schedule: "nonsense" }],
  });
  const ukBadEnumRep = checkItineraryCompliance(execSeed, sharedQueries, ukBadEnumTrip.itineraryId, ukBadEnumTrip.travelerId);
  const badFieldsWasm = ukBadEnumRep.decisions[0].missing_facts?.missing_fields || [];
  if (ukBadEnumRep.overall_action !== "VERIFY_OFFICIAL_PORTAL" || !badFieldsWasm.includes("invalid_residency_status") || !badFieldsWasm.includes("invalid_drug_schedule")) {
    throw new Error(`Expected unrecognized enums in WASM to trigger VERIFY_OFFICIAL_PORTAL, got ${JSON.stringify(ukBadEnumRep.decisions[0])}`);
  }
  const uk89Trip = createCustomTrip(execSeed, sharedQueries, {
    itineraryName: "UK 89d Boundary WASM",
    travelerName: "UK 89d WASM",
    residency_status: "non_uk_resident",
    legs: [{ origin: "JFK", destination: "LHR", airline: "BA", flight_no: "BA112" }],
    items: [{ item_id: "med_tramadol", bag_type: "carry_on", qty: 1, unit_value: 89.0, drug_schedule: "schedule_3" }],
  });
  const uk89Rep = checkItineraryCompliance(execSeed, sharedQueries, uk89Trip.itineraryId, uk89Trip.travelerId);
  if (uk89Rep.overall_action !== "VERIFY_OFFICIAL_PORTAL" || !uk89Rep.decisions[0].missing_facts?.missing_fields?.includes("three_month_calendar_boundary")) {
    throw new Error(`Expected 89d near-boundary in WASM to trigger VERIFY_OFFICIAL_PORTAL, got ${JSON.stringify(uk89Rep.decisions[0])}`);
  }
  const ukSched1Trip = createCustomTrip(execSeed, sharedQueries, {
    itineraryName: "UK Schedule 1 WASM",
    travelerName: "UK Sched1 WASM",
    residency_status: "non_uk_resident",
    legs: [{ origin: "JFK", destination: "LHR", airline: "BA", flight_no: "BA112" }],
    items: [{ item_id: "med_tramadol", bag_type: "carry_on", qty: 1, unit_value: 30.0, drug_schedule: "schedule_1" }],
  });
  const ukSched1Rep = checkItineraryCompliance(execSeed, sharedQueries, ukSched1Trip.itineraryId, ukSched1Trip.travelerId);
  if (
    ukSched1Rep.overall_action !== "pre_approval_required" ||
    ukSched1Rep.decisions[0].rule_id !== "uk_med_carry_schedule_1" ||
    ukSched1Rep.decisions[0].evidence_id !== "ev_uk_controlled_drugs_schedule_1"
  ) {
    throw new Error(`Expected UK Schedule 1 in WASM to select uk_med_carry_schedule_1, got ${JSON.stringify(ukSched1Rep.decisions[0])}`);
  }
  const aerosolPbTrip = createCustomTrip(execSeed, sharedQueries, {
    itineraryName: "Aerosol PB Co-Pack WASM",
    travelerName: "Aerosol PB WASM",
    legs: [{ origin: "PEK", destination: "NRT", airline: "NH", flight_no: "NH956" }],
    items: [
      { item_id: "aerosol_deodorant_150ml", bag_type: "carry_on", qty: 1, unit_value: 80.0 },
      { item_id: "pb_20000mah_65w", bag_type: "carry_on", qty: 1, unit_value: 74.0 },
    ],
  });
  const aerosolPbRep = checkItineraryCompliance(execSeed, sharedQueries, aerosolPbTrip.itineraryId, aerosolPbTrip.travelerId);
  if (aerosolPbRep.overall_action !== "VERIFY_OFFICIAL_PORTAL" || aerosolPbRep.bag_constraint_violations.length) {
    throw new Error(`Expected liquid verification without an unbacked co-pack ban, got ${aerosolPbRep.overall_action}`);
  }

  engineParityChecks = {
    before_overall: before.overall_action,
    after_overall: after.overall_action,
    split_child_id: splitRes.child_packed_unit_id,
    unverified_rule_id: unverifiedRes.created_rule_id,
    verified_rule_id: verifiedRes.created_rule_id,
    sub_units_count: subUnits.length,
    sq_exception_applied: hasSqException,
    custom_trip_overall: customComp.overall_action,
    decisive_edges_count: before.decisive_edges.length,
    refusal_portals_count: unresolvedItem.official_portals.length,
    whatif_unverified_applied: hasUnverifiedInWhatIf,
    autofix_wasm_steps: fixApplied.steps.length,
    drop_packed_unit_ok: true,
  };
}

const seedSummary = {
  nodes,
  relationships: rels,
  preset_rows: {
    itinerary_topology: preset1.rows.length,
    rule_tiers: preset2.rows.length,
    items_and_components: preset3.rows.length,
    fulltext_search_drone: preset4.rows.length,
  },
  shared_queries_wasm_ok: sharedQueryChecks,
  engine_parity_ok: engineParityChecks,
};
seedDb.free();

// --- Part 3: Preloaded Demo Cartridge Hydration (store/packsafe.rl) ---
const demoCypherPath = path.join(__dirname, "seed/packsafe.demo.cypher");
if (!fs.existsSync(demoCypherPath)) {
  throw new Error(`Missing WASM demo seed at ${demoCypherPath}. Run 'make wasm-seed' first.`);
}
const demoDb = new RelateDb();
const demoScript = fs.readFileSync(demoCypherPath, "utf8");
for (const raw of demoDb.executeScript(demoScript, null)) {
  const e = JSON.parse(raw);
  if (e.error) throw new Error(`Demo seed error: ${e.error}`);
}
const demoNodes = runOn(demoDb, "MATCH (n) RETURN count(n) AS cnt").rows[0].cnt;
const demoRels = runOn(demoDb, "MATCH ()-[r]->() RETURN count(r) AS cnt").rows[0].cnt;
const demoItins = runOn(demoDb, "MATCH (i:Itinerary) RETURN i.id AS id").rows;
const demoSplits = runOn(demoDb, "MATCH ()-[r:SUB_UNIT_OF]->() RETURN count(r) AS cnt").rows[0].cnt;
const demoLearned = runOn(
  demoDb,
  "MATCH (r:RuleTier {source: 'agent_learned'}) RETURN count(r) AS cnt"
).rows[0].cnt;
const demoLiquidCandidates = runOn(demoDb, "MATCH (r:RuleTier)-[:APPLIES_TO]->(:RegCategory {code:'liquid_aerosol_gel'}), (r)-[:BACKED_BY]->(e:Evidence) WHERE r.id <> 'lhr_t235_shampoo_carry_2l' AND r.id <> 'us_tsa_shampoo_carry_gt100' AND r.id <> 'ca_catsa_shampoo_carry_gt100' RETURN r.verified AS verified, e.provenance_tier AS tier, e.effective_date AS effective_date").rows;
if (demoLiquidCandidates.length !== 62 || demoLiquidCandidates.some((r) => r.verified !== false || r.tier !== "candidate_submission" || r.effective_date !== "Unknown")) {
  throw new Error("The browser demo exposes a liquid candidate as a verified rule.");
}
if (demoItins.length < 1 || demoSplits < 1 || demoLearned < 2) {
  throw new Error(
    `Preloaded demo cartridge incomplete: itins=${demoItins.length}, splits=${demoSplits}, learned=${demoLearned}`
  );
}
demoDb.free();

const wasmVersionLine = JSON.parse(
  fs.readFileSync(path.join(__dirname, "vendor/relate-wasm/package.json"), "utf-8")
).version;
console.log(
  JSON.stringify(
    {
      wasm_version: wasmVersionLine,
      t0_1_ok: true,
      "2_multi_label_nodes": r2.rows.length,
      "3_optional_match_coalesce": r3.rows[0].remaining_qty,
      "4_intervals": r4a.rows.map((x) => x.id),
      "4_null_sum": r4b.rows,
      "5_fulltext_index": r5.rows[0].id,
      "6_parameterized_writes": r6.rows[0],
      seed_parity: seedSummary,
      demo_cartridge: {
        nodes: demoNodes,
        relationships: demoRels,
        itineraries: demoItins.map((x) => x.id),
        sub_units: demoSplits,
        learned_rules: demoLearned,
      },
    },
    null,
    2
  )
);
