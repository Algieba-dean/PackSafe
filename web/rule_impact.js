import { checkItineraryCompliance } from "./engine.js";

function runNamed(execCypher, queries, name, params) {
  if (!queries[name]) throw new Error(`Missing query ${name}.`);
  return execCypher(queries[name], params).rows || [];
}

function validDate(value) {
  if (typeof value !== "string" || !/^\d{4}-\d{2}-\d{2}$/.test(value) || value.startsWith("0000")) return false;
  const parsed = new Date(`${value}T00:00:00Z`);
  return Number.isFinite(parsed.getTime()) && parsed.toISOString().slice(0, 10) === value;
}

/** Compare saved trips around a directly sourced airline rule's stated start, without writing. */
export function ruleDateImpact(execCypher, queries, {
  rule_id: ruleId, before_date: beforeDate, after_date: afterDate, max_candidates: maxCandidates = 50,
}) {
  if (!validDate(beforeDate) || !validDate(afterDate)) throw new Error("Dates must be valid YYYY-MM-DD values.");
  if (beforeDate >= afterDate) throw new Error("before_date must precede after_date.");
  if (!Number.isInteger(maxCandidates) || maxCandidates < 1 || maxCandidates > 200) {
    throw new Error("max_candidates must be an integer between 1 and 200.");
  }
  const rows = runNamed(execCypher, queries, "rule_impact_rule", { rule_id: ruleId });
  if (rows.length !== 1) throw new Error("Rule must have exactly one direct airline and one evidence record.");
  const rule = rows[0];
  if (!rule.verified || !["security_airside", "all"].includes(rule.scope) ||
      rule.provenance_tier !== "primary_excerpt" || rule.verification_status !== "verbatim_verified" ||
      rule.date_basis !== "stated_effective" || !rule.exact_quote || !rule.source_url) {
    throw new Error("Rule must have verified direct airline evidence with a stated effective date.");
  }
  const effective = rule.effective_from || rule.effective_date;
  if (!validDate(effective)) throw new Error("effective_date must be a valid YYYY-MM-DD date.");
  if (effective !== rule.effective_date) throw new Error("Rule and evidence effective dates must agree.");
  if (!(beforeDate < effective && effective <= afterDate)) {
    throw new Error("The dates must straddle the rule's stated effective date.");
  }
  const candidates = runNamed(execCypher, queries, "rule_impact_candidates", {
    rule_id: ruleId, limit: maxCandidates + 1,
  });
  const truncated = candidates.length > maxCandidates;
  const impacts = [];
  for (const candidate of candidates.slice(0, maxCandidates)) {
    const { itinerary_id: itineraryId, traveler_id: travelerId } = candidate;
    const before = checkItineraryCompliance(execCypher, queries, itineraryId, travelerId, { tripDate: beforeDate });
    const after = checkItineraryCompliance(execCypher, queries, itineraryId, travelerId, { tripDate: afterDate });
    const beforeById = new Map(before.decisions.map((d) => [d.decision_id, d]));
    const observations = [];
    for (const decision of after.decisions) {
      if (decision.rule_id !== ruleId) continue;
      const prior = beforeById.get(decision.decision_id);
      observations.push({
        kind: "checkpoint", checkpoint_id: decision.checkpoint_id, packed_unit_id: decision.packed_unit_id,
        item_id: decision.item_id ?? null, leg_order: decision.leg_order ?? null, airport: decision.airport ?? null,
        checkpoint_type: decision.checkpoint_type ?? null,
        placement: decision.placement ?? null, before_action: prior?.action ?? null,
        before_rule_id: prior?.rule_id ?? null, after_action: decision.action, after_rule_id: ruleId,
      });
    }
    for (const violation of after.aggregation_violations) {
      if (violation.rule_id !== ruleId) continue;
      observations.push({
        kind: "aggregate", leg_order: violation.group_key?.[0] ?? null,
        placement: violation.placement ?? null, after_action: violation.action,
        after_rule_id: ruleId, total_qty: violation.total_qty ?? null,
      });
    }
    if (!observations.length) continue;
    const paths = runNamed(execCypher, queries, "rule_impact_paths", {
      rule_id: ruleId, itinerary_id: itineraryId, traveler_id: travelerId,
    });
    impacts.push({
      itinerary_id: itineraryId, itinerary_name: candidate.itinerary_name,
      traveler_id: travelerId, traveler_name: candidate.traveler_name,
      before_overall: before.overall_action, after_overall: after.overall_action,
      overall_changed: before.overall_action !== after.overall_action, rule_observations: observations,
      candidate_paths: paths.map((row) => ({
        leg_order: row.leg_order,
        graph_path: {
          nodes: row.p.filter((part) => part.kind === "node"),
          relationships: row.p.filter((part) => part.kind === "relationship"),
        },
      })),
    });
  }
  return {
    rule_id: ruleId, airline: rule.airline, effective_date: effective,
    evidence: { id: rule.evidence_id, source_url: rule.source_url, exact_quote: rule.exact_quote },
    before_date: beforeDate, after_date: afterDate,
    evaluated_candidates: Math.min(candidates.length, maxCandidates), truncated, impacts,
    note: "Read-only comparison of two dates for saved trips using this airline. " +
      "Only trips where the rule is selected after its start are listed. " +
      "Other date-sensitive rules may also change the overall outcome; " +
      "verification before the start is not proof of prior permission. " +
      "The supplied dates are scenarios, not stored travel dates. " +
      "This is not a complete policy-version history or travel clearance.",
  };
}
