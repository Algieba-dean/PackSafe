import { checkItineraryCompliance, createCustomTrip } from "./engine.js";

function runNamed(execCypher, queries, name, params) {
  if (!queries[name]) throw new Error(`Missing query ${name}.`);
  return execCypher(queries[name], params).rows || [];
}

function rulePath(execCypher, queries, { airline, airport, ruleId, domain }) {
  const geography = domain === "geography";
  const rows = runNamed(
    execCypher, queries,
    geography ? "route_diff_geography_rule_path" : "route_diff_aviation_rule_path",
    { code: geography ? airport : airline, rule_id: ruleId }
  );
  const path = rows[0]?.p;
  if (!Array.isArray(path)) return null;
  return {
    nodes: path.filter((part) => part.kind === "node"),
    relationships: path.filter((part) => part.kind === "relationship"),
  };
}

function checkpointDifferences(results) {
  const grouped = results.map(({ report }) => {
    const result = new Map();
    function add(key, observation) {
      const encoded = JSON.stringify(key);
      if (!result.has(encoded)) result.set(encoded, []);
      result.get(encoded).push(observation);
    }
    for (const d of report.decisions) {
      add(["checkpoint", d.leg_order ?? null, d.airport ?? null, d.checkpoint_type ?? null,
        d.placement ?? null, d.item_id ?? null, d.component_id ?? null, d.reg_category ?? null],
      { action: d.action, rule_id: d.rule_id ?? null, graph_path: d.graph_path ?? null, missing_facts: d.missing_facts ?? null });
    }
    for (const v of report.aggregation_violations) {
      add(["aggregate", v.group_key?.[0] ?? null, null, v.agg_scope ?? null, v.placement ?? null, null, null, v.reg_category ?? null],
        { action: v.action, rule_id: v.rule_id ?? null, graph_path: v.graph_path ?? null, total_qty: v.total_qty ?? null });
    }
    return result;
  });
  const keys = [...new Set(grouped.flatMap((group) => [...group.keys()]))].sort();
  const differences = [];
  for (const encoded of keys) {
    const observations = grouped.map((group) => group.get(encoded) || []);
    const signatures = observations.map((entries) =>
      JSON.stringify(entries.map((entry) => [String(entry.action), String(entry.rule_id)]).sort())
    );
    if (signatures.some((signature) => signature !== signatures[0])) {
      const [kind, legOrder, airport, checkpointType, placement, itemId, componentId, category] = JSON.parse(encoded);
      differences.push({
        kind, leg_order: legOrder, airport, checkpoint_type: checkpointType, placement,
        item_id: itemId, component_id: componentId, reg_category: category,
        routes: results.map((result, index) => ({ name: result.name, observations: observations[index] })),
      });
    }
  }
  return differences;
}

/**
 * Compare a supplied baggage specification across routes, rolling back every trip.
 * This never commits or modifies the currently displayed trip.
 */
export function compareRoutes(execCypher, queries, {
  traveler, bags, items, routes, trip_date: tripDate = null, existing_traveler_id: existingTravelerId = null,
  _allow_single: allowSingle = false,
}) {
  const db = execCypher.db;
  if (!db || typeof db.begin !== "function" || typeof db.rollback !== "function") {
    throw new Error("Route comparison requires a transactional Relate database.");
  }
  if (!Array.isArray(routes) || routes.length === 0 || (routes.length < 2 && !allowSingle)) throw new Error("Route comparison requires at least two routes.");
  if (!Array.isArray(bags) || !Array.isArray(items)) throw new Error("Bags and items must be arrays.");
  if (existingTravelerId) {
    if (bags.length || items.length) throw new Error("Use existing traveler baggage or a supplied baggage specification, not both.");
    if (!execCypher("MATCH (t:Traveler {id:$id}) RETURN t.id AS id", { id: existingTravelerId }).rows.length) {
      throw new Error(`Unknown traveler ${existingTravelerId}.`);
    }
  }
  const ids = bags.map((bag) => String(bag.id));
  if (new Set(ids).size !== ids.length) throw new Error("Bag IDs must be unique.");
  for (const bag of bags) {
    if (!["carry_on", "checked"].includes(bag.bag_type)) throw new Error(`Invalid bag type ${bag.bag_type}.`);
  }
  for (const item of items) {
    if (!ids.includes(String(item.bag_id))) throw new Error(`Unknown bag_id ${item.bag_id}.`);
    const qty = item.qty ?? 1;
    if (typeof qty !== "number" || !Number.isInteger(qty) || qty < 1) {
      throw new Error("Item quantity must be a positive integer.");
    }
    if (item.unit_value != null && (typeof item.unit_value === "boolean" || !Number.isFinite(Number(item.unit_value)) || Number(item.unit_value) < 0)) {
      throw new Error("Item unit_value must be a finite non-negative number.");
    }
    if (item.battery_state != null && !["installed", "spare", "detached", "unknown"].includes(item.battery_state)) {
      throw new Error("battery_state must be installed, spare, detached, unknown, or null.");
    }
  }

  const results = [];
  for (const [index, route] of routes.entries()) {
    const orderedLegs = [...(route.legs || [])].sort((a, b) => Number(a.leg_order) - Number(b.leg_order));
    if (!orderedLegs.length || orderedLegs.some((leg, legIndex) => Number(leg.leg_order) !== legIndex + 1)) {
      throw new Error("Route leg_order must be sequential from 1 without gaps or duplicates.");
    }
    db.begin();
    try {
      const trip = createCustomTrip(execCypher, queries, {
        itineraryName: route.name || `Route ${index + 1}`,
        travelerName: traveler.name || "Traveler",
        legs: orderedLegs,
        transits: route.transits || [],
        residency_status: traveler.residency_status ?? null,
        prescription_origin: traveler.prescription_origin ?? null,
      });
      // These empty bags were created by createCustomTrip within this transaction.
      execCypher("MATCH (b:TravelerBag) WHERE b.id IN $ids DETACH DELETE b", { ids: [trip.carryBagId, trip.checkedBagId] });
      const bagMap = new Map();
      for (const [bagIndex, bag] of bags.entries()) {
        const bagId = `${trip.travelerId}_route_bag_${bagIndex}`;
        bagMap.set(String(bag.id), bagId);
        runNamed(execCypher, queries, "create_bag", { traveler_id: trip.travelerId, bag_id: bagId, bag_type: bag.bag_type });
      }
      for (const [itemIndex, item] of items.entries()) {
        const bagId = bagMap.get(String(item.bag_id));
        const quantity = item.qty ?? 1;
        if (item.unresolved_query || !item.item_id) {
          if (item.battery_state != null) throw new Error("battery_state cannot be applied to an unresolved item.");
          runNamed(execCypher, queries, "create_packed_unit_unresolved", {
            bag_id: bagId, packed_unit_id: `${trip.travelerId}_route_item_${itemIndex}`,
            qty: quantity, unit_value: item.unit_value ?? null,
            unresolved_query: String(item.unresolved_query || item.item_query || "unknown"),
          });
          continue;
        }
        const components = runNamed(execCypher, queries, "get_item_components", { item_id: String(item.item_id) });
        if (components.length && item.battery_state != null) {
          throw new Error("battery_state applies to a directly packed item, not a device with components; use Split-Pack.");
        }
        const removable = components.some((component) => Boolean(component.removable));
        const capacityRaw = item.liquid_capacity_ml ?? item.container_capacity_ml ?? null;
        if (capacityRaw != null && (typeof capacityRaw === "boolean" || !Number.isFinite(Number(capacityRaw)) || Number(capacityRaw) <= 0)) {
          throw new Error("liquid_capacity_ml must be a positive finite number.");
        }
        for (let unit = 0; unit < (removable ? quantity : 1); unit += 1) {
          const unitId = `${trip.travelerId}_route_item_${itemIndex}_${unit}`;
          const rows = runNamed(execCypher, queries, "create_packed_unit_item", {
            bag_id: bagId, item_id: String(item.item_id), packed_unit_id: unitId,
            qty: removable ? 1 : quantity, unit_value: removable ? null : item.unit_value ?? null,
            drug_schedule: item.drug_schedule ?? null, prescription_origin: item.prescription_origin ?? null,
            supply_start_date: item.supply_start_date ?? null, supply_end_date: item.supply_end_date ?? null,
            substance_class: item.substance_class ?? null,
          });
          if (!rows.length) throw new Error(`Unknown catalog item ${item.item_id}.`);
          execCypher(
            "MATCH (u:PackedUnit {id:$id}) SET u.liquid_profile=$profile, u.liquid_container_type=$container, u.liquid_capacity_ml=$capacity, u.battery_state=$battery_state",
            { id: unitId, profile: item.liquid_profile ?? null, container: item.liquid_container_type ?? null,
              capacity: capacityRaw == null ? null : Number(capacityRaw), battery_state: item.battery_state ?? null }
          );
        }
      }
      const report = checkItineraryCompliance(execCypher, queries, trip.itineraryId, existingTravelerId || trip.travelerId, { tripDate });
      for (const d of report.decisions) {
        if (d.rule_id && d.airline && d.airport) {
          d.graph_path = rulePath(execCypher, queries, {
            airline: d.airline, airport: d.airport, ruleId: d.rule_id, domain: d.domain,
          });
        }
      }
      for (const violation of report.aggregation_violations) {
        const leg = orderedLegs.find((candidate) => Number(candidate.leg_order) === Number(violation.group_key?.[0]));
        if (leg && violation.rule_id) {
          violation.graph_path = rulePath(execCypher, queries, {
            airline: leg.airline, airport: leg.origin, ruleId: violation.rule_id, domain: "aviation",
          });
        }
      }
      results.push({ name: route.name || `Route ${index + 1}`, report });
    } finally {
      db.rollback();
    }
  }
  return {
    routes: results,
    overall_actions_differ: new Set(results.map((result) => result.report.overall_action)).size > 1,
    checkpoint_differences: checkpointDifferences(results),
    note: "Temporary trip identifiers are rolled back. An empty observation means no matching checkpoint outcome, not clearance. Verification is not clearance; a missing path means no selected source-backed rule was found.",
  };
}
