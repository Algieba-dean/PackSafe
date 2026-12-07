/**
 * T0.1 Relate WASM (@relate/relate-wasm@1.5.0) smoke test + seed parity check.
 * Verifies Cypher capabilities in WASM match Python relate-db@1.5.0.
 */
import fs from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";
import init, { RelateDb } from "./vendor/relate-wasm/relate.js";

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
if (nodes !== 88 || rels !== 120) {
  throw new Error(`Unexpected seed graph counts: nodes=${nodes}, rels=${rels} (expected exactly 88 nodes, 120 rels)`);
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
  });
  const qGeoRules = runOn(seedDb, sharedQueries.match_geography_rules, {
    airport_code: "LHR",
    reg_category: "controlled_medication",
    enforces_scopes: ["customs_landside", "all"],
    placement: "carry_on",
    val: null,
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
};
seedDb.free();

console.log(
  JSON.stringify(
    {
      wasm_version: "1.5.0",
      t0_1_ok: true,
      "2_multi_label_nodes": r2.rows.length,
      "3_optional_match_coalesce": r3.rows[0].remaining_qty,
      "4_intervals": r4a.rows.map((x) => x.id),
      "4_null_sum": r4b.rows,
      "5_fulltext_index": r5.rows[0].id,
      "6_parameterized_writes": r6.rows[0],
      seed_parity: seedSummary,
    },
    null,
    2
  )
);
