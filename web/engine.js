/**
 * PackSafe Browser WASM Reasoning & Write-Transaction Engine.
 *
 * Parity implementation of src/engine/engine.py for @relate/relate-wasm@1.6.0,
 * consuming the single-source-of-truth Cypher queries from /src/engine/queries.json.
 */

export const PLACEMENT_VALUES = ["carry_on", "checked"];
export const AGG_SCOPE_VALUES = [
  "per_leg_bag",
  "per_leg_person",
  "per_customs_entry",
  "per_trip",
];
export const ENFORCES_SCOPE_VALUES = ["security_airside", "customs_landside", "all"];
export const SPLIT_PACK_MODES = ["split", "move"];
export const RULE_ACTION_VALUES = [
  "allow",
  "documentation_required",
  "airline_approval",
  "pre_approval_required",
  "ban",
];

export const ACTION_ALLOW = "allow";
export const ACTION_DOCUMENTATION_REQUIRED = "documentation_required";
export const ACTION_AIRLINE_APPROVAL = "airline_approval";
export const ACTION_PRE_APPROVAL_REQUIRED = "pre_approval_required";
export const ACTION_BAN = "ban";
export const ACTION_VERIFY_OFFICIAL_PORTAL = "VERIFY_OFFICIAL_PORTAL";
export const ACTION_ADVISORY = "ADVISORY";
export const AGENT_LEARNED_SOURCE = "agent_learned";
export const OVERRIDE_MODE_EXCEPTION = "exception";
export const VALID_UK_RESIDENCY_STATUSES = new Set(["uk_resident", "non_uk_resident"]);
export const VALID_UK_DRUG_SCHEDULES = new Set([
  "schedule_1",
  "schedule_2",
  "schedule_3",
  "schedule_4",
  "schedule_5",
  "schedule_2_to_4",
]);
export const VALID_PRESCRIPTION_ORIGINS = new Set(["uk_prescriber", "foreign_prescriber"]);

function addThreeCalendarMonths(isoStart) {
  const m = /^(\d{4})-(\d{2})-(\d{2})$/.exec(String(isoStart || "").trim());
  if (!m) return null;
  const y0 = Number(m[1]);
  const mo0 = Number(m[2]);
  const d0 = Number(m[3]);
  const dtTest = new Date(Date.UTC(y0, mo0 - 1, d0));
  if (dtTest.getUTCFullYear() !== y0 || dtTest.getUTCMonth() !== mo0 - 1 || dtTest.getUTCDate() !== d0) {
    return null;
  }
  const monthZero = mo0 - 1 + 3;
  const y1 = y0 + Math.floor(monthZero / 12);
  const mo1 = (monthZero % 12) + 1;
  const maxDay = new Date(Date.UTC(y1, mo1, 0)).getUTCDate();
  return new Date(Date.UTC(y1, mo1 - 1, Math.min(d0, maxDay)));
}

function parseIsoDateUtc(isoStr) {
  const m = /^(\d{4})-(\d{2})-(\d{2})$/.exec(String(isoStr || "").trim());
  if (!m) return null;
  const y = Number(m[1]);
  const mo = Number(m[2]);
  const d = Number(m[3]);
  const dt = new Date(Date.UTC(y, mo - 1, d));
  if (dt.getUTCFullYear() !== y || dt.getUTCMonth() !== mo - 1 || dt.getUTCDate() !== d) {
    return null;
  }
  return dt;
}

function checkUkControlledMedFacts(exp) {
  const missingFields = [];
  const missingReasons = [];

  const rawSched = exp.drug_schedule;
  const sched = rawSched !== null && rawSched !== undefined ? String(rawSched).trim().toLowerCase() : "";
  if (!sched) {
    missingFields.push("drug_schedule");
    missingReasons.push("missing_drug_schedule");
  } else if (!VALID_UK_DRUG_SCHEDULES.has(sched)) {
    missingFields.push("invalid_drug_schedule");
    missingReasons.push(`Unrecognized drug_schedule '${rawSched}'.`);
  }

  const rawRes = exp.residency_status;
  const residency = rawRes !== null && rawRes !== undefined ? String(rawRes).trim().toLowerCase() : "";
  if (!residency) {
    missingFields.push("residency_status");
    missingReasons.push("missing_residency_status");
  } else if (!VALID_UK_RESIDENCY_STATUSES.has(residency)) {
    missingFields.push("invalid_residency_status");
    missingReasons.push(`Unrecognized residency_status '${rawRes}'.`);
  }

  const rawRx = exp.prescription_origin;
  const rxOrigin = rawRx !== null && rawRx !== undefined ? String(rawRx).trim().toLowerCase() : "";
  if (rawRx !== null && rawRx !== undefined && rxOrigin && !VALID_PRESCRIPTION_ORIGINS.has(rxOrigin)) {
    missingFields.push("invalid_prescription_origin");
    missingReasons.push(`Unrecognized prescription_origin '${rawRx}'.`);
  }

  if (residency === "uk_resident") {
    if (!rxOrigin) {
      missingFields.push("prescription_origin");
      missingReasons.push("UK residents must specify prescription_origin (uk_prescriber vs foreign_prescriber).");
    } else if (rxOrigin === "foreign_prescriber") {
      missingFields.push("dflu_contact_required_for_uk_resident_foreign_rx");
      missingReasons.push(
        "GOV.UK: UK residents returning with controlled drugs prescribed outside the UK must contact Home Office DFLU before travel."
      );
    }
  }

  const sStart = exp.supply_start_date;
  const sEnd = exp.supply_end_date;
  const uval = exp.unit_value;
  if (uval !== null && uval !== undefined) {
    const uvalNum = Number(uval);
    if (!Number.isFinite(uvalNum) || uvalNum < 0) {
      missingFields.push("invalid_supply_days");
      missingReasons.push(`Supply duration must be a finite non-negative number; got ${uval}.`);
    }
  }
  if (sStart && sEnd) {
    const dStart = parseIsoDateUtc(sStart);
    const dEnd = parseIsoDateUtc(sEnd);
    const dLimit = addThreeCalendarMonths(sStart);
    if (!dStart || !dEnd || !dLimit) {
      missingFields.push("invalid_supply_dates");
      missingReasons.push("Invalid ISO date in supply_start_date / supply_end_date.");
    } else if (dEnd.getTime() < dStart.getTime()) {
      missingFields.push("invalid_supply_dates");
      missingReasons.push("supply_end_date cannot precede supply_start_date.");
    } else {
      const deltaDays = Math.round((dEnd.getTime() - dStart.getTime()) / 86400000);
      if (uval !== null && uval !== undefined && Number.isFinite(Number(uval)) && Number(uval) >= 0) {
        const uvalNum = Number(uval);
        if (Math.abs(uvalNum - deltaDays) > 2 && Math.abs(uvalNum - (deltaDays + 1)) > 2) {
          missingFields.push("conflicting_supply_days_and_dates");
          missingReasons.push(
            `Provided supply_days (${uval}) conflicts with supply_start_date..supply_end_date span (${deltaDays} days).`
          );
        }
      }
      if (dEnd.getTime() >= dLimit.getTime()) {
        missingFields.push("three_month_calendar_limit_reached_or_exceeded");
        missingReasons.push(
          `Supply dates (${sStart} to ${sEnd}) reach or exceed 3 calendar months; Home Office DFLU / exceptional-circumstances verification required.`
        );
        if (!rxOrigin && !missingFields.includes("prescription_origin")) {
          missingFields.push("prescription_origin");
          missingReasons.push("missing_prescription_origin");
        }
      }
    }
  } else if (sStart || sEnd) {
    missingFields.push("supply_start_and_end_dates");
    missingReasons.push("Both supply_start_date and supply_end_date are required when specifying travel supply dates.");
  } else if (uval === null || uval === undefined) {
    missingFields.push("supply_days");
    missingReasons.push("missing_supply_days");
  } else {
    const days = Number(uval);
    if (days >= 88.0 && days <= 92.0) {
      missingFields.push("three_month_calendar_boundary");
      missingReasons.push(
        "Supply of 88-92 days sits in the 3-calendar-month boundary (89-92 days depending on months); provide supply_start_date and supply_end_date or verify with Home Office DFLU."
      );
    } else if (days > 92.0) {
      missingFields.push("home_office_licence_and_exceptional_circumstances");
      missingReasons.push(
        "Supplies of 3 months or more (>92 days) require Home Office DFLU / exceptional-circumstances verification depending on drug schedule, residency, and prescription origin."
      );
      if (!rxOrigin && !missingFields.includes("prescription_origin")) {
        missingFields.push("prescription_origin");
        missingReasons.push("missing_prescription_origin");
      }
    }
  }

  return { missingFields, missingReasons };
}

export const ACTION_SEVERITY = {
  [ACTION_ALLOW]: 1,
  [ACTION_DOCUMENTATION_REQUIRED]: 2,
  [ACTION_AIRLINE_APPROVAL]: 3,
  [ACTION_PRE_APPROVAL_REQUIRED]: 4,
  [ACTION_BAN]: 5,
  [ACTION_VERIFY_OFFICIAL_PORTAL]: 6,
};

export const OVERALL_ACTION_RANK = {
  [ACTION_ALLOW]: 1,
  [ACTION_DOCUMENTATION_REQUIRED]: 2,
  [ACTION_AIRLINE_APPROVAL]: 3,
  [ACTION_PRE_APPROVAL_REQUIRED]: 4,
  [ACTION_VERIFY_OFFICIAL_PORTAL]: 5,
  [ACTION_BAN]: 6,
};

function newId(prefix) {
  const hex = Math.random().toString(16).slice(2, 12).padEnd(10, "0");
  return `${prefix}_${hex}`;
}

function maxAction(actions) {
  if (!actions || actions.length === 0) return ACTION_ALLOW;
  let best = actions[0];
  let bestScore = OVERALL_ACTION_RANK[best] ?? 0;
  for (const a of actions) {
    const score = OVERALL_ACTION_RANK[a] ?? 0;
    if (score > bestScore) {
      best = a;
      bestScore = score;
    }
  }
  return best;
}

function runNamed(execCypher, queries, name, params = {}) {
  const cypher = queries[name];
  if (!cypher) {
    throw new Error(`Unknown query '${name}' in queries.json.`);
  }
  return execCypher(cypher, params).rows || [];
}

/**
 * Inspect active itineraries, travelers, bags, and packed unit counts in the store.
 */
export function inspectSessionState(execCypher) {
  const itineraries = execCypher(
    "MATCH (it:Itinerary) RETURN it.id AS id, it.name AS name ORDER BY it.id"
  ).rows;
  const travelers = execCypher(
    "MATCH (t:Traveler) RETURN t.id AS id, t.name AS name ORDER BY t.id"
  ).rows;
  const unitCountRows = execCypher("MATCH (u:PackedUnit) RETURN count(u) AS cnt").rows;
  const unitCount = Number(unitCountRows[0]?.cnt ?? 0);

  return {
    itineraries,
    travelers,
    unitCount,
    hasActiveTrip: itineraries.length > 0 && travelers.length > 0,
  };
}

/**
 * List traveler bags and packed units (including attached component remaining_qty).
 */
export function getTravelerInventory(execCypher, queries, travelerId) {
  const bags = execCypher(
    `MATCH (t:Traveler {id: $traveler_id})-[:OWNS]->(b:TravelerBag)
     RETURN b.id AS bag_id, b.bag_type AS bag_type
     ORDER BY b.bag_type, b.id`,
    { traveler_id: travelerId }
  ).rows;

  const units = execCypher(
    `MATCH (t:Traveler {id: $traveler_id})-[:OWNS]->(b:TravelerBag)-[:HOLDS]->(u:PackedUnit)
     OPTIONAL MATCH (u)-[:INSTANCE_OF]->(target)
     OPTIONAL MATCH (u)-[:SUB_UNIT_OF]->(parent:PackedUnit)
     RETURN u.id AS packed_unit_id,
            b.id AS bag_id,
            b.bag_type AS bag_type,
            u.qty AS qty,
            u.unit_value AS unit_value,
            u.liquid_capacity_ml AS liquid_capacity_ml,
            u.liquid_profile AS liquid_profile,
            u.liquid_container_type AS liquid_container_type,
            u.substance_class AS substance_class,
            u.drug_schedule AS drug_schedule,
            u.unresolved_query AS unresolved_query,
            target.id AS target_id,
            target.name AS target_name,
            labels(target) AS target_labels,
            parent.id AS parent_unit_id
     ORDER BY b.bag_type, u.id`,
    { traveler_id: travelerId }
  ).rows;

  const compRows = execCypher(
    `MATCH (t:Traveler {id: $traveler_id})-[:OWNS]->(:TravelerBag)-[:HOLDS]->(u:PackedUnit)-[:INSTANCE_OF]->(i:Item)-[rel:CONTAINS_COMPONENT]->(c:Component)
     OPTIONAL MATCH (u)<-[:SUB_UNIT_OF]-(child:PackedUnit)-[:INSTANCE_OF]->(c)
     RETURN u.id AS packed_unit_id,
            c.id AS component_id,
            c.name AS component_name,
            c.unit_type AS unit_type,
            rel.removable AS removable,
            rel.qty AS base_qty,
            rel.unit_value AS unit_value,
            rel.qty - COALESCE(SUM(child.qty), 0) AS remaining_qty
     ORDER BY u.id, c.id`,
    { traveler_id: travelerId }
  ).rows;

  const compsByUnit = new Map();
  for (const c of compRows) {
    if (!compsByUnit.has(c.packed_unit_id)) {
      compsByUnit.set(c.packed_unit_id, []);
    }
    compsByUnit.get(c.packed_unit_id).push({
      component_id: c.component_id,
      component_name: c.component_name,
      unit_type: c.unit_type,
      removable: Boolean(c.removable),
      base_qty: Number(c.base_qty),
      unit_value: c.unit_value,
      remaining_qty: Number(c.remaining_qty),
    });
  }

  return {
    bags,
    units: units.map((u) => ({
      ...u,
      qty: Number(u.qty),
      components: compsByUnit.get(u.packed_unit_id) || [],
    })),
  };
}

const AUTHORITATIVE_TIERS = new Set(["primary_excerpt", "verified_exception"]);
const NON_AUTHORITATIVE_TIERS = new Set(["baseline_template", "candidate_submission"]);
const AIRSIDE_ONLY_CATEGORIES = new Set(["lithium_battery", "li_battery", "liquid_aerosol_gel", "liquid_aerosol", "liquid"]);
const CUSTOMS_ONLY_CATEGORIES = new Set(["controlled_medication", "controlled_med"]);

function isAuthoritativeRuleRow(row, includeUnverified = false) {
  const tier = row.provenance_tier;
  if (tier === "baseline_template") return false;
  if (row._aviation_inherited && !includeUnverified) return false;
  if (row.verified && row.evidence_id && typeof tier === "string" && AUTHORITATIVE_TIERS.has(tier)) {
    return true;
  }
  return Boolean(includeUnverified);
}

function temporalVerification(row, tripDate) {
  const effective = String(row.effective_from || row.effective_date || "").trim();
  if (!tripDate && /^\d{4}-\d{2}-\d{2}$/.test(effective.slice(0, 10)) &&
      effective.slice(0, 10) > new Date().toISOString().slice(0, 10)) {
    return ["trip_date", `This rule takes effect on ${effective.slice(0, 10)}; supply the trip date to establish applicability.`];
  }
  if (["", "Unknown", "None"].includes(effective)) {
    const checked = String(row.last_checked_at || "").trim().slice(0, 10);
    if (!/^\d{4}-\d{2}-\d{2}$/.test(checked)) {
      return ["snapshot_checked_at", "The rule has no known effective date or verified snapshot date."];
    }
    if (tripDate && String(tripDate).slice(0, 10) < checked) {
      return ["temporal_scope_unknown", `The policy snapshot checked on ${checked} cannot establish applicability on ${String(tripDate).slice(0, 10)}.`];
    }
  }
  return null;
}

function isCategoryApplicableToScopes(regCategory, cpScopes) {
  const cat = String(regCategory || "").trim().toLowerCase();
  if (cpScopes.includes("security_airside") && !CUSTOMS_ONLY_CATEGORIES.has(cat)) {
    return true;
  }
  if (cpScopes.includes("customs_landside") && !AIRSIDE_ONLY_CATEGORIES.has(cat)) {
    return true;
  }
  if (
    cpScopes.includes("all") &&
    !cpScopes.includes("security_airside") &&
    !cpScopes.includes("customs_landside")
  ) {
    return true;
  }
  return false;
}

function ruleRankTuple(row) {
  return [
    Number(row.depth ?? 99),
    row.override_mode === "exception" ? 0 : 1,
    row.drug_schedule ? 0 : 1,
    row.is_catch_all ? 1 : 0,
  ];
}

function compareRankTuples(a, b) {
  for (let i = 0; i < 4; i += 1) {
    if (a[i] !== b[i]) return a[i] - b[i];
  }
  return 0;
}

function pickDomainWinner(rows, includeUnverified = false) {
  const advisories = [];
  const verifiedRows = [];

  for (const row of rows) {
    if (isAuthoritativeRuleRow(row, includeUnverified)) {
      verifiedRows.push(row);
    } else {
      const tier = row.provenance_tier ?? null;
      const advisoryKind =
        row._aviation_inherited
          ? "carrier_adoption_unverified"
          : tier === "baseline_template"
          ? "template_lead"
          : tier === "candidate_submission"
            ? "candidate_pending"
            : "unverified_advisory";
      advisories.push({
        action: ACTION_ADVISORY,
        advisory_kind: advisoryKind,
        rule_id: row.rule_id,
        jurisdiction_code: row.jurisdiction_code,
        source: row.source,
        notes: row.notes,
        evidence: row.evidence_id
          ? {
              evidence_id: row.evidence_id,
              source_url: row.source_url,
              quote: row.quote,
              effective_date: row.effective_date ?? null,
              provenance_tier: tier,
            }
          : null,
      });
    }
  }

  if (verifiedRows.length === 0) {
    return { winner: null, advisories, conflicts: [] };
  }

  let bestRank = ruleRankTuple(verifiedRows[0]);
  for (let i = 1; i < verifiedRows.length; i += 1) {
    const r = ruleRankTuple(verifiedRows[i]);
    if (compareRankTuples(r, bestRank) < 0) bestRank = r;
  }
  const topRows = verifiedRows.filter((r) => compareRankTuples(ruleRankTuple(r), bestRank) === 0);
  const distinctActions = new Set(topRows.map((r) => String(r.action)));
  if (distinctActions.size > 1) {
    return { winner: null, advisories, conflicts: topRows };
  }

  // Prefer an explicitly matching subtype only after ruling out action conflicts.
  return { winner: topRows.find((r) => r.item_subtype) || topRows[0], advisories, conflicts: [] };
}

function collectExposures(execCypher, queries, travelerId) {
  const exposures = [];

  for (const row of runNamed(execCypher, queries, "get_atomic_and_detached_exposures", {
    traveler_id: travelerId,
  })) {
    const labels = new Set(row.target_labels || []);
    const isComponent = labels.has("Component");
    exposures.push({
      packed_unit_id: row.packed_unit_id,
      bag_id: row.bag_id,
      placement: row.placement,
      item_id: isComponent ? null : row.target_id,
      component_id: isComponent ? row.target_id : null,
      name: row.name,
      reg_category: row.reg_category,
      qty: Number(row.qty),
      unit_value: row.unit_value,
      battery_state: row.battery_state ?? null,
      drug_schedule: row.drug_schedule ?? null,
      residency_status: row.residency_status ?? null,
      prescription_origin: row.prescription_origin ?? null,
      supply_start_date: row.supply_start_date ?? null,
      supply_end_date: row.supply_end_date ?? null,
      substance_class: row.substance_class ?? null,
      liquid_profile: row.liquid_profile ?? null,
      liquid_kind: row.liquid_kind ?? null,
      liquid_container_type: row.liquid_container_type ?? null,
      liquid_capacity_ml: row.liquid_capacity_ml ?? null,
    });
  }

  for (const row of runNamed(execCypher, queries, "get_attached_component_exposures", {
    traveler_id: travelerId,
  })) {
    exposures.push({
      packed_unit_id: row.packed_unit_id,
      bag_id: row.bag_id,
      placement: row.placement,
      item_id: row.item_id,
      component_id: row.component_id,
      name: `${row.item_name} -> ${row.component_name}`,
      reg_category: row.reg_category,
      qty: Number(row.qty),
      unit_value: row.unit_value,
      battery_state: row.battery_state ?? null,
      drug_schedule: row.drug_schedule ?? null,
      residency_status: row.residency_status ?? null,
      prescription_origin: row.prescription_origin ?? null,
      supply_start_date: row.supply_start_date ?? null,
      supply_end_date: row.supply_end_date ?? null,
      substance_class: row.substance_class ?? null,
    });
  }

  return exposures;
}

function buildTriggerCheckpoints(legs) {
  const checkpoints = [];
  for (let idx = 0; idx < legs.length; idx++) {
    const leg = legs[idx];
    const legOrder = Number(leg.leg_order);
    const airline = String(leg.airline);
    const flightNo = String(leg.flight_no || airline);
    const origin = String(leg.origin);
    const dest = String(leg.destination);

    for (const placement of PLACEMENT_VALUES) {
      checkpoints.push({
        leg_order: legOrder,
        airport: origin,
        airline,
        flight_no: flightNo,
        origin_terminal: leg.origin_terminal ?? null,
        placement,
        enforces_scopes: ["security_airside", "all"],
        checkpoint_type: "origin_security",
        transit_mode: null,
        recheck_baggage: false,
        customs_entry_airport: null,
      });
    }

    const transitMode = leg.transit_mode;
    if (transitMode !== null && transitMode !== undefined) {
      const recheck = Boolean(leg.recheck_baggage);
      const nextLeg = idx + 1 < legs.length ? legs[idx + 1] : leg;
      const nextAirline = String(nextLeg.airline);
      const nextFlightNo = String(nextLeg.flight_no || nextAirline);

      checkpoints.push({
        leg_order: legOrder,
        airport: dest,
        airline: nextAirline,
        flight_no: nextFlightNo,
        origin_terminal: nextLeg.origin_terminal ?? null,
        placement: "carry_on",
        enforces_scopes: ["security_airside", "all"],
        checkpoint_type: "transit_security",
        transit_mode: String(transitMode),
        recheck_baggage: recheck,
        customs_entry_airport: null,
      });

      if (recheck) {
        checkpoints.push({
          leg_order: legOrder,
          airport: dest,
          airline: nextAirline,
          flight_no: nextFlightNo,
          origin_terminal: nextLeg.origin_terminal ?? null,
          placement: "checked",
          enforces_scopes: ["security_airside", "all"],
          checkpoint_type: "transit_security",
          transit_mode: String(transitMode),
          recheck_baggage: true,
          customs_entry_airport: null,
        });
      }

      const travEnters = leg.traveler_enters_country;
      const medEnters = leg.medication_enters_country;
      if (transitMode === "landside" || travEnters === true) {
        for (const placement of PLACEMENT_VALUES) {
          checkpoints.push({
            leg_order: legOrder,
            airport: dest,
            airline: nextAirline,
            flight_no: nextFlightNo,
            placement,
            enforces_scopes: ["customs_landside", "all"],
            checkpoint_type: "transit_customs",
            transit_mode: String(transitMode),
            recheck_baggage: recheck,
            traveler_enters_country: travEnters === null || travEnters === undefined ? true : Boolean(travEnters),
            medication_enters_country: medEnters ?? null,
            customs_entry_airport: dest,
          });
        }
      }
    }

    if (idx === legs.length - 1) {
      for (const placement of PLACEMENT_VALUES) {
        checkpoints.push({
          leg_order: legOrder,
          airport: dest,
          airline,
          flight_no: flightNo,
          placement,
          enforces_scopes: ["customs_landside", "all"],
          checkpoint_type: "destination_customs",
          transit_mode: null,
          recheck_baggage: false,
          customs_entry_airport: dest,
        });
      }
    }
  }
  return checkpoints;
}

function buildTriggeredScopes(legs, bagTypes) {
  const entries = [];
  for (let idx = 0; idx < legs.length; idx++) {
    const leg = legs[idx];
    const legOrder = Number(leg.leg_order);
    const origin = String(leg.origin);
    const dest = String(leg.destination);

    for (const bt of bagTypes) {
      entries.push({
        leg_order: legOrder,
        airport: origin,
        bag_type: bt,
        scopes: ["security_airside"],
      });
    }

    const transitMode = leg.transit_mode;
    if (transitMode !== null && transitMode !== undefined) {
      const recheck = Boolean(leg.recheck_baggage);
      for (const bt of bagTypes) {
        const scopes = [];
        if (bt === "carry_on" || recheck) {
          scopes.push("security_airside");
        }
        if (transitMode === "landside") {
          scopes.push("customs_landside");
        }
        entries.push({
          leg_order: legOrder,
          airport: dest,
          bag_type: bt,
          scopes,
        });
      }
    }

    if (idx === legs.length - 1) {
      for (const bt of bagTypes) {
        entries.push({
          leg_order: legOrder,
          airport: dest,
          bag_type: bt,
          scopes: ["customs_landside"],
        });
      }
    }
  }
  return entries;
}

function isPowerBankExposure(exp) {
  const id = String(exp?.item_id || "");
  const nm = String(exp?.name || "").toLowerCase();
  return !exp?.component_id && (id.toLowerCase().startsWith("power_bank_") || id.toLowerCase().startsWith("pb_") || nm.includes("power bank"));
}

function ruleMatches(row, enforcesScopes, val, batteryState = null, drugSchedule = null, exp = null, cp = null) {
  if (!enforcesScopes.includes(row.enforces_scope)) return false;
  const rState = row.battery_state ?? null;
  if (rState !== null && rState !== "any") {
    if (rState === "spare") {
      if (batteryState !== "spare" && batteryState !== "detached") return false;
    } else if (rState !== batteryState) {
      return false;
    }
  }
  const rSched = row.drug_schedule ?? null;
  if (rSched !== null) {
    if (String(drugSchedule || "").toLowerCase() !== String(rSched).toLowerCase()) {
      return false;
    }
  }
  const rSubtype = row.item_subtype ?? null;
  if (rSubtype !== null) {
    if (rSubtype === "power_bank" && !isPowerBankExposure(exp)) return false;
  }
  const rSubClass = row.substance_class ?? null;
  if (rSubClass !== null) {
    if (String(exp?.substance_class || "").trim().toLowerCase() !== String(rSubClass).trim().toLowerCase()) {
      return false;
    }
  }
  if (row.liquid_profile != null) {
    if (exp?.liquid_profile !== row.liquid_profile ||
        !((row.liquid_item_id != null && exp?.item_id === row.liquid_item_id) ||
          (row.liquid_item_group != null && exp?.liquid_kind === row.liquid_item_group)) ||
        exp?.liquid_container_type !== row.liquid_container_type ||
        !Number.isFinite(Number(exp?.liquid_capacity_ml)) || exp?.liquid_capacity_ml == null || Number(exp.liquid_capacity_ml) <= 0 ||
        (row.liquid_capacity_min_ml != null && Number(exp.liquid_capacity_ml) <= Number(row.liquid_capacity_min_ml)) ||
        (row.liquid_capacity_max_ml != null && Number(exp.liquid_capacity_ml) > Number(row.liquid_capacity_max_ml)) ||
        (exp.unit_value != null && Number(exp.unit_value) > Number(exp.liquid_capacity_ml)) ||
        (row.allowed_terminals != null && (!Array.isArray(row.allowed_terminals) ||
          !row.allowed_terminals.includes(String(cp?.origin_terminal ?? ""))))) return false;
  }
  if (row.is_catch_all) return true;
  if (val === null || val === undefined) return false;
  const valF = Number(val);
  if (row.min_val !== null && row.min_val !== undefined && !(valF > Number(row.min_val))) {
    return false;
  }
  if (row.max_val !== null && row.max_val !== undefined && !(valF <= Number(row.max_val))) {
    return false;
  }
  return true;
}

const OFFICIAL_PORTAL_LINKS = {
  IATA: { label: "IATA Dangerous Goods & Travel Centre", url: "https://www.iata.org/en/programs/cargo/dgr/" },
  US: { label: "TSA What Can I Bring / FAA PackSafe", url: "https://www.tsa.gov/travel/security-screening/whatcanibring/all" },
  CN: { label: "CAAC Aviation Security", url: "https://www.caac.gov.cn/" },
  SG: { label: "Singapore ICA / CAAS", url: "https://www.ica.gov.sg/enter-transit-depart/entering-singapore/what-you-can-bring" },
  UK: { label: "UK Gov Hand Luggage & Customs", url: "https://www.gov.uk/hand-luggage-restrictions" },
  EU: { label: "EU Air Passenger Security", url: "https://transport.ec.europa.eu/transport-modes/air/aviation-security_en" },
  JP: { label: "Japan MLIT & Customs", url: "https://www.mlit.go.jp/en/koku/index.html" },
  AU: { label: "Australia Home Affairs / CASA", url: "https://www.abf.gov.au/entering-and-leaving-australia/can-you-bring-it-in" },
  CA: { label: "CATSA What Can I Bring", url: "https://www.catsa-acsta.gc.ca/en/what-can-bring" },
  KR: { label: "Korea MOLIT / Customs", url: "https://www.customs.go.kr/english/main.do" },
  AE: { label: "UAE GCAA / Dubai Customs", url: "https://www.dubaicustoms.gov.ae/en/Passengers/Pages/Restricted-and-Prohibited-Items.aspx" },
  CH: { label: "Switzerland FOCA / Swissmedic", url: "https://www.bazl.admin.ch/bazl/en/home/passagiere/flugreise-vorbereiten/handgepaeck.html" },
  TH: { label: "Thailand CAAT / Thai Customs", url: "https://www.customs.go.th/cont_strc_simple.php?ini_content=individual_F01_160930_01&lang=en" },
  QA: { label: "Qatar General Authority of Customs", url: "https://www.customs.gov.qa/English/Travellers/Pages/Restricted-and-Prohibited-Goods.aspx" },
  SQ: { label: "Singapore Airlines Baggage", url: "https://www.singaporeair.com/en_UK/us/travel-info/baggage/" },
  CA_AL: { label: "Air China Baggage", url: "https://www.airchina.com/" },
};

const AIRPORT_PORTAL_MAP = {
  PEK: "CN", PVG: "CN", CAN: "CN", PKX: "CN",
  SIN: "SG", LHR: "UK", LGW: "UK",
  FRA: "EU", CDG: "EU", AMS: "EU", MUC: "EU", MAD: "EU", FCO: "EU",
  JFK: "US", LAX: "US", SFO: "US", ORD: "US",
  NRT: "JP", HND: "JP", KIX: "JP",
  SYD: "AU", MEL: "AU", YYZ: "CA", YVR: "CA",
  ICN: "KR", DXB: "AE", AUH: "AE",
  ZRH: "CH", BKK: "TH", DOH: "QA",
};

function buildOfficialPortals(airports, airlines) {
  const portals = [OFFICIAL_PORTAL_LINKS.IATA];
  const seenUrls = new Set([OFFICIAL_PORTAL_LINKS.IATA.url]);
  for (const ap of airports) {
    const code = AIRPORT_PORTAL_MAP[ap];
    if (code && OFFICIAL_PORTAL_LINKS[code]) {
      const entry = OFFICIAL_PORTAL_LINKS[code];
      if (!seenUrls.has(entry.url)) {
        seenUrls.add(entry.url);
        portals.push(entry);
      }
    }
  }
  for (const al of airlines) {
    const key = al === "CA" ? "CA_AL" : al;
    if (OFFICIAL_PORTAL_LINKS[key]) {
      const entry = OFFICIAL_PORTAL_LINKS[key];
      if (!seenUrls.has(entry.url)) {
        seenUrls.add(entry.url);
        portals.push(entry);
      }
    }
  }
  return portals;
}

function makeCheckpointId(legOrder, airport, checkpointType, enforcesScope) {
  const lo = legOrder !== null && legOrder !== undefined ? legOrder : 0;
  const ap = String(airport || "none").toUpperCase();
  const ct = String(checkpointType || "none");
  const sc = String(enforcesScope || "all");
  return `cp:leg${lo}:${ap}:${ct}:${sc}`;
}

function makeDecisionId(checkpointId, packedUnitId, componentId, itemId, placement) {
  const pu = String(packedUnitId || "transit");
  const subj = String(componentId || itemId || "none");
  const pl = String(placement || "none");
  return `${checkpointId}:${pu}:${subj}:${pl}`;
}

function buildTriggeredFacts({
  legOrder,
  flightNo,
  airline,
  airport,
  checkpointType,
  enforcesScope,
  transitMode,
  recheckBaggage,
  placement,
  regCategory,
  unitValue,
  qty,
  tripDate,
}) {
  return {
    leg_order: legOrder ?? null,
    flight_no: flightNo ?? null,
    airline: airline ?? null,
    airport: airport ?? null,
    checkpoint_type: checkpointType ?? null,
    enforces_scope: enforcesScope,
    transit_mode: transitMode ?? null,
    recheck_baggage: recheckBaggage ?? null,
    placement,
    reg_category: regCategory ?? null,
    unit_value: unitValue ?? null,
    qty: qty ?? null,
    trip_date: tripDate ? String(tripDate).slice(0, 10) : null,
  };
}

function summarizeRuleCandidate(row, domain, selected) {
  return {
    rule_id: row.rule_id ? String(row.rule_id) : null,
    domain,
    jurisdiction_code: row.jurisdiction_code ? String(row.jurisdiction_code) : null,
    depth: row.depth !== null && row.depth !== undefined ? Number(row.depth) : null,
    override_mode: row.override_mode ?? null,
    enforces_scope: String(row.enforces_scope || "all"),
    action: String(row.action || ""),
    evidence_id: row.evidence_id ?? null,
    provenance_tier: row.provenance_tier ?? null,
    effective_date: row.effective_date ?? null,
    selected,
  };
}

function buildSelectionReason(avWin, geoWin, winner, winnerDomain, conflicts) {
  if (conflicts && conflicts.length > 0) {
    const rids = conflicts.map((c) => c.rule_id).filter(Boolean).join(", ");
    return `Stopped at equal-priority conflict between rules [${rids}]; manual verification required.`;
  }
  if (!winner) {
    return "No authoritative primary_excerpt or verified_exception RuleTier matched this checkpoint and scope.";
  }
  const parts = [];
  if (avWin && geoWin) {
    parts.push(
      `Strictest intersection across aviation (${avWin.jurisdiction_code}:${avWin.action}) and geography (${geoWin.jurisdiction_code}:${geoWin.action})`
    );
  } else {
    parts.push(`Matched ${winnerDomain} rule ${winner.rule_id} (${winner.jurisdiction_code})`);
  }
  if (winner.override_mode === OVERRIDE_MODE_EXCEPTION) {
    parts.push(`using verified exception override at depth ${winner.depth}`);
  } else if (winner.depth !== null && winner.depth !== undefined) {
    parts.push(`at jurisdiction depth ${winner.depth}`);
  }
  return `${parts.join(" ")}.`;
}

function buildDecisiveEdges(cp, winner, winnerDomain) {
  const edges = [];
  const cpType = String(cp.checkpoint_type || "");
  const recheck = Boolean(cp.recheck_baggage);
  const transitMode = cp.transit_mode ?? null;

  if (cpType === "transit_security" || cpType === "transit_customs") {
    const recheckStr = recheck ? "Recheck=True" : "Recheck=False";
    const modeStr = transitMode === "landside" ? ", Landside" : "";
    edges.push({
      edge_type: "CONNECTS_VIA",
      label: `${cp.airport} (${recheckStr}${modeStr})`,
      airport: cp.airport,
      transit_mode: transitMode,
      recheck_baggage: recheck,
    });
  } else {
    const edgeType = cpType === "origin_security" ? "DEPARTS" : "ARRIVES";
    edges.push({
      edge_type: edgeType,
      label: `${cp.airport} (${cpType.replace(/_/g, " ")})`,
      airport: cp.airport,
      checkpoint_type: cpType,
    });
  }

  const jCode = winner.jurisdiction_code ? String(winner.jurisdiction_code) : "";
  if (winnerDomain === "aviation") {
    const flightLabel = String(cp.flight_no || cp.airline);
    edges.push({
      edge_type: "OPERATED_BY+ENFORCES",
      label: jCode ? `${flightLabel} (${jCode})` : flightLabel,
      airline: cp.airline,
      flight_no: cp.flight_no ?? null,
      jurisdiction_code: jCode || null,
      rule_id: String(winner.rule_id || ""),
      domain: winnerDomain,
    });
  } else {
    edges.push({
      edge_type: "ENFORCES",
      label: `${jCode} (${winner.enforces_scope || "all"})`,
      jurisdiction_code: jCode || null,
      rule_id: String(winner.rule_id || ""),
      domain: winnerDomain,
    });
  }
  return edges;
}

/**
 * Evaluate dual-domain compliance, depth override, transit matrix, and 4 agg_scopes.
 */
export function checkItineraryCompliance(execCypher, queries, itineraryId, travelerId, options = {}) {
  const includeUnverified = Boolean(options?.includeUnverified);
  const tripDateRaw = options?.tripDate ?? options?.trip_date ?? null;
  const tripDate =
    tripDateRaw !== null && tripDateRaw !== undefined && String(tripDateRaw).trim() !== ""
      ? String(tripDateRaw).slice(0, 10)
      : null;
  const t0 = performance.now();

  const legs = runNamed(execCypher, queries, "get_itinerary_legs", {
    itinerary_id: itineraryId,
  });
  const bagTypes = runNamed(execCypher, queries, "get_traveler_bag_types", {
    traveler_id: travelerId,
  }).map((r) => String(r.bag_type));

  const itineraryAirports = [...new Set(legs.flatMap((l) => [String(l.origin), String(l.destination)]))].sort();
  const itineraryAirlines = [...new Set(legs.map((l) => String(l.airline)))].sort();
  const portalsForTrip = buildOfficialPortals(itineraryAirports, itineraryAirlines);

  const exposures = collectExposures(execCypher, queries, travelerId);
  const carryPowerBankCount = exposures.filter((exp) => exp.placement === "carry_on" && isPowerBankExposure(exp)).reduce((total, exp) => total + Number(exp.qty), 0);
  const unresolvedItems = runNamed(execCypher, queries, "get_unresolved_units", {
    traveler_id: travelerId,
  }).map((r) => {
    const missingFields = ["catalog_item_match", "reg_category"];
    if (r.unit_value === null || r.unit_value === undefined) {
      missingFields.push("unit_value");
    }
    const cpId = makeCheckpointId(0, "catalog", "unresolved_item", "all");
    const decId = makeDecisionId(cpId, r.packed_unit_id, null, null, r.placement);
    return {
      decision_id: decId,
      checkpoint_id: cpId,
      packed_unit_id: r.packed_unit_id,
      bag_id: r.bag_id,
      placement: r.placement,
      unresolved_query: r.unresolved_query,
      qty: Number(r.qty),
      unit_value: r.unit_value,
      action: ACTION_VERIFY_OFFICIAL_PORTAL,
      missing_evidence_reasons: ["unresolved_catalog_item", "missing_reg_category"],
      missing_facts: {
        missing_fields: missingFields,
        airports: itineraryAirports,
        airlines: itineraryAirlines,
        reg_category: null,
        placement: r.placement,
        unit_value: r.unit_value ?? null,
        reason: `Item query '${r.unresolved_query}' is not mapped to any catalog Item or RegCategory in the PackSafe graph.`,
      },
      official_portals: portalsForTrip,
    };
  });

  const checkpoints = buildTriggerCheckpoints(legs);
  const triggeredScopes = buildTriggeredScopes(legs, bagTypes);
  const decisions = [];
  const allAdvisories = [];
  const matrixCounts = {
    applicable: 0,
    decided: 0,
    needs_verification: 0,
    conflict: 0,
    not_applicable: 0,
  };

  for (let idx = 0; idx < legs.length - 1; idx += 1) {
    const leg = legs[idx];
    const tMode = leg.transit_mode;
    const recheckVal = leg.recheck_baggage;
    const recheckUnknown = Boolean(leg.recheck_unknown);
    if (
      tMode === null ||
      tMode === undefined ||
      tMode === "unknown" ||
      tMode === "" ||
      recheckVal === null ||
      recheckVal === undefined ||
      recheckUnknown
    ) {
      const destAp = String(leg.destination);
      const legOrd = Number(leg.leg_order);
      const missingFactKeys = [];
      if (tMode === null || tMode === undefined || tMode === "unknown" || tMode === "") {
        missingFactKeys.push("transit_mode");
      }
      if (recheckVal === null || recheckVal === undefined || recheckUnknown) {
        missingFactKeys.push("recheck_baggage");
      }
      matrixCounts.applicable += 1;
      matrixCounts.needs_verification += 1;
      const tfCpId = makeCheckpointId(legOrd, destAp, "transit_fact_missing", "all");
      const tfDecId = makeDecisionId(tfCpId, null, null, null, "checked");
      decisions.push({
        decision_id: tfDecId,
        checkpoint_id: tfCpId,
        packed_unit_id: null,
        item_id: null,
        component_id: null,
        name: `Transit fact at ${destAp}`,
        bag_id: null,
        placement: "checked",
        reg_category: "transit_fact",
        unit_value: null,
        leg_order: legOrd,
        airport: destAp,
        airline: String(leg.airline),
        flight_no: leg.flight_no ? String(leg.flight_no) : String(leg.airline),
        checkpoint_type: "transit_fact_missing",
        transit_mode: tMode ?? null,
        recheck_baggage: recheckUnknown ? null : (recheckVal ?? null),
        enforces_scope: "all",
        domain: "none",
        jurisdiction_code: null,
        depth: null,
        agg_scope: "per_leg_bag",
        action: ACTION_VERIFY_OFFICIAL_PORTAL,
        rule_id: null,
        evidence_id: null,
        source: null,
        override_mode: null,
        notes: `Transit configuration at ${destAp} (Leg ${legOrd}) is incomplete: missing ${missingFactKeys.join(", ")}. Confirm airside/landside and recheck_baggage.`,
        evidence: [],
        advisories: [],
        decisive_edges: [],
        triggered_facts: buildTriggeredFacts({
          legOrder: legOrd,
          flightNo: leg.flight_no ? String(leg.flight_no) : String(leg.airline),
          airline: String(leg.airline),
          airport: destAp,
          checkpointType: "transit_fact_missing",
          enforcesScope: "all",
          transitMode: tMode ?? null,
          recheckBaggage: recheckUnknown ? null : (recheckVal ?? null),
          placement: "checked",
          regCategory: "transit_fact",
          unitValue: null,
          qty: null,
          tripDate,
        }),
        matched_rule: null,
        candidate_rules_compared: [],
        selection_reason: `Stopped at VERIFY_OFFICIAL_PORTAL because transit facts at ${destAp} (Leg ${legOrd}) are missing: ${missingFactKeys.join(", ")}.`,
        missing_evidence_reasons: missingFactKeys.map((k) => `missing_${k}`),
        provenance_trace: null,
        missing_facts: {
          missing_fields: missingFactKeys,
          airports: [destAp],
          airlines: [String(leg.airline)],
          question: `At ${destAp}, do you clear customs/recheck checked baggage (recheck_baggage) and is transit airside or landside?`,
        },
        official_portals: portalsForTrip,
      });
    }
  }
  const aggBuckets = new Map();

  const avIndex = new Map();
  const geoIndex = new Map();

  if (checkpoints.length > 0 && exposures.length > 0) {
    const airlineCodes = [...new Set(checkpoints.map((cp) => cp.airline))].sort();
    const airportCodes = [...new Set(checkpoints.map((cp) => cp.airport))].sort();
    const regCategories = [
      ...new Set(exposures.map((e) => e.reg_category).filter(Boolean)),
    ].sort();

    if (regCategories.length > 0) {
      if (airlineCodes.length > 0) {
        for (const row of runNamed(execCypher, queries, "match_aviation_rules_batch", {
          airline_codes: airlineCodes,
          reg_categories: regCategories,
          trip_date: tripDate,
        })) {
          const key = `${row.airline_code}|${row.reg_category}|${row.placement}`;
          if (!avIndex.has(key)) avIndex.set(key, []);
          avIndex.get(key).push({ ...row, _aviation_inherited: Number(row.depth) > 0 });
        }
      }
      if (airportCodes.length > 0) {
        for (const row of runNamed(execCypher, queries, "match_geography_rules_batch", {
          airport_codes: airportCodes,
          reg_categories: regCategories,
          trip_date: tripDate,
        })) {
          const key = `${row.airport_code}|${row.reg_category}|${row.placement}`;
          if (!geoIndex.has(key)) geoIndex.set(key, []);
          geoIndex.get(key).push(row);
        }
      }
    }
  }

  for (const cp of checkpoints) {
    const cpPlacement = cp.placement;
    const cpScopes = cp.enforces_scopes;

    for (const exp of exposures) {
      if (exp.placement !== cpPlacement) continue;

      const val = exp.unit_value;
      const avKey = `${cp.airline}|${exp.reg_category}|${cpPlacement}`;
      const geoKey = `${cp.airport}|${exp.reg_category}|${cpPlacement}`;

      const avRows = (avIndex.get(avKey) || []).filter((r) =>
        ruleMatches(r, cpScopes, val, exp.battery_state, exp.drug_schedule, exp, cp)
      );
      const geoRows = (geoIndex.get(geoKey) || []).filter((r) =>
        ruleMatches(r, cpScopes, val, exp.battery_state, exp.drug_schedule, exp, cp)
      );

      const { winner: avWin, advisories: avAdv, conflicts: avConflicts } = pickDomainWinner(avRows, includeUnverified);
      const { winner: geoWin, advisories: geoAdv, conflicts: geoConflicts } = pickDomainWinner(geoRows, includeUnverified);
      const cpAdvisories = [...avAdv, ...geoAdv];
      allAdvisories.push(...cpAdvisories);

      if (!isCategoryApplicableToScopes(exp.reg_category, cpScopes) && !avWin && !geoWin) {
        matrixCounts.not_applicable += 1;
        continue;
      }

      if (cp.checkpoint_type === "transit_customs" && exp.reg_category === "controlled_medication" && cp.airport === "SIN") {
        const rawMedEnters = cp.medication_enters_country;
        if (rawMedEnters === false && String(exp.substance_class || "").trim().toLowerCase() !== "prohibited") {
          matrixCounts.not_applicable += 1;
          continue;
        }
      }

      matrixCounts.applicable += 1;
      const scopeLabel = cpScopes.includes("customs_landside") ? "customs_landside" : "security_airside";

      const cpId = makeCheckpointId(cp.leg_order, cp.airport, cp.checkpoint_type, scopeLabel);
      const decId = makeDecisionId(cpId, exp.packed_unit_id, exp.component_id, exp.item_id, cpPlacement);
      const trigFacts = buildTriggeredFacts({
        legOrder: cp.leg_order,
        flightNo: cp.flight_no ?? null,
        airline: cp.airline,
        airport: cp.airport,
        checkpointType: cp.checkpoint_type ?? null,
        enforcesScope: scopeLabel,
        transitMode: cp.transit_mode ?? null,
        recheckBaggage: cp.recheck_baggage ?? false,
        placement: cpPlacement,
        regCategory: exp.reg_category,
        unitValue: exp.unit_value ?? null,
        qty: exp.qty ?? null,
        tripDate,
      });
      if (exp.reg_category === "liquid_aerosol_gel") Object.assign(trigFacts, { origin_terminal: cp.origin_terminal ?? null, liquid_profile: exp.liquid_profile ?? null, liquid_container_type: exp.liquid_container_type ?? null, liquid_capacity_ml: exp.liquid_capacity_ml ?? null });
      if (["lithium_battery", "e_cigarette"].includes(exp.reg_category)) trigFacts.battery_state = exp.battery_state ?? null;

      const conflicts = [...avConflicts, ...geoConflicts];
      const candidates = [avWin, geoWin].filter(Boolean);
      if (conflicts.length > 0) {
        matrixCounts.conflict += 1;
        decisions.push({
          decision_id: decId,
          checkpoint_id: cpId,
          packed_unit_id: exp.packed_unit_id,
          item_id: exp.item_id,
          component_id: exp.component_id,
          name: exp.name,
          bag_id: exp.bag_id,
          placement: cpPlacement,
          reg_category: exp.reg_category,
          unit_value: exp.unit_value ?? null,
          leg_order: cp.leg_order,
          airport: cp.airport,
          airline: cp.airline,
          flight_no: cp.flight_no ?? null,
          checkpoint_type: cp.checkpoint_type ?? null,
          transit_mode: cp.transit_mode ?? null,
          recheck_baggage: cp.recheck_baggage ?? false,
          enforces_scope: scopeLabel,
          domain: "conflict",
          jurisdiction_code: null,
          depth: null,
          agg_scope: "per_leg_bag",
          action: ACTION_VERIFY_OFFICIAL_PORTAL,
          rule_id: null,
          evidence_id: null,
          source: null,
          override_mode: null,
          notes: `Conflicting authoritative rules at ${cp.airport} (${cp.checkpoint_type}) cannot be auto-resolved by priority; manual verification required.`,
          evidence: [],
          conflict_evidences: conflicts.map((c) => ({
            rule_id: String(c.rule_id),
            jurisdiction_code: c.jurisdiction_code ?? null,
            action: String(c.action),
            depth: c.depth !== null && c.depth !== undefined ? Number(c.depth) : null,
            override_mode: c.override_mode ?? null,
            evidence_id: c.evidence_id ?? null,
            source_url: c.source_url ?? null,
            quote: c.quote ?? null,
            effective_date: c.effective_date ?? null,
            provenance_tier: c.provenance_tier ?? null,
          })),
          advisories: cpAdvisories,
          decisive_edges: [],
          triggered_facts: trigFacts,
          matched_rule: null,
          candidate_rules_compared: conflicts.map((c) =>
            summarizeRuleCandidate(c, avConflicts.includes(c) ? "aviation" : "geography", false)
          ),
          selection_reason: buildSelectionReason(avWin, geoWin, null, null, conflicts),
          missing_evidence_reasons: ["conflicting_equal_priority_rules"],
          provenance_trace: null,
          missing_facts: {
            missing_fields: ["rule_priority_confirmation"],
            airports: [cp.airport],
            airlines: [cp.airline],
            reg_category: exp.reg_category,
            placement: cpPlacement,
            unit_value: exp.unit_value ?? null,
            reason: "Equal-priority rules specify conflicting actions at this checkpoint.",
          },
          official_portals: portalsForTrip,
        });
        if (candidates.length === 0) continue;
      }

      if (candidates.length === 0) {
        matrixCounts.needs_verification += 1;
        const missingFields = ["primary_excerpt_rule_tier"];
        const missingReasons = ["missing_primary_excerpt_rule"];
        if (exp.reg_category === "liquid_aerosol_gel") {
          missingFields.push("liquid_airport_policy_and_exemptions");
          missingReasons.push("liquid_airport_policy_and_exemptions_unverified");
        }
        if (exp.reg_category === "controlled_medication") {
          const ukCheck = checkUkControlledMedFacts(exp);
          for (const f of ukCheck.missingFields) {
            if (!missingFields.includes(f)) missingFields.push(f);
          }
          for (const rMsg of ukCheck.missingReasons) {
            if (!missingReasons.includes(rMsg)) missingReasons.push(rMsg);
          }
        } else if (exp.unit_value === null || exp.unit_value === undefined) {
          missingFields.push("unit_value");
          missingReasons.push("missing_unit_value");
        }
        if (avRows.length === 0) missingReasons.push("missing_airline_specific_policy");
        if (!tripDate) missingReasons.push("unspecified_trip_date");
        const templateLeads = cpAdvisories.filter((a) => a.advisory_kind === "template_lead");
        const leadHint =
          templateLeads.length > 0
            ? ` (${templateLeads.length} baseline template lead(s) available as verification hint)`
            : "";
        decisions.push({
          decision_id: decId,
          checkpoint_id: cpId,
          packed_unit_id: exp.packed_unit_id,
          item_id: exp.item_id,
          component_id: exp.component_id,
          name: exp.name,
          bag_id: exp.bag_id,
          placement: cpPlacement,
          reg_category: exp.reg_category,
          unit_value: exp.unit_value ?? null,
          leg_order: cp.leg_order,
          airport: cp.airport,
          airline: cp.airline,
          flight_no: cp.flight_no ?? null,
          checkpoint_type: cp.checkpoint_type ?? null,
          transit_mode: cp.transit_mode ?? null,
          recheck_baggage: cp.recheck_baggage ?? false,
          enforces_scope: scopeLabel,
          domain: "none",
          jurisdiction_code: null,
          depth: null,
          agg_scope: "per_leg_bag",
          action: ACTION_VERIFY_OFFICIAL_PORTAL,
          rule_id: null,
          evidence_id: null,
          source: null,
          override_mode: null,
          notes: `No primary-source rule covers ${exp.reg_category} in ${cpPlacement} at Leg ${cp.leg_order} ${cp.airport} (${cp.checkpoint_type}, ${scopeLabel})${leadHint}.`,
          evidence: [],
          advisories: cpAdvisories,
          decisive_edges: [],
          triggered_facts: trigFacts,
          matched_rule: null,
          candidate_rules_compared: [],
          selection_reason: buildSelectionReason(avWin, geoWin, null, null, []),
          missing_evidence_reasons: missingReasons,
          provenance_trace: null,
          missing_facts: {
            missing_fields: missingFields,
            leg_order: cp.leg_order,
            checkpoint_type: cp.checkpoint_type ?? null,
            scope: scopeLabel,
            airports: [cp.airport],
            airlines: [cp.airline],
            reg_category: exp.reg_category,
            placement: cpPlacement,
            unit_value: exp.unit_value ?? null,
            reason: `Missing authoritative primary_excerpt RuleTier at Leg ${cp.leg_order} ${cp.airport} (${cp.airline}, ${cp.checkpoint_type}, scope=${scopeLabel}) for category=${exp.reg_category}, placement=${cpPlacement}.`,
          },
          official_portals: portalsForTrip,
        });
        continue;
      }

      matrixCounts.decided += 1;

      let winner = candidates[0];
      for (const c of candidates) {
        if ((ACTION_SEVERITY[c.action] ?? 0) > (ACTION_SEVERITY[winner.action] ?? 0)) {
          winner = c;
        }
      }
      const winnerDomain = winner === avWin ? "aviation" : "geography";
      const evidenceList = winner.evidence_id
        ? [
            {
              evidence_id: winner.evidence_id,
              source_url: winner.source_url,
              quote: winner.quote,
              effective_date: winner.effective_date ?? null,
              provenance_tier: winner.provenance_tier ?? null,
              publisher: winner.publisher ?? null,
              quote_locator: winner.quote_locator ?? null,
              interpretation: winner.interpretation ?? null,
              policy_summary: winner.policy_summary ?? null,
              exact_quote: winner.exact_quote ?? null,
              verification_status: winner.verification_status ?? null,
              retrieved_at: winner.retrieved_at ?? null,
              snapshot_sha256: winner.snapshot_sha256 ?? null,
              date_basis: winner.date_basis ?? null,
              reviewed_by: winner.reviewed_by ?? null,
              reviewed_at: winner.reviewed_at ?? null,
              review_method: winner.review_method ?? null,
              last_checked_at: winner.last_checked_at ?? null,
              temporal_basis:
                ["retrieved", "page_last_updated"].includes(winner.date_basis) ||
                ((!winner.effective_from || winner.effective_from === "Unknown") && (!winner.effective_date || winner.effective_date === "Unknown"))
                  ? `Policy snapshot last checked on ${winner.last_checked_at || "unknown date"}; statutory effective_from unknown. Recheck before travel; future policies may change.`
                  : `Effective from ${winner.effective_from || winner.effective_date}`,
            },
          ]
        : [];
      const comparedCandidates = [];
      if (avWin) comparedCandidates.push(summarizeRuleCandidate(avWin, "aviation", winner === avWin));
      if (geoWin) comparedCandidates.push(summarizeRuleCandidate(geoWin, "geography", winner === geoWin));
      const winnerSummary = summarizeRuleCandidate(winner, winnerDomain, true);
      const selReason = buildSelectionReason(avWin, geoWin, winner, winnerDomain, []);

      const decIdx = decisions.length;
      let actionStr = String(winner.action);
      let decisiveEdges =
        actionStr !== ACTION_ALLOW ? buildDecisiveEdges(cp, winner, winnerDomain) : [];
      const winScope = String(winner.enforces_scope);
      const isUkMed =
        String(winner.jurisdiction_code || "") === "UK" &&
        exp.reg_category === "controlled_medication" &&
        winScope === "customs_landside";
      let ukMissingFields = [];
      let ukMissingReasons = [];
      if (isUkMed) {
        const ukCheck = checkUkControlledMedFacts(exp);
        ukMissingFields = ukCheck.missingFields;
        ukMissingReasons = ukCheck.missingReasons;
      }
      const ukMissingFactsObj =
        ukMissingFields.length > 0
          ? {
              missing_fields: ukMissingFields,
              airports: [cp.airport],
              airlines: [cp.airline],
              reg_category: exp.reg_category,
              placement: cpPlacement,
              unit_value: exp.unit_value ?? null,
              reason: ukMissingReasons.join("; "),
            }
          : null;

      let winRuleId = String(winner.rule_id);
      let winEvidenceId = winner.evidence_id ?? null;
      let winSummary = winnerSummary;
      let winEvidenceList = evidenceList;
      let winNotes = winner.notes ?? null;
      let winMissingReasons = [];
      let winMissingFacts = null;
      let winOfficialPortals = null;
      const isSched1 = isUkMed && String(exp.drug_schedule || "").toLowerCase() === "schedule_1";
      const checkedRaw = String(winner.last_checked_at || "").trim().slice(0, 10);
      const checkedAt = /^\d{4}-\d{2}-\d{2}$/.test(checkedRaw) ? checkedRaw : null;
      const verificationFields = [];
      const verificationReasons = [];
      const requireVerification = (field, reason) => {
        if (!verificationFields.includes(field)) verificationFields.push(field);
        if (!verificationReasons.includes(reason)) verificationReasons.push(reason);
      };
      const temporalIssue = temporalVerification(winner, tripDate);
      if (temporalIssue) requireVerification(...temporalIssue);
      if (cpScopes.includes("security_airside") &&
          ["lithium_battery", "e_cigarette"].includes(exp.reg_category) &&
          !avWin && ![ACTION_BAN, ACTION_VERIFY_OFFICIAL_PORTAL].includes(actionStr)) {
        requireVerification("airline_specific_policy", "The applicable geographic rule does not establish the operating airline's battery policy.");
      }
      if (exp.reg_category === "liquid_aerosol_gel" && !winner.liquid_profile) {
        requireVerification("liquid_airport_policy_and_exemptions", "Confirm this airport's current liquid limits and applicable exemptions, and check the item's composition and baggage rules; the catalog does not yet model these facts.");
      }
      if (isPowerBankExposure(exp) && !["spare", "detached"].includes(exp.battery_state) && actionStr !== ACTION_BAN) {
        requireVerification("battery_state", "Confirm the power bank's battery state; an unknown or installed state cannot establish the spare-battery quantity.");
      }
      if (carryPowerBankCount > 2 && cpPlacement === "carry_on" && isPowerBankExposure(exp) && actionStr !== ACTION_BAN && (!tripDate || String(tripDate).slice(0, 10) >= "2026-03-27")) {
        requireVerification("power_bank_quantity_policy", "More than two power banks are packed across carry-on bags. Confirm the operating airline's and relevant states' current limits; the 2026 ICAO addendum may apply.");
      }
      if (isUkMed && cpPlacement === "carry_on" && !isSched1) {
        for (const field of ukMissingFields) requireVerification(field, ukMissingReasons.join("; "));
      }
      if (
        cp.airport === "SIN" && exp.reg_category === "controlled_medication" &&
        String(exp.substance_class || "").trim().toLowerCase() !== "prohibited" &&
        (cp.medication_enters_country === null || cp.medication_enters_country === undefined) &&
        (cp.checkpoint_type === "transit_customs" ||
         (cp.checkpoint_type === "transit_security" && cpPlacement === "checked" && cp.recheck_baggage === true))
      ) {
        requireVerification("medication_enters_country", "Confirm whether the medication enters Singapore; baggage recheck or traveler entry alone does not establish this.");
      }
      if (cp.airport === "SIN" && exp.reg_category === "controlled_medication" &&
          !["controlled_psychotropic", "prohibited"].includes(String(exp.substance_class || "").trim().toLowerCase())) {
        requireVerification("substance_class", "Confirm the active ingredient and its Singapore HSA classification.");
      }
      if (verificationFields.length) {
        winRuleId = null;
        winEvidenceId = null;
        winEvidenceList = [];
        winSummary = null;
        decisiveEdges = [];
        actionStr = ACTION_VERIFY_OFFICIAL_PORTAL;
        matrixCounts.decided -= 1;
        matrixCounts.needs_verification += 1;
        winMissingReasons = verificationReasons;
        winMissingFacts = {
          missing_fields: verificationFields,
          airports: [cp.airport],
          airlines: [cp.airline],
          reg_category: exp.reg_category,
          placement: cpPlacement,
          unit_value: exp.unit_value ?? null,
          trip_date: tripDate ? String(tripDate).slice(0, 10) : null,
          snapshot_checked_at: checkedAt,
          reason: verificationReasons.join("; "),
        };
        winOfficialPortals = portalsForTrip;
        winNotes = `Verification required: ${verificationReasons.join("; ")}`;
      }

      decisions.push({
        decision_id: decId,
        checkpoint_id: cpId,
        packed_unit_id: exp.packed_unit_id,
        item_id: exp.item_id,
        component_id: exp.component_id,
        name: exp.name,
        bag_id: exp.bag_id,
        placement: cpPlacement,
        reg_category: exp.reg_category,
        unit_value: exp.unit_value ?? null,
        leg_order: cp.leg_order,
        airport: cp.airport,
        airline: cp.airline,
        flight_no: cp.flight_no ?? null,
        checkpoint_type: cp.checkpoint_type ?? null,
        transit_mode: cp.transit_mode ?? null,
        recheck_baggage: cp.recheck_baggage ?? false,
        enforces_scope: winScope,
        domain: winnerDomain,
        jurisdiction_code: winner.jurisdiction_code ? String(winner.jurisdiction_code) : null,
        jurisdiction_labels: Array.isArray(winner.jurisdiction_labels)
          ? winner.jurisdiction_labels
          : [],
        depth:
          winner.depth !== null && winner.depth !== undefined ? Number(winner.depth) : null,
        agg_scope: String(winner.agg_scope),
        action: actionStr,
        rule_id: winRuleId,
        evidence_id: winEvidenceId,
        source: String(winner.source),
        override_mode: winner.override_mode ?? null,
        notes: winNotes,
        evidence: winEvidenceList,
        advisories: cpAdvisories,
        decisive_edges: decisiveEdges,
        triggered_facts: trigFacts,
        matched_rule: winSummary,
        candidate_rules_compared: comparedCandidates,
        selection_reason: selReason,
        missing_evidence_reasons: winMissingReasons,
        missing_facts: winMissingFacts,
        official_portals: winOfficialPortals,
        provenance_trace: {
          query_name: winnerDomain === "aviation" ? "match_aviation_rules_batch" : "match_geography_rules_batch",
          cypher_query:
            "MATCH (j:Jurisdiction)-[e:ENFORCES]->(r:RuleTier {id: $rule_id})-[:APPLIES_TO]->(rc:RegCategory)\n" +
            "OPTIONAL MATCH (r)-[:BACKED_BY]->(ev:Evidence)\n" +
            "RETURN j.code AS jurisdiction, e.scope AS scope, r.id AS rule_id, r.action AS action, " +
            "r.placement AS placement, rc.code AS reg_category, ev.id AS evidence_id, " +
            "ev.source_url AS source_url, ev.quote AS quote, ev.effective_date AS effective_date",
          cypher_params: {
            itinerary_id: itineraryId,
            traveler_id: travelerId,
            rule_id: String(winner.rule_id),
            leg_order: cp.leg_order,
            airport: cp.airport,
            airline: cp.airline,
            reg_category: exp.reg_category,
            placement: cpPlacement,
          },
        },
        _cp: cp,
        _winner: winner,
      });

      if (isSched1 && ukMissingFields.length > 0) {
        const coexistFields = ukMissingFields.filter(
          (f) =>
            f !== "home_office_licence_and_exceptional_circumstances" &&
            f !== "three_month_calendar_limit_reached_or_exceeded"
        );
        if (coexistFields.length > 0) {
          matrixCounts.applicable += 1;
          matrixCounts.needs_verification += 1;
          decisions.push({
            decision_id: `${decId}::fact_verification`,
            checkpoint_id: `${cpId}::fact_verification`,
            packed_unit_id: exp.packed_unit_id,
            item_id: exp.item_id,
            component_id: exp.component_id,
            name: exp.name,
            bag_id: exp.bag_id,
            placement: cpPlacement,
            reg_category: exp.reg_category,
            unit_value: exp.unit_value ?? null,
            leg_order: cp.leg_order,
            airport: cp.airport,
            airline: cp.airline,
            flight_no: cp.flight_no ?? null,
            checkpoint_type: cp.checkpoint_type ?? null,
            transit_mode: cp.transit_mode ?? null,
            recheck_baggage: cp.recheck_baggage ?? false,
            enforces_scope: winScope,
            domain: winnerDomain,
            jurisdiction_code: "UK",
            jurisdiction_labels: ["Country"],
            depth: winner.depth !== null && winner.depth !== undefined ? Number(winner.depth) : null,
            agg_scope: String(winner.agg_scope),
            action: ACTION_VERIFY_OFFICIAL_PORTAL,
            rule_id: null,
            evidence_id: null,
            source: "VERIFY_OFFICIAL_PORTAL",
            override_mode: null,
            notes: `Coexisting missing/invalid traveler or supply facts require verification (${coexistFields.join(", ")}).`,
            evidence: [],
            advisories: cpAdvisories,
            decisive_edges: [],
            triggered_facts: trigFacts,
            matched_rule: null,
            candidate_rules_compared: comparedCandidates,
            selection_reason: "Schedule 1 licence requirement preserved alongside coexisting missing/invalid facts.",
            missing_evidence_reasons: ukMissingReasons,
            missing_facts: {
              missing_fields: coexistFields,
              airports: [cp.airport],
              airlines: [cp.airline],
              reg_category: exp.reg_category,
              placement: cpPlacement,
              unit_value: exp.unit_value ?? null,
              reason: ukMissingReasons.join("; "),
            },
            official_portals: portalsForTrip,
            provenance_trace: null,
            _cp: cp,
            _winner: winner,
          });
        }
      }

      if (isUkMed && cpPlacement === "checked") {
        let supAction;
        let supRule;
        let supEvId;
        let supNotes;
        let supMissingReasons = [];
        let supMissingFacts = null;
        let supPortals = null;
        if (String(exp.drug_schedule || "").toLowerCase() === "schedule_1") {
          supAction = ACTION_PRE_APPROVAL_REQUIRED;
          supRule = "uk_med_carry_schedule_1";
          supEvId = "ev_uk_controlled_drugs_schedule_1";
          supNotes = "GOV.UK / Home Office DFLU: Schedule 1 controlled drugs require a specific DFLU licence (in addition to hand-luggage placement).";
        } else if (ukMissingFields.length > 0) {
          const isGe90 = exp.unit_value !== null && exp.unit_value !== undefined && Number(exp.unit_value) >= 90.0;
          supAction = ACTION_VERIFY_OFFICIAL_PORTAL;
          supRule = isGe90 ? "uk_med_carry_gt_90d" : null;
          supEvId = isGe90 ? "ev_uk_controlled_drugs_gt_90d" : null;
          supNotes = `Separate UK supply/documentation check requires verification (${ukMissingReasons.join("; ")}).`;
          supMissingReasons = ukMissingReasons;
          supMissingFacts = ukMissingFactsObj;
          supPortals = portalsForTrip;
        } else {
          supAction = ACTION_DOCUMENTATION_REQUIRED;
          supRule = "uk_med_carry_le_90d";
          supEvId = "ev_uk_controlled_drugs_le_90d";
          supNotes = "GOV.UK / Misuse of Drugs Regulations 2001: Eligible personal supply <3 months requires prescription or prescriber letter (in addition to moving to hand luggage).";
        }
        let supHistoricalUnknown = false;
        let supEvidence = supRule && supEvId
          ? execCypher(
              "MATCH (r:RuleTier {id:$rule_id})-[:BACKED_BY]->(e:Evidence {id:$evidence_id}) " +
              "WHERE r.verified = true AND e.provenance_tier IN ['primary_excerpt', 'verified_exception'] " +
              "RETURN e.id AS evidence_id, e.source_url AS source_url, e.quote AS quote, " +
              "e.effective_date AS effective_date, e.provenance_tier AS provenance_tier, " +
              "e.exact_quote AS exact_quote, e.policy_summary AS policy_summary, " +
              "e.publisher AS publisher, e.quote_locator AS quote_locator, " +
              "e.verification_status AS verification_status, e.last_checked_at AS last_checked_at, " +
              "e.retrieved_at AS retrieved_at, e.snapshot_sha256 AS snapshot_sha256, e.date_basis AS date_basis",
              { rule_id: supRule, evidence_id: supEvId }
            ).rows
          : [];
        if (supEvidence.length && tripDate) {
          const ev = supEvidence[0];
          const effective = String(ev.effective_date || "").trim();
          const checked = String(ev.last_checked_at || "").trim().slice(0, 10);
          if (["", "Unknown", "None"].includes(effective) &&
              (!/^\d{4}-\d{2}-\d{2}$/.test(checked) || String(tripDate).slice(0, 10) < checked)) {
            supHistoricalUnknown = true;
            supEvidence = [];
          }
        }
        if (supAction !== ACTION_VERIFY_OFFICIAL_PORTAL && supEvidence.length === 0) {
          supAction = ACTION_VERIFY_OFFICIAL_PORTAL;
          supNotes = supHistoricalUnknown
            ? "The UK supply guidance snapshot does not establish applicability on the trip date."
            : "Separate UK supply obligation has no authoritative linked evidence.";
          supMissingReasons = [supHistoricalUnknown ? "temporal_scope_unknown" : "missing_supply_rule_evidence"];
          supMissingFacts = { missing_fields: supMissingReasons, reason: supNotes };
          supPortals = portalsForTrip;
          supRule = null;
          supEvId = null;
        } else if (supEvidence.length === 0) {
          supRule = null;
          supEvId = null;
        }
        matrixCounts.applicable += 1;
        if (supAction === ACTION_VERIFY_OFFICIAL_PORTAL) matrixCounts.needs_verification += 1;
        else matrixCounts.decided += 1;
        decisions.push({
          decision_id: `${decId}::supply_obligation`,
          checkpoint_id: `${cpId}::supply_obligation`,
          packed_unit_id: exp.packed_unit_id,
          item_id: exp.item_id,
          component_id: exp.component_id,
          name: exp.name,
          bag_id: exp.bag_id,
          placement: cpPlacement,
          reg_category: exp.reg_category,
          unit_value: exp.unit_value ?? null,
          leg_order: cp.leg_order,
          airport: cp.airport,
          airline: cp.airline,
          flight_no: cp.flight_no ?? null,
          checkpoint_type: cp.checkpoint_type ?? null,
          transit_mode: cp.transit_mode ?? null,
          recheck_baggage: cp.recheck_baggage ?? false,
          enforces_scope: winScope,
          domain: winnerDomain,
          jurisdiction_code: "UK",
          jurisdiction_labels: ["Country"],
          depth: winner.depth !== null && winner.depth !== undefined ? Number(winner.depth) : null,
          agg_scope: String(winner.agg_scope),
          action: supAction,
          rule_id: supRule,
          evidence_id: supEvId,
          source: "UK",
          override_mode: null,
          notes: supNotes,
          evidence: supEvidence,
          advisories: cpAdvisories,
          decisive_edges: [],
          triggered_facts: trigFacts,
          matched_rule: null,
          candidate_rules_compared: comparedCandidates,
          selection_reason:
            "Checked UK controlled medication triggers both a hand-luggage placement ban and a separate supply documentation/verification obligation.",
          missing_evidence_reasons: supMissingReasons,
          missing_facts: supMissingFacts,
          official_portals: supPortals,
          provenance_trace: null,
          _cp: cp,
          _winner: winner,
        });
      }

      for (const domWin of candidates) {
        if (temporalVerification(domWin, tripDate)) continue;
        // An unverified liquid limit cannot become a ban through aggregation.
        if (exp.reg_category === "liquid_aerosol_gel") continue;
        const maxAggVal = domWin.max_agg_val;
        const maxQty = domWin.max_qty_per_person;
        if (
          (maxAggVal === null || maxAggVal === undefined) &&
          (maxQty === null || maxQty === undefined)
        ) {
          continue;
        }

        const aggScope = String(domWin.agg_scope);
        const subtypeKey = domWin.item_subtype ?? null;
        let gkey;
        if (aggScope === "per_leg_bag") {
          gkey = [cp.leg_order, exp.bag_id, exp.reg_category, cpPlacement, subtypeKey];
        } else if (aggScope === "per_leg_person") {
          gkey = [cp.leg_order, travelerId, exp.reg_category, cpPlacement, subtypeKey];
        } else if (aggScope === "per_customs_entry") {
          const entryAp = cp.customs_entry_airport || cp.airport;
          gkey = [entryAp, travelerId, exp.reg_category, cpPlacement, subtypeKey];
        } else {
          gkey = [itineraryId, travelerId, exp.reg_category, cpPlacement, subtypeKey];
        }

        const ruleIdStr = String(domWin.rule_id);
        const bkey = `${aggScope}|${JSON.stringify(gkey)}|${ruleIdStr}`;
        if (!aggBuckets.has(bkey)) {
          aggBuckets.set(bkey, {
            agg_scope: aggScope,
            group_key: gkey,
            reg_category: exp.reg_category,
            placement: cpPlacement,
            rule_id: ruleIdStr,
            source: domWin.source,
            max_agg_val: maxAggVal,
            max_qty_per_person: maxQty,
            qty_exceed_action: domWin.qty_exceed_action || ACTION_BAN,
            aggregate_spares_across_tiers: Boolean(domWin.aggregate_spares_across_tiers),
            aggregate_spares_in_tier: Boolean(domWin.aggregate_spares_in_tier),
            min_val: domWin.min_val,
            max_val: domWin.max_val,
            seen_units: new Set(),
            decision_indices: [],
            total_qty: 0,
            total_val: 0.0,
          });
        }

        const bucket = aggBuckets.get(bkey);
        bucket.decision_indices.push(decIdx);
        const unitSig = `${exp.packed_unit_id}|${exp.component_id ?? ""}`;
        if (!bucket.seen_units.has(unitSig)) {
          bucket.seen_units.add(unitSig);
          if (bucket.aggregate_spares_in_tier) {
            bucket.total_qty = exposures
              .filter((other) => other.reg_category === exp.reg_category && other.placement === cpPlacement &&
                ["spare", "detached"].includes(other.battery_state) && other.unit_value != null &&
                Number(other.unit_value) > bucket.min_val && Number(other.unit_value) <= bucket.max_val)
              .reduce((total, other) => total + Number(other.qty), 0);
          } else if (bucket.aggregate_spares_across_tiers) {
            bucket.total_qty = exposures
              .filter((other) => other.reg_category === exp.reg_category && other.placement === cpPlacement && ["spare", "detached"].includes(other.battery_state))
              .reduce((total, other) => total + Number(other.qty), 0);
          } else {
            bucket.total_qty += exp.qty;
          }
          if (exp.unit_value !== null && exp.unit_value !== undefined) {
            bucket.total_val += exp.qty * Number(exp.unit_value);
          }
        }
      }
    }
  }

  if (checkpoints.length === 0) {
    for (const exp of exposures) {
      decisions.push({
        packed_unit_id: exp.packed_unit_id,
        item_id: exp.item_id,
        component_id: exp.component_id,
        name: exp.name,
        bag_id: exp.bag_id,
        placement: exp.placement,
        reg_category: exp.reg_category,
        unit_value: exp.unit_value ?? null,
        leg_order: null,
        airport: null,
        airline: null,
        flight_no: null,
        checkpoint_type: null,
        transit_mode: null,
        recheck_baggage: null,
        enforces_scope: "all",
        domain: "none",
        jurisdiction_code: null,
        depth: null,
        agg_scope: "per_leg_bag",
        action: ACTION_VERIFY_OFFICIAL_PORTAL,
        rule_id: null,
        source: null,
        override_mode: null,
        notes: "Itinerary has no flight legs; official verification required.",
        evidence: [],
        advisories: [],
        decisive_edges: [],
        missing_facts: {
          missing_fields: ["flight_legs"],
          airports: itineraryAirports,
          airlines: itineraryAirlines,
          reg_category: exp.reg_category,
          placement: exp.placement,
          unit_value: exp.unit_value ?? null,
          reason: "No flight legs configured in itinerary.",
        },
        official_portals: portalsForTrip,
      });
    }
  }

  const aggregationViolations = [];
  for (const bucket of aggBuckets.values()) {
    const maxQty = bucket.max_qty_per_person;
    const maxVal = bucket.max_agg_val;
    const qtyExceeded =
      maxQty !== null && maxQty !== undefined && bucket.total_qty > Number(maxQty);
    const valExceeded =
      maxVal !== null && maxVal !== undefined && bucket.total_val > Number(maxVal);

    if (qtyExceeded || valExceeded) {
      const violationAction = valExceeded ? ACTION_BAN : bucket.qty_exceed_action;
      const parts = [];
      if (valExceeded) {
        parts.push(
          `Aggregate ${bucket.reg_category} value ${bucket.total_val} exceeds ${bucket.agg_scope} limit ${maxVal}.`
        );
      }
      if (qtyExceeded) {
        parts.push(
          `Aggregate ${bucket.reg_category} quantity ${bucket.total_qty} exceeds ${bucket.agg_scope} limit ${maxQty}.`
        );
      }
      const violationNote = parts.join(" ");

      for (const idx of bucket.decision_indices) {
        const dec = decisions[idx];
        if (ACTION_SEVERITY[violationAction] > (ACTION_SEVERITY[dec.action] ?? 0)) {
          dec.action = violationAction;
          if ((!dec.decisive_edges || dec.decisive_edges.length === 0) && dec._cp && dec._winner) {
            dec.decisive_edges = buildDecisiveEdges(dec._cp, dec._winner, String(dec.domain));
          }
        }
        dec.notes = dec.notes ? `${dec.notes} ${violationNote}`.trim() : violationNote;
      }

      aggregationViolations.push({
        agg_scope: bucket.agg_scope,
        group_key: bucket.group_key,
        reg_category: bucket.reg_category,
        placement: bucket.placement,
        rule_id: bucket.rule_id,
        source: bucket.source,
        total_qty: bucket.total_qty,
        max_qty_per_person: maxQty,
        total_val: bucket.total_val,
        max_agg_val: maxVal,
        action: violationAction,
        notes: violationNote,
      });
    }
  }

  const bagConstraintViolations = [];
  const bagConstraintAdvisories = [];
  if (queries.check_bag_incompatibilities) {
    const incRes = execCypher(queries.check_bag_incompatibilities, { traveler_id: travelerId });
    for (const row of incRes.rows || []) {
      const ctype = String(row.constraint_type || "advisory").toLowerCase();
      const hasOfficialEvidence = Boolean(
        ctype === "official_rule" &&
          row.evidence_id &&
          row.source_url &&
          row.jurisdiction_code &&
          row.effective_date
      );
      const rowAction = hasOfficialEvidence
        ? ACTION_BAN
        : ctype === "user_preference"
          ? "packing_preference_conflict"
          : ACTION_ADVISORY;
      const entry = {
        bag_id: row.bag_id,
        bag_type: row.bag_type,
        unit_1_id: row.unit_1_id,
        item_1_id: row.item_1_id,
        item_1_name: row.item_1_name,
        unit_2_id: row.unit_2_id,
        item_2_id: row.item_2_id,
        item_2_name: row.item_2_name,
        incompatible_reg_category: row.incompatible_reg_category,
        constraint_type: ctype,
        evidence_id: row.evidence_id ?? null,
        source_url: row.source_url ?? null,
        jurisdiction_code: row.jurisdiction_code ?? null,
        effective_date: row.effective_date ?? null,
        scope: row.scope ?? null,
        action: rowAction,
        is_official_prohibition: hasOfficialEvidence,
        reason: row.reason,
      };
      if (hasOfficialEvidence) {
        bagConstraintViolations.push(entry);
      } else {
        bagConstraintAdvisories.push(entry);
      }
    }
  }

  const requiresViolations = [];
  if (queries.check_requires_dependencies) {
    const reqRes = execCypher(queries.check_requires_dependencies, { traveler_id: travelerId });
    for (const row of reqRes.rows || []) {
      requiresViolations.push({
        bag_id: row.bag_id,
        packed_unit_id: row.packed_unit_id,
        item_id: row.item_id,
        item_name: row.item_name,
        required_id: row.required_id,
        required_name: row.required_name,
        action: "inoperable_dependency",
        reason: row.reason,
      });
    }
  }

  const topDecisiveEdges = [];
  const seenEdgeKeys = new Set();
  for (const dec of decisions) {
    delete dec._cp;
    delete dec._winner;
    for (const edge of dec.decisive_edges || []) {
      const ek = `${edge.edge_type || ""}|${edge.label || ""}`;
      if (!seenEdgeKeys.has(ek)) {
        seenEdgeKeys.add(ek);
        topDecisiveEdges.push(edge);
      }
    }
  }
  for (const bcv of bagConstraintViolations) {
    const lbl = `(${bcv.item_1_name}) -[:INCOMPATIBLE_WITH]-> (${bcv.incompatible_reg_category} in ${bcv.bag_type})`;
    const ek = `INCOMPATIBLE_WITH|${lbl}`;
    if (!seenEdgeKeys.has(ek)) {
      seenEdgeKeys.add(ek);
      topDecisiveEdges.push({ edge_type: "INCOMPATIBLE_WITH", label: lbl });
    }
  }
  for (const rv of requiresViolations) {
    const lbl = `(${rv.item_name}) -[:REQUIRES]-> (${rv.required_name}) [MISSING]`;
    const ek = `REQUIRES|${lbl}`;
    if (!seenEdgeKeys.has(ek)) {
      seenEdgeKeys.add(ek);
      topDecisiveEdges.push({ edge_type: "REQUIRES", label: lbl });
    }
  }

  const allActions = [
    ...decisions.map((d) => d.action),
    ...aggregationViolations.map((v) => v.action),
    ...bagConstraintViolations.map((v) => v.action),
    ...unresolvedItems.map((u) => u.action),
  ];

  const pendingApprovals = [];
  const pendingVerifications = [];
  const unresolvedObligations = [];
  for (const d of decisions) {
    const act = d.action;
    if (act === ACTION_ALLOW) continue;
    const ob = {
      decision_id: d.decision_id ?? null,
      checkpoint_id: d.checkpoint_id ?? null,
      leg_order: d.leg_order ?? null,
      airport: d.airport ?? null,
      airline: d.airline ?? null,
      checkpoint_type: d.checkpoint_type ?? null,
      enforces_scope: d.enforces_scope ?? null,
      packed_unit_id: d.packed_unit_id ?? null,
      item_id: d.item_id ?? null,
      component_id: d.component_id ?? null,
      name: d.name,
      bag_id: d.bag_id ?? null,
      placement: d.placement,
      action: act,
      rule_id: d.rule_id ?? null,
      evidence_id: d.evidence_id ?? null,
    };
    unresolvedObligations.push(ob);
    if (act === ACTION_AIRLINE_APPROVAL || act === ACTION_PRE_APPROVAL_REQUIRED) {
      pendingApprovals.push(ob);
    } else if (act === ACTION_VERIFY_OFFICIAL_PORTAL) {
      pendingVerifications.push({
        ...ob,
        missing_evidence_reasons: d.missing_evidence_reasons || [],
        missing_facts: d.missing_facts || null,
        official_portals: d.official_portals || [],
      });
    }
  }
  for (const u of unresolvedItems) {
    const vopOb = {
      decision_id: u.decision_id ?? null,
      checkpoint_id: u.checkpoint_id ?? null,
      leg_order: null,
      airport: null,
      airline: null,
      checkpoint_type: "unresolved_item",
      enforces_scope: "all",
      packed_unit_id: u.packed_unit_id,
      item_id: null,
      component_id: null,
      name: u.unresolved_query,
      bag_id: u.bag_id,
      placement: u.placement,
      action: ACTION_VERIFY_OFFICIAL_PORTAL,
      rule_id: null,
      evidence_id: null,
      missing_evidence_reasons: u.missing_evidence_reasons || [],
      missing_facts: u.missing_facts || null,
      official_portals: u.official_portals || [],
    };
    pendingVerifications.push(vopOb);
    unresolvedObligations.push(vopOb);
  }

  return {
    itinerary_id: itineraryId,
    traveler_id: travelerId,
    overall_action: maxAction(allActions),
    legs,
    decisions,
    pending_approvals: pendingApprovals,
    pending_verifications: pendingVerifications,
    unresolved_obligations: unresolvedObligations,
    decisive_edges: topDecisiveEdges,
    triggered_scopes: triggeredScopes,
    aggregation_violations: aggregationViolations,
    bag_constraint_violations: bagConstraintViolations,
    bag_constraint_advisories: bagConstraintAdvisories,
    requires_violations: requiresViolations,
    advisories: allAdvisories,
    checkpoint_matrix: matrixCounts,
    unresolved_items: unresolvedItems,
    elapsed_ms: Math.round((performance.now() - t0) * 100) / 100,
  };
}

/**
 * Split a removable component or move a whole PackedUnit across traveler bags.
 * Enforces identical validation guards as Python src/engine/engine.py.
 */
export function applySplitPack(
  execCypher,
  queries,
  { mode, packedUnitId, targetBagId, componentId = null, splitQty = null }
) {
  if (!SPLIT_PACK_MODES.includes(mode)) {
    throw new Error(`Invalid Split-Pack mode '${mode}'. Expected one of: split, move.`);
  }
  if (!packedUnitId || !targetBagId) {
    throw new Error("Both packed_unit_id and target_bag_id are required.");
  }

  const ctxRows = runNamed(execCypher, queries, "check_split_pack_context", {
    packed_unit_id: packedUnitId,
    target_bag_id: targetBagId,
  });
  if (ctxRows.length === 0) {
    return {
      status: "error",
      mode,
      packed_unit_id: packedUnitId,
      target_bag_id: targetBagId,
      error: "packed_unit_id or target_bag_id not found for the same traveler.",
    };
  }

  const ctx = ctxRows[0];
  const sourceBagId = String(ctx.source_bag_id);
  const unitQty = Number(ctx.unit_qty);

  if (mode === "move") {
    runNamed(execCypher, queries, "execute_move_packed_unit", {
      packed_unit_id: packedUnitId,
      target_bag_id: targetBagId,
    });
    return {
      status: "ok",
      mode: "move",
      packed_unit_id: packedUnitId,
      source_bag_id: sourceBagId,
      target_bag_id: targetBagId,
    };
  }

  if (unitQty !== 1) {
    return {
      status: "error",
      mode: "split",
      packed_unit_id: packedUnitId,
      source_bag_id: sourceBagId,
      target_bag_id: targetBagId,
      component_id: componentId,
      error: `split mode requires PackedUnit qty = 1; found qty=${unitQty}.`,
    };
  }

  if (!componentId) {
    throw new Error("component_id is required when mode='split'.");
  }
  const qtyNum = Number(splitQty ?? 1);
  if (!Number.isInteger(qtyNum) || qtyNum < 1) {
    return {
      status: "error",
      mode: "split",
      packed_unit_id: packedUnitId,
      target_bag_id: targetBagId,
      component_id: componentId,
      error: `split_qty (${splitQty}) must be an integer >= 1.`,
    };
  }

  const compRows = runNamed(execCypher, queries, "get_component_for_split", {
    packed_unit_id: packedUnitId,
    component_id: componentId,
  });
  if (compRows.length === 0) {
    return {
      status: "error",
      mode: "split",
      packed_unit_id: packedUnitId,
      target_bag_id: targetBagId,
      component_id: componentId,
      error: `Component '${componentId}' not found on packed_unit '${packedUnitId}'.`,
    };
  }

  const comp = compRows[0];
  if (!comp.removable) {
    return {
      status: "error",
      mode: "split",
      packed_unit_id: packedUnitId,
      target_bag_id: targetBagId,
      component_id: componentId,
      error: `Component '${componentId}' is not removable; use mode='move' instead.`,
    };
  }

  const remainingQty = Number(comp.remaining_qty);
  if (qtyNum < 1 || qtyNum > remainingQty) {
    return {
      status: "error",
      mode: "split",
      packed_unit_id: packedUnitId,
      target_bag_id: targetBagId,
      component_id: componentId,
      error: `split_qty (${qtyNum}) must be between 1 and remaining_qty (${remainingQty}).`,
    };
  }

  const childId = newId(`${packedUnitId}_sub`);
  runNamed(execCypher, queries, "execute_split_component", {
    packed_unit_id: packedUnitId,
    component_id: componentId,
    target_bag_id: targetBagId,
    child_id: childId,
    split_qty: qtyNum,
    unit_value: comp.unit_value ?? null,
  });

  return {
    status: "ok",
    mode: "split",
    packed_unit_id: packedUnitId,
    source_bag_id: sourceBagId,
    target_bag_id: targetBagId,
    child_packed_unit_id: childId,
    component_id: componentId,
    split_qty: qtyNum,
    remaining_qty: remainingQty - qtyNum,
  };
}

/**
 * Register a learned RuleTier and/or Item backed by an Evidence node.
 */
export function registerRuleWithEvidence(
  execCypher,
  queries,
  { evidence, verify = false, ruleSpec = null, itemSpec = null }
) {
  if (!evidence || typeof evidence !== "object") {
    throw new Error("evidence object is required.");
  }
  const sourceUrl = String(evidence.source_url ?? "").trim();
  const quote = String(evidence.quote ?? "").trim();
  if (!sourceUrl || !quote) {
    throw new Error("evidence.source_url and evidence.quote must be non-empty strings.");
  }
  if (!ruleSpec && !itemSpec) {
    throw new Error("At least one of rule_spec or item_spec must be provided.");
  }

  if (ruleSpec) {
    if (!PLACEMENT_VALUES.includes(ruleSpec.placement)) {
      throw new Error(`Invalid placement '${ruleSpec.placement}'.`);
    }
    if (!AGG_SCOPE_VALUES.includes(ruleSpec.agg_scope)) {
      throw new Error(`Invalid agg_scope '${ruleSpec.agg_scope}'.`);
    }
    if (!ENFORCES_SCOPE_VALUES.includes(ruleSpec.enforces_scope)) {
      throw new Error(`Invalid enforces_scope '${ruleSpec.enforces_scope}'.`);
    }
    if (!RULE_ACTION_VALUES.includes(ruleSpec.action)) {
      throw new Error(`Invalid rule action '${ruleSpec.action}'.`);
    }
    const jRows = execCypher("MATCH (j:Jurisdiction {code: $code}) RETURN j.code AS code", {
      code: String(ruleSpec.jurisdiction_code),
    }).rows;
    if (jRows.length === 0) {
      throw new Error(`Jurisdiction '${ruleSpec.jurisdiction_code}' not found in graph.`);
    }
    const rcRows = execCypher("MATCH (rc:RegCategory {code: $code}) RETURN rc.code AS code", {
      code: String(ruleSpec.reg_category),
    }).rows;
    if (rcRows.length === 0) {
      throw new Error(`RegCategory '${ruleSpec.reg_category}' not found in graph.`);
    }
  }

  const evidenceId = newId("ev");
  const learnedAt = new Date().toISOString();
  // Learning time is not the date when a policy entered into force.
  const effectiveDate = String(evidence.effective_date || "Unknown");
  const overrideMode = verify ? OVERRIDE_MODE_EXCEPTION : null;
  let createdRuleId = null;
  let createdItemId = null;

  runNamed(execCypher, queries, "create_evidence", {
    evidence_id: evidenceId,
    source_url: sourceUrl,
    quote,
    effective_date: effectiveDate,
    provenance_tier: String(evidence.provenance_tier || "primary_excerpt"),
    learned_at: learnedAt,
  });

  if (ruleSpec) {
    createdRuleId = String(ruleSpec.id || newId("rule_learned"));
    runNamed(execCypher, queries, "create_learned_rule", {
      jurisdiction_code: String(ruleSpec.jurisdiction_code),
      reg_category: String(ruleSpec.reg_category),
      evidence_id: evidenceId,
      rule_id: createdRuleId,
      placement: String(ruleSpec.placement),
      agg_scope: String(ruleSpec.agg_scope),
      min_val: ruleSpec.min_val ?? null,
      max_val: ruleSpec.max_val ?? null,
      is_catch_all: Boolean(ruleSpec.is_catch_all),
      action: String(ruleSpec.action),
      max_qty_per_person: ruleSpec.max_qty_per_person ?? null,
      max_agg_val: ruleSpec.max_agg_val ?? null,
      source: AGENT_LEARNED_SOURCE,
      verified: Boolean(verify),
      override_mode: overrideMode,
      notes: ruleSpec.notes ?? null,
      enforces_scope: String(ruleSpec.enforces_scope),
    });
  }

  if (itemSpec) {
    createdItemId = String(itemSpec.id || newId("item_learned"));
    runNamed(execCypher, queries, "create_learned_item", {
      reg_category: String(itemSpec.reg_category),
      evidence_id: evidenceId,
      item_id: createdItemId,
      name: String(itemSpec.name),
      category: String(itemSpec.category || "learned"),
      description: String(itemSpec.description || itemSpec.name),
      aliases: Array.isArray(itemSpec.aliases) ? itemSpec.aliases : [],
      source: AGENT_LEARNED_SOURCE,
      verified: Boolean(verify),
    });
  }

  return {
    status: "ok",
    evidence_id: evidenceId,
    verified: Boolean(verify),
    override_mode: overrideMode,
    created_rule_id: createdRuleId,
    created_item_id: createdItemId,
  };
}

/**
 * Hydrate the canonical demo trip (PEK -> SIN recheck -> LHR) using queries.json
 * when the loaded .rl seed contains no Traveler / PackedUnit session nodes.
 */
export function hydrateDemoTrip(execCypher, queries) {
  const resolveOne = (q) => {
    const exact = runNamed(execCypher, queries, "resolve_item_exact", { query: q });
    if (exact.length > 0) return exact[0].item_id;
    const ft = runNamed(execCypher, queries, "resolve_item_fulltext", { query: q, limit: 1 });
    if (ft.length > 0) return ft[0].item_id;
    return null;
  };

  const itineraryId = "itin_pek_sin_lhr";
  const travelerId = "trav_demo";

  runNamed(execCypher, queries, "cleanup_itinerary_legs", { itinerary_id: itineraryId });
  runNamed(execCypher, queries, "cleanup_traveler_scope", { traveler_id: travelerId });

  runNamed(execCypher, queries, "upsert_itinerary_and_traveler", {
    itinerary_id: itineraryId,
    itinerary_name: "Beijing (PEK) -> Singapore (SIN Recheck) -> London (LHR)",
    traveler_id: travelerId,
    traveler_name: "Demo Traveler",
    residency_status: "non_uk_resident",
    prescription_origin: "foreign_prescriber",
  });

  runNamed(execCypher, queries, "create_flight_leg", {
    itinerary_id: itineraryId,
    leg_id: `${itineraryId}_leg_1`,
    leg_order: 1,
    flight_no: "CA975",
    origin: "PEK",
    destination: "SIN",
    airline: "CA",
  });
  runNamed(execCypher, queries, "create_flight_leg", {
    itinerary_id: itineraryId,
    leg_id: `${itineraryId}_leg_2`,
    leg_order: 2,
    flight_no: "SQ322",
    origin: "SIN",
    destination: "LHR",
    airline: "SQ",
  });
  runNamed(execCypher, queries, "create_transit", {
    from_leg_id: `${itineraryId}_leg_1`,
    to_leg_id: `${itineraryId}_leg_2`,
    transit_id: `${itineraryId}_tr_1`,
    mode: "airside",
    recheck_baggage: true,
    recheck_unknown: false,
    traveler_enters_country: null,
    medication_enters_country: null,
  });

  runNamed(execCypher, queries, "create_bag", {
    traveler_id: travelerId,
    bag_id: "bag_demo_carry",
    bag_type: "carry_on",
  });
  runNamed(execCypher, queries, "create_bag", {
    traveler_id: travelerId,
    bag_id: "bag_demo_checked",
    bag_type: "checked",
  });

  const demoItems = [
    { item_id: "spare_drone_bat_77wh", bag_id: "bag_demo_checked", qty: 1, unit_value: 77.0, id: "trav_demo_pu_spare_bat" },
    { query: "drone", bag_id: "bag_demo_carry", qty: 1, unit_value: null, id: "trav_demo_pu_drone" },
    { query: "120ml liquid", bag_id: "bag_demo_carry", qty: 1, unit_value: 120.0, id: "trav_demo_pu_liquid" },
    { query: "power bank", bag_id: "bag_demo_carry", qty: 1, unit_value: 74.0, id: "trav_demo_pu_pbank" },
    { query: "prescription painkiller", bag_id: "bag_demo_carry", qty: 1, unit_value: 14.0, drug_schedule: "schedule_2", substance_class: "controlled_psychotropic", id: "trav_demo_pu_meds" },
  ];

  for (const item of demoItems) {
    const itemId = item.item_id || resolveOne(item.query);
    if (itemId) {
      runNamed(execCypher, queries, "create_packed_unit_item", {
        bag_id: item.bag_id,
        item_id: itemId,
        packed_unit_id: item.id,
        qty: item.qty,
        unit_value: item.unit_value,
        drug_schedule: item.drug_schedule ?? null,
        prescription_origin: item.prescription_origin ?? null,
        supply_start_date: item.supply_start_date ?? null,
        supply_end_date: item.supply_end_date ?? null,
        substance_class: item.substance_class ?? null,
      });
    }
  }

  return { itineraryId, travelerId };
}

/**
 * Query available Airports (with Country/Bloc), Airlines, and Catalog Items from WASM.
 */
export function getCatalogAndTopologyOptions(execCypher) {
  const airports = execCypher(
    `MATCH (a:Airport)-[:IN_COUNTRY]->(co:Country)
     OPTIONAL MATCH (co)-[:IN_BLOC]->(bl:Bloc)
     RETURN a.code AS code, a.name AS name, co.code AS country, bl.code AS bloc
     ORDER BY a.code`
  ).rows;

  const airlines = execCypher(
    `MATCH (al:Airline)
     RETURN al.code AS code, al.name AS name
     ORDER BY al.code`
  ).rows;

  const items = execCypher(
    `MATCH (i:Item)
     OPTIONAL MATCH (i)-[:CONTAINS_COMPONENT]->(c:Component)
     RETURN i.id AS id,
            i.name AS name,
            i.category AS category,
            i.default_unit_value AS default_unit_value,
            count(c) AS component_count
     ORDER BY i.category, i.name`
  ).rows;

  return { airports, airlines, items };
}

/**
 * Create a custom multi-leg Itinerary, Traveler, Bags, and optional initial PackedUnits.
 */
export function createCustomTrip(
  execCypher,
  queries,
  { itineraryName, travelerName = "Custom Traveler", legs, transits = [], items = [], residency_status = null, prescription_origin = null }
) {
  if (!Array.isArray(legs) || legs.length === 0) {
    throw new Error("At least one flight leg is required.");
  }
  const transitFields = ["mode", "recheck_baggage", "traveler_enters_country", "medication_enters_country"];
  const transitByLeg = new Map();
  function mergeTransit(order, facts) {
    if (order < 1 || order >= legs.length || !facts || typeof facts !== "object" || Array.isArray(facts)) {
      throw new Error(`Transit must connect adjacent legs; invalid from_leg_order ${order}.`);
    }
    const existing = transitByLeg.get(order) || {};
    for (const [key, value] of Object.entries(facts)) {
      if (!transitFields.includes(key)) throw new Error(`Unknown transit field ${key} for leg ${order}.`);
      if (key === "mode" && value != null && !["airside", "landside", "unknown"].includes(value)) {
        throw new Error(`Invalid transit mode for leg ${order}: ${value}.`);
      }
      if (key !== "mode" && value != null && typeof value !== "boolean") {
        throw new Error(`Transit ${key} for leg ${order} must be true, false, or null.`);
      }
      if (Object.hasOwn(existing, key) && existing[key] !== value) {
        throw new Error(`Conflicting transit facts for leg ${order}: ${key}.`);
      }
      existing[key] = value;
    }
    transitByLeg.set(order, existing);
  }
  legs.forEach((leg, index) => {
    const legFields = new Set([
      "leg_order", "flight_no", "origin", "destination", "airline", "origin_terminal",
      "transit_to_next", "transit_mode", "recheck_baggage",
      "traveler_enters_country", "medication_enters_country",
    ]);
    for (const key of Object.keys(leg)) {
      if (!legFields.has(key)) {
        const hint = key === "transit" ? "; did you mean 'transit_to_next'?" : ".";
        throw new Error(`Unknown key '${key}' in leg ${index + 1}${hint}`);
      }
    }
    if (leg.transit_to_next != null) mergeTransit(index + 1, leg.transit_to_next);
    const legacy = {};
    if (Object.hasOwn(leg, "transit_mode")) legacy.mode = leg.transit_mode;
    for (const field of transitFields.slice(1)) {
      if (Object.hasOwn(leg, field)) legacy[field] = leg[field];
    }
    if (Object.keys(legacy).length && index < legs.length - 1) mergeTransit(index + 1, legacy);
  });
  const seenTransitOrders = new Set();
  for (const transit of transits) {
    const { from_leg_order: from, to_leg_order: to, ...facts } = transit;
    if (!Number.isInteger(from) || to !== from + 1 || seenTransitOrders.has(from)) {
      throw new Error(`Transit for leg ${from} must connect to the next leg and must not be duplicated.`);
    }
    seenTransitOrders.add(from);
    mergeTransit(from, facts);
  }
  for (let idx = 0; idx < legs.length - 1; idx++) {
    const destAp = String(legs[idx].destination || "").trim().toUpperCase();
    const nextOrig = String(legs[idx + 1].origin || "").trim().toUpperCase();
    if (destAp !== nextOrig) {
      throw new Error(
        `Discontinuous itinerary: leg ${idx + 1} arrives at ${destAp}, but leg ${idx + 2} departs from ${nextOrig}.`
      );
    }
  }
  for (const [index, leg] of legs.entries()) {
    const known = execCypher(
      "MATCH (o:Airport {code:$origin}), (d:Airport {code:$destination}), (a:Airline {code:$airline}) RETURN o.code AS origin LIMIT 1",
      { origin: String(leg.origin), destination: String(leg.destination), airline: String(leg.airline) }
    ).rows;
    if (!known.length) {
      throw new Error(`Unknown airport or airline on leg ${index + 1}: ${leg.origin} → ${leg.destination} on ${leg.airline}.`);
    }
  }
  for (const item of items) {
    const qRaw = item.qty ?? 1;
    const qNum = Number(qRaw);
    if (!Number.isInteger(qNum) || qNum < 1) {
      throw new Error(`Item quantity must be a positive integer >= 1; got ${qRaw}.`);
    }
    if (item.unit_value !== null && item.unit_value !== undefined) {
      const uv = Number(item.unit_value);
      if (!Number.isFinite(uv) || uv < 0) {
        throw new Error(`Item unit_value must be a finite non-negative number; got ${item.unit_value}.`);
      }
    }
    if (item.item_id && !item.unresolved_query &&
        !execCypher("MATCH (i:Item {id:$id}) RETURN i.id AS id", { id: String(item.item_id) }).rows.length) {
      throw new Error(`Unknown catalog item ${item.item_id}.`);
    }
    const capacity = item.liquid_capacity_ml ?? item.container_capacity_ml ?? null;
    if (capacity !== null && (typeof capacity === "boolean" || !Number.isFinite(Number(capacity)) || Number(capacity) <= 0)) {
      throw new Error("liquid_capacity_ml must be a positive finite number");
    }
    if (item.battery_state != null) {
      if (!["installed", "spare", "detached", "unknown"].includes(item.battery_state)) {
        throw new Error("battery_state must be installed, spare, detached, unknown, or null.");
      }
      if (!item.item_id || item.unresolved_query) throw new Error("battery_state cannot be applied to an unresolved item.");
      if (runNamed(execCypher, queries, "get_item_components", { item_id: String(item.item_id) }).length) {
        throw new Error("battery_state applies to a directly packed item, not a device with components; use Split-Pack for removable components.");
      }
    }
  }

  const routeLabel = [legs[0].origin, ...legs.map((l) => l.destination)].join(" -> ");
  const finalName = String(itineraryName || "").trim() || `Custom (${routeLabel})`;
  const itineraryId = newId("itin_custom");
  const travelerId = newId("trav_custom");

  runNamed(execCypher, queries, "upsert_itinerary_and_traveler", {
    itinerary_id: itineraryId,
    itinerary_name: finalName,
    traveler_id: travelerId,
    traveler_name: travelerName,
    residency_status: residency_status ?? null,
    prescription_origin: prescription_origin ?? null,
  });

  for (let idx = 0; idx < legs.length; idx++) {
    const leg = legs[idx];
    const legId = `${itineraryId}_leg_${idx + 1}`;
    runNamed(execCypher, queries, "create_flight_leg", {
      itinerary_id: itineraryId,
      leg_id: legId,
      leg_order: idx + 1,
      flight_no: String(leg.flight_no || `${leg.airline}${100 + idx + 1}`).trim(),
      origin: String(leg.origin),
      destination: String(leg.destination),
      airline: String(leg.airline),
    });
    if (leg.origin_terminal != null) {
      const terminal = String(leg.origin_terminal).trim().toUpperCase().replace(/^T(?=\d)/, "");
      execCypher("MATCH (fl:FlightLeg {id:$id}) SET fl.origin_terminal=$terminal", { id: legId, terminal });
    }

    if (idx > 0) {
      const transit = transitByLeg.get(idx) || {};
      const rawRecheck = transit.recheck_baggage;
      const recheckUnknown = rawRecheck === null || rawRecheck === undefined;
      const tMode = transit.mode || "unknown";
      runNamed(execCypher, queries, "create_transit", {
        from_leg_id: `${itineraryId}_leg_${idx}`,
        to_leg_id: legId,
        transit_id: `${itineraryId}_tr_${idx}`,
        mode: tMode,
        recheck_baggage: recheckUnknown ? false : Boolean(rawRecheck),
        recheck_unknown: recheckUnknown,
        traveler_enters_country: transit.traveler_enters_country ?? null,
        medication_enters_country: transit.medication_enters_country ?? null,
      });
    }
  }

  const carryBagId = `${travelerId}_bag_carry`;
  const checkedBagId = `${travelerId}_bag_checked`;
  runNamed(execCypher, queries, "create_bag", {
    traveler_id: travelerId,
    bag_id: carryBagId,
    bag_type: "carry_on",
  });
  runNamed(execCypher, queries, "create_bag", {
    traveler_id: travelerId,
    bag_id: checkedBagId,
    bag_type: "checked",
  });

  for (const item of items) {
    const targetBagId = item.bag_type === "checked" ? checkedBagId : carryBagId;
    const puId = newId(`${travelerId}_pu`);
    if (item.item_id && !item.unresolved_query) {
      runNamed(execCypher, queries, "create_packed_unit_item", {
        bag_id: targetBagId,
        item_id: String(item.item_id),
        packed_unit_id: puId,
        qty: Number(item.qty || 1),
        unit_value: item.unit_value ?? null,
        drug_schedule: item.drug_schedule ?? null,
        prescription_origin: item.prescription_origin ?? null,
        supply_start_date: item.supply_start_date ?? null,
        supply_end_date: item.supply_end_date ?? null,
        substance_class: item.substance_class ?? null,
      });
      const rawCap = item.liquid_capacity_ml !== undefined && item.liquid_capacity_ml !== null ? item.liquid_capacity_ml : item.container_capacity_ml;
      const capacity = rawCap == null ? null : Number(rawCap);
      if (capacity !== null && (!Number.isFinite(capacity) || capacity <= 0 || typeof rawCap === "boolean")) throw new Error("liquid_capacity_ml must be a positive finite number");
      execCypher("MATCH (u:PackedUnit {id:$id}) SET u.liquid_profile=$profile, u.liquid_container_type=$container, u.liquid_capacity_ml=$capacity, u.battery_state=$battery_state", { id: puId, profile: item.liquid_profile ?? null, container: item.liquid_container_type ?? null, capacity, battery_state: item.battery_state ?? null });
    } else {
      runNamed(execCypher, queries, "create_packed_unit_unresolved", {
        bag_id: targetBagId,
        packed_unit_id: puId,
        qty: Number(item.qty || 1),
        unit_value: item.unit_value ?? null,
        unresolved_query: String(item.unresolved_query || item.item_query || "unknown"),
      });
    }
  }

  return {
    itineraryId,
    travelerId,
    carryBagId,
    checkedBagId,
  };
}

/**
 * Add a catalog Item or unresolved custom item into an existing TravelerBag.
 */
export function addItemToTravelerBag(
  execCypher,
  queries,
  {
    bagId,
    itemId = null,
    unresolvedQuery = null,
    qty = 1,
    unitValue = null,
    liquidCapacityMl = null,
    containerCapacityMl = null,
    liquidProfile = null,
    liquidContainerType = null,
    substanceClass = null,
    drugSchedule = null,
    batteryState = null,
  }
) {
  if (!bagId) {
    throw new Error("Target bag is required.");
  }
  if (batteryState != null) {
    if (!["installed", "spare", "detached", "unknown"].includes(batteryState)) {
      throw new Error("battery_state must be installed, spare, detached, unknown, or null.");
    }
    if (!itemId || unresolvedQuery) throw new Error("battery_state cannot be applied to an unresolved item.");
    if (runNamed(execCypher, queries, "get_item_components", { item_id: String(itemId) }).length) {
      throw new Error("battery_state applies to a directly packed item, not a device with components; use Split-Pack for removable components.");
    }
  }
  const qtyNum = Number(qty);
  if (!Number.isInteger(qtyNum) || qtyNum < 1) {
    throw new Error("Quantity must be an integer >= 1.");
  }

  const puId = newId("pu_added");
  const parsedVal =
    unitValue === null || unitValue === undefined || unitValue === ""
      ? null
      : Number(unitValue);
  const rawCap = liquidCapacityMl !== null && liquidCapacityMl !== undefined && liquidCapacityMl !== ""
    ? liquidCapacityMl
    : containerCapacityMl;
  const parsedCap =
    rawCap === null || rawCap === undefined || rawCap === ""
      ? null
      : Number(rawCap);
  if (parsedCap !== null && (!Number.isFinite(parsedCap) || parsedCap <= 0)) {
    throw new Error("Container capacity (ml) must be a positive finite number.");
  }

  if (itemId) {
    runNamed(execCypher, queries, "create_packed_unit_item", {
      bag_id: String(bagId),
      item_id: String(itemId),
      packed_unit_id: puId,
      qty: qtyNum,
      unit_value: Number.isFinite(parsedVal) ? parsedVal : null,
      drug_schedule: drugSchedule || null,
      prescription_origin: null,
      supply_start_date: null,
      supply_end_date: null,
      substance_class: substanceClass || null,
    });
    if (parsedCap !== null || liquidProfile || liquidContainerType || batteryState !== null) {
      execCypher(
        "MATCH (u:PackedUnit {id:$id}) SET u.liquid_profile=$profile, u.liquid_container_type=$container, u.liquid_capacity_ml=$capacity, u.battery_state=$battery_state",
        {
          id: puId,
          profile: liquidProfile || null,
          container: liquidContainerType || null,
          capacity: parsedCap,
          battery_state: batteryState,
        }
      );
    }
  } else {
    const qStr = String(unresolvedQuery || "").trim();
    if (!qStr) {
      throw new Error("Select a catalog item or enter a custom item name.");
    }
    runNamed(execCypher, queries, "create_packed_unit_unresolved", {
      bag_id: String(bagId),
      packed_unit_id: puId,
      qty: qtyNum,
      unit_value: Number.isFinite(parsedVal) ? parsedVal : null,
      unresolved_query: qStr,
    });
  }

  return { status: "ok", packed_unit_id: puId };
}

/**
 * Remove (drop) a PackedUnit (and any attached SUB_UNIT_OF children) from its TravelerBag.
 */
export function dropPackedUnit(execCypher, queries, { packedUnitId }) {
  if (!packedUnitId) {
    throw new Error("packedUnitId is required.");
  }
  const rows = runNamed(execCypher, queries, "execute_drop_packed_unit", {
    packed_unit_id: String(packedUnitId),
  });
  if (rows.length === 0) {
    return {
      status: "error",
      packed_unit_id: packedUnitId,
      error: `PackedUnit '${packedUnitId}' not found.`,
    };
  }
  return {
    status: "ok",
    packed_unit_id: String(rows[0].dropped_unit_id || packedUnitId),
  };
}

export function computeStateSnapshot(execCypher, itineraryId, travelerId) {
  const legsRows =
    execCypher(
      `MATCH (it:Itinerary {id: $iid})-[:HAS_LEG]->(fl:FlightLeg)
       OPTIONAL MATCH (fl)-[:DEPARTS]->(orig:Airport)
       OPTIONAL MATCH (fl)-[:ARRIVES]->(dest:Airport)
       OPTIONAL MATCH (fl)-[:OPERATED_BY]->(al:Airline)
       OPTIONAL MATCH (fl)-[:CONNECTS_VIA]->(tr:Transit)
       RETURN fl.leg_order AS leg_order, fl.flight_no AS flight_no, fl.origin_terminal AS origin_terminal,
              orig.code AS origin, dest.code AS destination, al.code AS airline,
              tr.mode AS transit_mode, tr.recheck_baggage AS recheck_baggage,
              tr.traveler_enters_country AS traveler_enters_country, tr.medication_enters_country AS medication_enters_country
       ORDER BY fl.leg_order`,
      { iid: itineraryId }
    ).rows || [];
  const holdsRows =
    execCypher(
      `MATCH (t:Traveler {id: $tid})-[:OWNS]->(b:TravelerBag)-[:HOLDS]->(u:PackedUnit)-[:INSTANCE_OF]->(target)
       OPTIONAL MATCH (u)-[:SUB_UNIT_OF]->(parent:PackedUnit)
       RETURN b.id AS bag_id, b.bag_type AS bag_type, u.id AS packed_unit_id,
              target.id AS target_id, u.qty AS qty, u.unit_value AS unit_value,
              COALESCE(u.battery_state, target.battery_state) AS battery_state,
              COALESCE(u.drug_schedule, target.drug_schedule) AS drug_schedule,
              COALESCE(u.substance_class, target.substance_class) AS substance_class,
              t.residency_status AS residency_status, COALESCE(u.prescription_origin, t.prescription_origin) AS prescription_origin,
              u.supply_start_date AS supply_start_date, u.supply_end_date AS supply_end_date,
              u.liquid_profile AS liquid_profile, u.liquid_container_type AS liquid_container_type,
              u.liquid_capacity_ml AS liquid_capacity_ml, parent.id AS parent_id
       ORDER BY b.id, u.id`,
      { tid: travelerId }
    ).rows || [];
  const rvRows =
    execCypher(
      `MATCH (r:RuleTier) WITH count(r) AS rules_count
       OPTIONAL MATCH (ev:Evidence)
       RETURN rules_count, count(ev) AS evidence_count, max(ev.effective_date) AS latest_eff`
    ).rows || [];
  const rv = rvRows[0] || { rules_count: 0, evidence_count: 0, latest_eff: null };
  const raw = JSON.stringify({ itinerary: legsRows, inventory: holdsRows, rules_version: rv });
  let h1 = 0x811c9dc5;
  let h2 = 0xcbf29ce4;
  for (let i = 0; i < raw.length; i += 1) {
    const ch = raw.charCodeAt(i);
    h1 ^= ch;
    h1 = Math.imul(h1, 0x01000193) >>> 0;
    h2 ^= (ch + i) & 0xff;
    h2 = Math.imul(h2, 0x01000193) >>> 0;
  }
  const digest = h1.toString(16).padStart(8, "0") + h2.toString(16).padStart(8, "0");
  return {
    state_digest: digest,
    itinerary_signature: legsRows,
    inventory_signature: holdsRows,
    rules_version: rv,
  };
}

export function diffStateSnapshots(expectedSnap, currentSnap) {
  if (!expectedSnap) {
    return {
      itinerary_changed: true,
      inventory_changed: true,
      rules_changed: false,
      changes: ["Precondition state digest mismatch; itinerary or bag inventory changed since preview."],
    };
  }
  const changes = [];
  const itinChanged =
    JSON.stringify(expectedSnap.itinerary_signature) !== JSON.stringify(currentSnap.itinerary_signature);
  const invChanged =
    JSON.stringify(expectedSnap.inventory_signature) !== JSON.stringify(currentSnap.inventory_signature);
  const rulesChanged =
    JSON.stringify(expectedSnap.rules_version) !== JSON.stringify(currentSnap.rules_version);
  if (itinChanged) {
    changes.push("Itinerary legs or transit configuration changed since preview.");
  }
  if (invChanged) {
    const expMap = new Map((expectedSnap.inventory_signature || []).map((r) => [String(r.packed_unit_id), r]));
    const curMap = new Map((currentSnap.inventory_signature || []).map((r) => [String(r.packed_unit_id), r]));
    for (const [puId, r] of curMap.entries()) {
      if (!expMap.has(puId)) {
        changes.push(`Added ${r.target_id} (qty=${r.qty}) in ${r.bag_id} (${r.bag_type}).`);
      }
    }
    for (const [puId, r] of expMap.entries()) {
      if (!curMap.has(puId)) {
        changes.push(`Removed ${r.target_id} from ${r.bag_id} (${r.bag_type}).`);
      }
    }
    for (const [puId, c] of curMap.entries()) {
      const e = expMap.get(puId);
      if (e && JSON.stringify(e) !== JSON.stringify(c)) {
        changes.push(`Modified ${puId} (${c.target_id}): bag ${e.bag_id}->${c.bag_id}, qty ${e.qty}->${c.qty}.`);
      }
    }
  }
  if (rulesChanged) {
    changes.push("Rule/Evidence version changed since preview.");
  }
  if (changes.length === 0) {
    changes.push("State digest changed since preview.");
  }
  return {
    itinerary_changed: itinChanged,
    inventory_changed: invChanged,
    rules_changed: rulesChanged,
    changes,
  };
}

function buildPlanOptionDetails({
  optionId,
  label,
  objective,
  allowDrop,
  maxDepth,
  steps,
  beforeRep,
  afterRep,
  candidatesTested,
  nonDropCount,
  depth2Cap,
}) {
  const beforeAction = String(beforeRep.overall_action);
  const afterAction = String(afterRep.overall_action);
  const afterReqViols = (afterRep.requires_violations || []).length;
  const afterBagViols = (afterRep.bag_constraint_violations || []).length;

  let resolutionStatus;
  let planSummary;
  if (steps.length === 0) {
    resolutionStatus = "no_reliable_plan";
    planSummary = "No reliable bag-move/split plan found within bounded search.";
  } else if (afterAction === ACTION_ALLOW && afterReqViols === 0) {
    resolutionStatus = "resolved";
    planSummary = "All flagged violations resolved.";
  } else if (
    beforeAction === ACTION_BAN &&
    (afterAction === ACTION_DOCUMENTATION_REQUIRED ||
      afterAction === ACTION_AIRLINE_APPROVAL ||
      afterAction === ACTION_PRE_APPROVAL_REQUIRED)
  ) {
    resolutionStatus = "ban_resolved_with_residual_steps";
    planSummary = "Ban cleared; residual airline or customs approval still required.";
  } else if ((OVERALL_ACTION_RANK[afterAction] ?? 99) < (OVERALL_ACTION_RANK[beforeAction] ?? 99)) {
    resolutionStatus = "improved_with_verification_or_residual";
    planSummary = "Risk reduced; verification or residual requirements remain.";
  } else {
    resolutionStatus = "no_reliable_plan";
    planSummary = "No reliable bag-move/split plan found within bounded search.";
  }

  const changes = steps.map((s) => ({
    mode: s.mode,
    packed_unit_id: s.packed_unit_id,
    item_name: s.item_name,
    component_id: s.component_id ?? null,
    component_name: s.component_name ?? null,
    qty: Number(s.split_qty || 1),
    from_bag_id: s.source_bag_id ?? null,
    from_bag_type: s.source_bag_type ?? null,
    to_bag_id: s.target_bag_id ?? null,
    to_bag_type: s.target_bag_type ?? null,
  }));

  const beforeNonAllow = (beforeRep.decisions || []).filter((d) => d.action !== ACTION_ALLOW);
  const afterNonAllow = (afterRep.decisions || []).filter((d) => d.action !== ACTION_ALLOW);
  const afterIds = new Set(afterNonAllow.map((d) => d.decision_id).filter(Boolean));
  const resolvedIds = beforeNonAllow
    .map((d) => d.decision_id)
    .filter((id) => id && !afterIds.has(id));
  const remainingIds = afterNonAllow.map((d) => d.decision_id).filter(Boolean);

  const preservedDeps = [];
  if (afterReqViols === 0) preservedDeps.push("No broken REQUIRES dependencies");
  if (afterBagViols === 0) preservedDeps.push("No bag INCOMPATIBLE_WITH conflicts");
  for (const s of steps) {
    if (s.mode === "split") {
      preservedDeps.push(`SUB_UNIT_OF preserved: ${s.component_name || s.component_id} -> ${s.packed_unit_id}`);
    }
  }
  const newConflicts = [
    ...(afterRep.bag_constraint_violations || []).map((v) => String(v.reason)),
    ...(afterRep.requires_violations || []).map((v) => String(v.reason)),
  ];
  const truncated = nonDropCount > depth2Cap && maxDepth >= 2;
  const searchScope = {
    max_depth: maxDepth,
    allow_drop: allowDrop,
    candidates_explored: candidatesTested,
    depth2_candidate_cap: depth2Cap,
    candidates_truncated: truncated,
    exhaustive_within_bound: !truncated,
  };

  return {
    option_id: optionId,
    label,
    objective,
    allow_drop: allowDrop,
    found: afterAction === ACTION_ALLOW && afterReqViols === 0,
    before_overall_action: beforeAction,
    after_overall_action: afterAction,
    resolution_status: resolutionStatus,
    plan_summary: planSummary,
    steps,
    changes,
    simulation_verification: {
      before_decisions: beforeNonAllow.map((d) => ({
        decision_id: d.decision_id ?? null,
        checkpoint_id: d.checkpoint_id ?? null,
        name: d.name,
        airport: d.airport ?? null,
        action: d.action,
      })),
      after_decisions: afterNonAllow.map((d) => ({
        decision_id: d.decision_id ?? null,
        checkpoint_id: d.checkpoint_id ?? null,
        name: d.name,
        airport: d.airport ?? null,
        action: d.action,
      })),
      resolved_decision_ids: resolvedIds,
      remaining_decision_ids: remainingIds,
      preserved_dependencies: preservedDeps,
      new_conflicts: newConflicts,
      search_scope: searchScope,
    },
    residual_obligations: {
      remaining_approvals: afterRep.pending_approvals || [],
      pending_verifications: afterRep.pending_verifications || [],
      unresolved_bans: afterNonAllow
        .filter((d) => d.action === ACTION_BAN)
        .map((d) => ({
          decision_id: d.decision_id ?? null,
          checkpoint_id: d.checkpoint_id ?? null,
          name: d.name,
          airport: d.airport ?? null,
          action: d.action,
        })),
    },
  };
}

/**
 * Find minimum-step split/move plan in WASM and optionally apply it.
 */
export function solveMinimalPackingFix(
  execCypher,
  queries,
  itineraryId,
  travelerId,
  {
    apply = false,
    includeUnverified = false,
    allowDrop = true,
    maxDepth = 2,
    tripDate = null,
    trip_date = null,
    db = null,
    expectedStateDigest = null,
    expectedStateSnapshot = null,
    planOption = null,
  } = {}
) {
  const t0 = performance.now();
  const txDb = db ?? execCypher?.db ?? null;
  const useNativeTx = Boolean(
    txDb &&
      typeof txDb.begin === "function" &&
      typeof txDb.commit === "function" &&
      typeof txDb.rollback === "function"
  );
  const currentSnapshot = computeStateSnapshot(execCypher, itineraryId, travelerId);
  if (apply && expectedStateDigest && expectedStateDigest !== currentSnapshot.state_digest) {
    const diff = diffStateSnapshots(expectedStateSnapshot, currentSnapshot);
    return {
      found: false,
      already_compliant: false,
      applied: false,
      stale_plan: true,
      resolution_status: "stale_plan_repreview_required",
      plan_summary: "Itinerary, bag inventory, or rule version changed after preview. Re-preview required before applying.",
      expected_state_digest: expectedStateDigest,
      current_state_digest: currentSnapshot.state_digest,
      state_changes: diff,
      plan_precondition: currentSnapshot,
      steps: [],
      elapsed_ms: Number((performance.now() - t0).toFixed(2)),
    };
  }
  const checkOpts = { includeUnverified, tripDate: tripDate ?? trip_date ?? null };
  const before = checkItineraryCompliance(execCypher, queries, itineraryId, travelerId, checkOpts);
  if (before.overall_action === ACTION_ALLOW) {
    return {
      found: true,
      already_compliant: true,
      before_overall_action: before.overall_action,
      after_overall_action: before.overall_action,
      steps: [],
      changes: [],
      plan_options: [],
      plan_precondition: currentSnapshot,
      applied: false,
      verified_via_rollback: useNativeTx,
      elapsed_ms: Number((performance.now() - t0).toFixed(2)),
    };
  }

  const bags = execCypher(
    "MATCH (t:Traveler {id: $tid})-[:OWNS]->(b:TravelerBag) RETURN b.id AS bag_id, b.bag_type AS bag_type ORDER BY b.bag_type",
    { tid: travelerId }
  ).rows || [];
  const units = runNamed(execCypher, queries, "get_traveler_packed_units", { traveler_id: travelerId });
  const attached = runNamed(execCypher, queries, "get_attached_component_exposures", { traveler_id: travelerId });
  const unitQtyById = new Map(units.map((u) => [String(u.packed_unit_id), Number(u.qty)]));

  const nonAllowUnits = new Set(
    (before.decisions || [])
      .filter((d) => d.action !== ACTION_ALLOW && d.packed_unit_id)
      .map((d) => String(d.packed_unit_id))
  );
  for (const bcv of before.bag_constraint_violations || []) {
    if (bcv.unit_1_id) nonAllowUnits.add(String(bcv.unit_1_id));
    if (bcv.unit_2_id) nonAllowUnits.add(String(bcv.unit_2_id));
  }

  const candidates = [];
  for (const comp of attached) {
    const puId = String(comp.packed_unit_id);
    if (unitQtyById.get(puId) !== 1) continue;
    const cid = String(comp.component_id);
    const srcBag = String(comp.bag_id);
    for (const b of bags) {
      const dstBag = String(b.bag_id);
      if (dstBag === srcBag) continue;
      candidates.push({
        mode: "split",
        packed_unit_id: puId,
        component_id: cid,
        component_name: comp.component_name,
        item_name: comp.item_name,
        split_qty: 1,
        unit_value: comp.unit_value ?? null,
        source_bag_id: srcBag,
        source_bag_type: comp.placement,
        target_bag_id: dstBag,
        target_bag_type: b.bag_type,
        cost: nonAllowUnits.has(puId) ? 1 : 2,
      });
    }
  }
  for (const u of units) {
    const puId = String(u.packed_unit_id);
    const srcBag = String(u.bag_id);
    for (const b of bags) {
      const dstBag = String(b.bag_id);
      if (dstBag === srcBag) continue;
      candidates.push({
        mode: "move",
        packed_unit_id: puId,
        item_name: u.target_name || puId,
        source_bag_id: srcBag,
        source_bag_type: u.bag_type,
        target_bag_id: dstBag,
        target_bag_type: b.bag_type,
        cost: nonAllowUnits.has(puId) ? 1 : 2,
      });
    }
  }
  if (allowDrop) {
    for (const u of units) {
      const puId = String(u.packed_unit_id);
      if (nonAllowUnits.size > 0 && !nonAllowUnits.has(puId)) continue;
      candidates.push({
        mode: "drop",
        packed_unit_id: puId,
        item_name: u.target_name || puId,
        source_bag_id: String(u.bag_id),
        source_bag_type: u.bag_type,
        target_bag_id: null,
        target_bag_type: "dropped",
        cost: 5,
      });
    }
  }
  const modeRank = (m) => (m === "split" ? 0 : m === "move" ? 1 : 2);
  candidates.sort((a, b) => a.cost - b.cost || modeRank(a.mode) - modeRank(b.mode));

  function tryStep(step) {
    if (step.mode === "move") {
      runNamed(execCypher, queries, "execute_move_packed_unit", {
        packed_unit_id: step.packed_unit_id,
        target_bag_id: step.target_bag_id,
      });
      const rep = checkItineraryCompliance(execCypher, queries, itineraryId, travelerId, checkOpts);
      return {
        rep,
        undo: () =>
          runNamed(execCypher, queries, "execute_move_packed_unit", {
            packed_unit_id: step.packed_unit_id,
            target_bag_id: step.source_bag_id,
          }),
      };
    }
    if (step.mode === "drop") {
      const snapRows = execCypher(
        `MATCH (b:TravelerBag)-[:HOLDS]->(u:PackedUnit {id: $pu_id})
         OPTIONAL MATCH (u)-[:INSTANCE_OF]->(target)
         OPTIONAL MATCH (u)-[:SUB_UNIT_OF]->(parent:PackedUnit)
         RETURN b.id AS bag_id, u.qty AS qty, u.unit_value AS unit_value,
                u.unresolved_query AS unresolved_query, u.dropped_components AS dropped_components,
                target.id AS target_id, parent.id AS parent_id, parent.dropped_components AS parent_dropped_components`,
        { pu_id: step.packed_unit_id }
      ).rows || [];
      const childRows = execCypher(
        `MATCH (cb:TravelerBag)-[:HOLDS]->(c:PackedUnit)-[:SUB_UNIT_OF]->(u:PackedUnit {id: $pu_id})
         OPTIONAL MATCH (c)-[:INSTANCE_OF]->(ctarget)
         RETURN c.id AS child_id, cb.id AS bag_id, c.qty AS qty, c.unit_value AS unit_value,
                c.unresolved_query AS unresolved_query, ctarget.id AS target_id`,
        { pu_id: step.packed_unit_id }
      ).rows || [];
      runNamed(execCypher, queries, "execute_drop_packed_unit", {
        packed_unit_id: step.packed_unit_id,
      });
      const rep = checkItineraryCompliance(execCypher, queries, itineraryId, travelerId, checkOpts);
      return {
        rep,
        undo: () => {
          for (const snap of snapRows) {
            if (snap.target_id) {
              execCypher(
                `MATCH (b:TravelerBag {id: $bag_id}), (t {id: $target_id})
                 CREATE (b)-[:HOLDS]->(u:PackedUnit {id: $pu_id, qty: $qty, unit_value: $unit_value, unresolved_query: $unresolved_query, dropped_components: $dropped_components})-[:INSTANCE_OF]->(t)`,
                {
                  bag_id: snap.bag_id,
                  target_id: snap.target_id,
                  pu_id: step.packed_unit_id,
                  qty: snap.qty,
                  unit_value: snap.unit_value ?? null,
                  unresolved_query: snap.unresolved_query ?? null,
                  dropped_components: snap.dropped_components ?? null,
                }
              );
            } else {
              execCypher(
                `MATCH (b:TravelerBag {id: $bag_id})
                 CREATE (b)-[:HOLDS]->(u:PackedUnit {id: $pu_id, qty: $qty, unit_value: $unit_value, unresolved_query: $unresolved_query})`,
                {
                  bag_id: snap.bag_id,
                  pu_id: step.packed_unit_id,
                  qty: snap.qty,
                  unit_value: snap.unit_value ?? null,
                  unresolved_query: snap.unresolved_query ?? null,
                }
              );
            }
            if (snap.parent_id) {
              execCypher(
                `MATCH (u:PackedUnit {id: $pu_id}), (p:PackedUnit {id: $parent_id})
                 CREATE (u)-[:SUB_UNIT_OF]->(p)
                 SET p.dropped_components = $parent_dropped_components`,
                {
                  pu_id: step.packed_unit_id,
                  parent_id: snap.parent_id,
                  parent_dropped_components: snap.parent_dropped_components ?? null,
                }
              );
            }
          }
          for (const ch of childRows) {
            if (ch.target_id) {
              execCypher(
                `MATCH (b:TravelerBag {id: $bag_id}), (p:PackedUnit {id: $pu_id}), (t {id: $target_id})
                 CREATE (b)-[:HOLDS]->(c:PackedUnit {id: $cid, qty: $qty, unit_value: $unit_value, unresolved_query: $unresolved_query})-[:INSTANCE_OF]->(t), (c)-[:SUB_UNIT_OF]->(p)`,
                {
                  bag_id: ch.bag_id,
                  pu_id: step.packed_unit_id,
                  target_id: ch.target_id,
                  cid: ch.child_id,
                  qty: ch.qty,
                  unit_value: ch.unit_value ?? null,
                  unresolved_query: ch.unresolved_query ?? null,
                }
              );
            }
          }
        },
      };
    }
    const childId = newId("fix_sub");
    runNamed(execCypher, queries, "execute_split_component", {
      packed_unit_id: step.packed_unit_id,
      component_id: step.component_id,
      target_bag_id: step.target_bag_id,
      child_id: childId,
      split_qty: step.split_qty || 1,
      unit_value: step.unit_value ?? null,
    });
    const rep = checkItineraryCompliance(execCypher, queries, itineraryId, travelerId, checkOpts);
    return {
      rep,
      undo: () =>
        execCypher("MATCH (c:PackedUnit {id: $cid}) DETACH DELETE c", { cid: childId }),
    };
  }

  function applyStepMutation(step) {
    if (step.mode === "move") {
      runNamed(execCypher, queries, "execute_move_packed_unit", {
        packed_unit_id: step.packed_unit_id,
        target_bag_id: step.target_bag_id,
      });
      return;
    }
    if (step.mode === "drop") {
      runNamed(execCypher, queries, "execute_drop_packed_unit", {
        packed_unit_id: step.packed_unit_id,
      });
      return;
    }
    const childId = newId("fix_sub");
    runNamed(execCypher, queries, "execute_split_component", {
      packed_unit_id: step.packed_unit_id,
      component_id: step.component_id,
      target_bag_id: step.target_bag_id,
      child_id: childId,
      split_qty: step.split_qty || 1,
      unit_value: step.unit_value ?? null,
    });
  }

  function evalStepsNativeTx(steps) {
    txDb.begin();
    try {
      for (const st of steps) {
        applyStepMutation(st);
      }
      return checkItineraryCompliance(execCypher, queries, itineraryId, travelerId, checkOpts);
    } finally {
      txDb.rollback();
    }
  }

  let bestSteps = [];
  let bestAfter = before.overall_action;
  let bestReqViols = (before.requires_violations || []).length;
  let bestSev = (OVERALL_ACTION_RANK[bestAfter] ?? 99) + 10 * bestReqViols;
  let bestRep = null;
  let tested = 0;

  const nonDropCandidates = candidates.filter((a) => a.mode !== "drop");
  const dropCandidates = candidates.filter((a) => a.mode === "drop");

  if (useNativeTx) {
    // Native Relate WASM 1.6.0 begin() / rollback() transactional search
    for (const cand of nonDropCandidates) {
      tested += 1;
      const rep = evalStepsNativeTx([cand]);
      const act = rep.overall_action;
      const reqViols = (rep.requires_violations || []).length;
      const sev = (OVERALL_ACTION_RANK[act] ?? 99) + 10 * reqViols;
      if (act === ACTION_ALLOW && reqViols === 0) {
        bestSteps = [cand];
        bestAfter = act;
        bestReqViols = reqViols;
        bestSev = sev;
        break;
      }
      if (sev < bestSev) {
        bestSev = sev;
        bestReqViols = reqViols;
        bestSteps = [cand];
        bestAfter = act;
      }
    }

    if (maxDepth >= 2 && (bestAfter !== ACTION_ALLOW || bestReqViols > 0) && nonDropCandidates.length > 1) {
      const d2Pool = nonDropCandidates.slice(0, 18);
      let foundD2 = false;
      for (const a1 of d2Pool) {
        for (const a2 of d2Pool) {
          if (a1.packed_unit_id === a2.packed_unit_id && a1.mode === "move" && a2.mode === "move") continue;
          if (
            a1.packed_unit_id === a2.packed_unit_id &&
            a1.mode === "split" &&
            a2.mode === "split" &&
            a1.component_id === a2.component_id
          ) {
            continue;
          }
          tested += 1;
          const rep = evalStepsNativeTx([a1, a2]);
          const act = rep.overall_action;
          const reqViols = (rep.requires_violations || []).length;
          const sev = (OVERALL_ACTION_RANK[act] ?? 99) + 10 * reqViols;
          if (act === ACTION_ALLOW && reqViols === 0) {
            bestSteps = [a1, a2];
            bestAfter = act;
            bestReqViols = reqViols;
            bestSev = sev;
            foundD2 = true;
            break;
          }
          if (sev < bestSev) {
            bestSev = sev;
            bestReqViols = reqViols;
            bestSteps = [a1, a2];
            bestAfter = act;
          }
        }
        if (foundD2) break;
      }
    }

    if (bestSteps.length > 0 && !bestRep) {
      bestRep = evalStepsNativeTx(bestSteps);
    }

    const keepAllSteps = [...bestSteps];
    const keepAllRep = bestRep || before;
    const keepAllTested = tested;

    let dropSteps = null;
    let dropRep = null;
    let dropAfter = bestAfter;
    let dropSev = bestSev;
    const allDropCands = units
      .filter((u) => nonAllowUnits.size === 0 || nonAllowUnits.has(String(u.packed_unit_id)))
      .map((u) => ({
        mode: "drop",
        packed_unit_id: String(u.packed_unit_id),
        item_name: u.target_name || String(u.packed_unit_id),
        source_bag_id: String(u.bag_id),
        source_bag_type: u.bag_type,
        target_bag_id: null,
        target_bag_type: "dropped",
        cost: 5,
      }));

    if ((bestAfter !== ACTION_ALLOW || bestReqViols > 0) && allDropCands.length > 0) {
      let foundDrop = false;
      for (const d1 of allDropCands) {
        tested += 1;
        const rep = evalStepsNativeTx([d1]);
        const act = rep.overall_action;
        const reqViols = (rep.requires_violations || []).length;
        const sev = (OVERALL_ACTION_RANK[act] ?? 99) + 10 * reqViols;
        if (act === ACTION_ALLOW && reqViols === 0) {
          dropSteps = [d1];
          dropRep = rep;
          dropAfter = act;
          dropSev = sev;
          foundDrop = true;
          break;
        }
        if (sev < dropSev) {
          dropSev = sev;
          dropSteps = [d1];
          dropRep = rep;
          dropAfter = act;
        }
      }
      if (!foundDrop && maxDepth >= 2) {
        const d2NonDrop = nonDropCandidates.slice(0, 12);
        for (const a1 of d2NonDrop) {
          for (const d2 of allDropCands) {
            if (a1.packed_unit_id === d2.packed_unit_id) continue;
            tested += 1;
            const rep = evalStepsNativeTx([a1, d2]);
            const act = rep.overall_action;
            const reqViols = (rep.requires_violations || []).length;
            const sev = (OVERALL_ACTION_RANK[act] ?? 99) + 10 * reqViols;
            if (act === ACTION_ALLOW && reqViols === 0) {
              dropSteps = [a1, d2];
              dropRep = rep;
              dropAfter = act;
              dropSev = sev;
              foundDrop = true;
              break;
            }
            if (sev < dropSev) {
              dropSev = sev;
              dropSteps = [a1, d2];
              dropRep = rep;
              dropAfter = act;
            }
          }
          if (foundDrop) break;
        }
      }
    }

    const optKeepAll = buildPlanOptionDetails({
      optionId: "keep_all_items",
      label: "Keep all items (split/move only)",
      objective: "minimize_steps_preserve_all_items",
      allowDrop: false,
      maxDepth,
      steps: keepAllSteps.map(({ cost, ...rest }) => rest),
      beforeRep: before,
      afterRep: keepAllRep,
      candidatesTested: keepAllTested,
      nonDropCount: nonDropCandidates.length,
      depth2Cap: 18,
    });
    const planOptions = [optKeepAll];
    let optAllowDrop = null;
    if (dropSteps && dropRep) {
      optAllowDrop = buildPlanOptionDetails({
        optionId: "allow_drop_items",
        label: "Allow removing items",
        objective: "minimize_steps_allow_drop",
        allowDrop: true,
        maxDepth,
        steps: dropSteps.map(({ cost, ...rest }) => rest),
        beforeRep: before,
        afterRep: dropRep,
        candidatesTested: tested,
        nonDropCount: nonDropCandidates.length,
        depth2Cap: 18,
      });
      planOptions.push(optAllowDrop);
    }

    let selectedOpt = optKeepAll;
    if (planOption === "keep_all_items" || !allowDrop) {
      selectedOpt = optKeepAll;
      bestSteps = keepAllSteps;
      bestRep = keepAllRep;
      bestAfter = String(keepAllRep.overall_action);
    } else if (planOption === "allow_drop_items" && optAllowDrop) {
      selectedOpt = optAllowDrop;
      bestSteps = dropSteps;
      bestRep = dropRep;
      bestAfter = dropAfter;
    } else if (
      allowDrop &&
      optAllowDrop &&
      keepAllSteps.length === 0 && dropSteps.length > 0
    ) {
      selectedOpt = optAllowDrop;
      bestSteps = dropSteps;
      bestRep = dropRep;
      bestAfter = dropAfter;
    }

    let applied = false;
    let commitVerified = false;
    let rollbackReason = null;
    let postCommitSnapshot = null;
    if (apply && bestSteps.length > 0) {
      txDb.begin();
      try {
        for (const st of bestSteps) {
          applyStepMutation(st);
        }
        const verifyRep = checkItineraryCompliance(execCypher, queries, itineraryId, travelerId, checkOpts);
        const verifyAct = String(verifyRep.overall_action);
        const verifyReq = (verifyRep.requires_violations || []).length;
        const expectedReq = (bestRep?.requires_violations || []).length;
        if (verifyAct !== bestAfter || verifyReq > expectedReq) {
          rollbackReason = `Post-apply verification mismatch: expected ${bestAfter}, got ${verifyAct}.`;
          txDb.rollback();
        } else {
          txDb.commit();
          applied = true;
          commitVerified = true;
          postCommitSnapshot = computeStateSnapshot(execCypher, itineraryId, travelerId);
        }
      } catch (err) {
        try {
          txDb.rollback();
        } catch (_) {}
        throw err;
      }
    }

    const residualReqs = [];
    const seenRes = new Set();
    if (bestRep) {
      for (const d of bestRep.decisions || []) {
        if (d.action !== ACTION_ALLOW) {
          const msg = `${d.action}: ${d.name} at ${d.airport || "trip"} (${d.checkpoint_type || d.enforces_scope})`;
          if (!seenRes.has(msg)) {
            seenRes.add(msg);
            residualReqs.push(msg);
          }
        }
      }
      for (const rv of bestRep.requires_violations || []) {
        const msg = `inoperable_dependency: ${rv.item_name} requires ${rv.required_name}`;
        if (!seenRes.has(msg)) {
          seenRes.add(msg);
          residualReqs.push(msg);
        }
      }
    }

    return {
      found: selectedOpt.found,
      already_compliant: false,
      stale_plan: false,
      before_overall_action: before.overall_action,
      after_overall_action: bestAfter,
      resolution_status: selectedOpt.resolution_status,
      plan_summary: selectedOpt.plan_summary,
      selected_option: selectedOpt.option_id,
      plan_options: planOptions,
      changes: selectedOpt.changes,
      simulation_verification: selectedOpt.simulation_verification,
      residual_obligations: selectedOpt.residual_obligations,
      residual_requirements: residualReqs,
      plan_precondition: currentSnapshot,
      post_commit_snapshot: postCommitSnapshot,
      commit_verified: commitVerified,
      rollback_reason: rollbackReason,
      search_bounds: selectedOpt.simulation_verification.search_scope,
      steps: selectedOpt.steps,
      candidates_tested: tested,
      applied,
      verified_via_rollback: true,
      elapsed_ms: Number((performance.now() - t0).toFixed(2)),
    };
  }

  // Fallback undo path when execCypher has no native RelateDb transaction handle
  // Depth 1 (non-drop)
  for (const cand of nonDropCandidates) {
    tested += 1;
    const { rep, undo } = tryStep(cand);
    const act = rep.overall_action;
    const reqViols = (rep.requires_violations || []).length;
    const sev = (OVERALL_ACTION_RANK[act] ?? 99) + 10 * reqViols;
    if (act === ACTION_ALLOW && reqViols === 0) {
      bestSteps = [cand];
      bestAfter = act;
      bestReqViols = reqViols;
      bestSev = sev;
      bestRep = rep;
      if (!apply) undo();
      break;
    }
    if (sev < bestSev) {
      bestSev = sev;
      bestReqViols = reqViols;
      bestSteps = [cand];
      bestAfter = act;
      bestRep = rep;
    }
    undo();
  }

  // Depth 2 (non-drop, only if no depth-1 ALLOW with 0 requires_violations found)
  if (maxDepth >= 2 && (bestAfter !== ACTION_ALLOW || bestReqViols > 0) && nonDropCandidates.length > 1) {
    const d2Pool = nonDropCandidates.slice(0, 18);
    let foundD2 = false;
    for (const a1 of d2Pool) {
      const s1 = tryStep(a1);
      for (const a2 of d2Pool) {
        if (a1.packed_unit_id === a2.packed_unit_id && a1.mode === "move" && a2.mode === "move") {
          continue;
        }
        if (
          a1.packed_unit_id === a2.packed_unit_id &&
          a1.mode === "split" &&
          a2.mode === "split" &&
          a1.component_id === a2.component_id
        ) {
          continue;
        }
        tested += 1;
        const s2 = tryStep(a2);
        const act = s2.rep.overall_action;
        const reqViols = (s2.rep.requires_violations || []).length;
        const sev = (OVERALL_ACTION_RANK[act] ?? 99) + 10 * reqViols;
        if (act === ACTION_ALLOW && reqViols === 0) {
          bestSteps = [a1, a2];
          bestAfter = act;
          bestReqViols = reqViols;
          bestSev = sev;
          foundD2 = true;
          if (!apply) {
            s2.undo();
            s1.undo();
          }
          break;
        }
        if (sev < bestSev) {
          bestSev = sev;
          bestReqViols = reqViols;
          bestSteps = [a1, a2];
          bestAfter = act;
        }
        s2.undo();
      }
      if (foundD2) break;
      s1.undo();
    }
  }

  // Last resort: drop (Depth 1 drop, then Depth 2 non-drop + drop) only if non-drop failed to reach ALLOW
  if ((bestAfter !== ACTION_ALLOW || bestReqViols > 0) && dropCandidates.length > 0) {
    let foundDrop = false;
    for (const d1 of dropCandidates) {
      tested += 1;
      const { rep, undo } = tryStep(d1);
      const act = rep.overall_action;
      const reqViols = (rep.requires_violations || []).length;
      const sev = (OVERALL_ACTION_RANK[act] ?? 99) + 10 * reqViols;
      if (act === ACTION_ALLOW && reqViols === 0) {
        bestSteps = [d1];
        bestAfter = act;
        bestReqViols = reqViols;
        bestSev = sev;
        foundDrop = true;
        if (!apply) undo();
        break;
      }
      if (sev < bestSev) {
        bestSev = sev;
        bestReqViols = reqViols;
        bestSteps = [d1];
        bestAfter = act;
      }
      undo();
    }

    if (!foundDrop && maxDepth >= 2) {
      const d2NonDrop = nonDropCandidates.slice(0, 12);
      for (const a1 of d2NonDrop) {
        const s1 = tryStep(a1);
        for (const d2 of dropCandidates) {
          if (a1.packed_unit_id === d2.packed_unit_id) continue;
          tested += 1;
          const s2 = tryStep(d2);
          const act = s2.rep.overall_action;
          const reqViols = (s2.rep.requires_violations || []).length;
          const sev = (OVERALL_ACTION_RANK[act] ?? 99) + 10 * reqViols;
          if (act === ACTION_ALLOW && reqViols === 0) {
            bestSteps = [a1, d2];
            bestAfter = act;
            bestReqViols = reqViols;
            bestSev = sev;
            foundDrop = true;
            if (!apply) {
              s2.undo();
              s1.undo();
            }
            break;
          }
          if (sev < bestSev) {
            bestSev = sev;
            bestReqViols = reqViols;
            bestSteps = [a1, d2];
            bestAfter = act;
          }
          s2.undo();
        }
        if (foundDrop) break;
        s1.undo();
      }
    }
  }

  let applied = false;
  if (apply && bestSteps.length > 0 && (bestAfter !== ACTION_ALLOW || bestReqViols > 0)) {
    for (const st of bestSteps) {
      tryStep(st);
    }
    applied = true;
  } else if (apply && bestSteps.length > 0 && bestAfter === ACTION_ALLOW && bestReqViols === 0) {
    applied = true;
  }

  const residualReqs = [];
  const seenRes = new Set();
  const repForResidual = bestRep || before;
  for (const d of repForResidual.decisions || []) {
    if (d.action !== ACTION_ALLOW) {
      const msg = `${d.action}: ${d.name} at ${d.airport || "trip"} (${d.checkpoint_type || d.enforces_scope})`;
      if (!seenRes.has(msg)) {
        seenRes.add(msg);
        residualReqs.push(msg);
      }
    }
  }
  for (const rv of repForResidual.requires_violations || []) {
    const msg = `inoperable_dependency: ${rv.item_name} requires ${rv.required_name}`;
    if (!seenRes.has(msg)) {
      seenRes.add(msg);
      residualReqs.push(msg);
    }
  }

  const resolutionStatus =
    bestSteps.length === 0
      ? "no_reliable_plan"
      : bestAfter === ACTION_ALLOW && bestReqViols === 0
        ? "resolved"
        : before.overall_action === ACTION_BAN &&
            (bestAfter === ACTION_DOCUMENTATION_REQUIRED ||
              bestAfter === ACTION_AIRLINE_APPROVAL ||
              bestAfter === ACTION_PRE_APPROVAL_REQUIRED)
          ? "ban_resolved_with_residual_steps"
          : (OVERALL_ACTION_RANK[bestAfter] ?? 99) < (OVERALL_ACTION_RANK[before.overall_action] ?? 99)
            ? "improved_with_verification_or_residual"
            : "no_reliable_plan";

  const planSummary =
    resolutionStatus === "resolved"
      ? "All flagged violations resolved."
      : resolutionStatus === "ban_resolved_with_residual_steps"
        ? "Ban cleared; residual airline or customs approval still required."
        : resolutionStatus === "improved_with_verification_or_residual"
          ? "Risk reduced; verification or residual requirements remain."
          : "No reliable bag-move/split plan found within bounded search.";

  return {
    found: bestAfter === ACTION_ALLOW && bestReqViols === 0,
    already_compliant: false,
    before_overall_action: before.overall_action,
    after_overall_action: bestAfter,
    resolution_status: resolutionStatus,
    plan_summary: planSummary,
    residual_requirements: residualReqs,
    search_bounds: {
      max_depth: maxDepth,
      allow_drop: allowDrop,
      depth2_candidate_cap: 18,
      candidates_truncated: nonDropCandidates.length > 18 && maxDepth >= 2,
    },
    steps: bestSteps,
    candidates_tested: tested,
    applied,
    elapsed_ms: Number((performance.now() - t0).toFixed(2)),
  };
}

const LUCENE_SPECIAL = /[+\-!(){}\[\]^"~*?:\\/]/g;
export const HYBRID_VECTOR_MIN_SCORE = 0.81;

export function sanitizeFulltextQuery(raw) {
  return String(raw || "")
    .replace(LUCENE_SPECIAL, " ")
    .trim()
    .split(/\s+/)
    .filter(Boolean)
    .join(" ");
}

/**
 * Resolve item queries using exact/alias match then native Cypher WRRF hybrid
 * (`resolve_item_hybrid`) or fulltext fallback (`resolve_item_fulltext`).
 */
export function resolveItems(
  execCypher,
  queries,
  items,
  { hybrid = false, embeddingsByQuery = null, vecMinScore = HYBRID_VECTOR_MIN_SCORE } = {}
) {
  const resolved = [];
  const unresolved = [];

  for (const entry of items || []) {
    const queryStr = String(entry?.item_query || "").trim();
    const qty = entry?.qty != null ? Number(entry.qty) : 1;
    const unitValue = entry?.unit_value ?? null;

    if (!queryStr) {
      unresolved.push({
        item_query: queryStr,
        status: "unresolved",
        item_id: null,
        name: null,
        category: null,
        qty,
        unit_value: unitValue,
        match_method: "none",
        score: 0.0,
        has_removable_components: false,
        components: [],
      });
      continue;
    }

    let matchRow = null;
    let matchMethod = "none";
    let score = 0.0;

    const exactRows = runNamed(execCypher, queries, "resolve_item_exact", { query: queryStr });
    if (exactRows.length > 0) {
      matchRow = exactRows[0];
      matchMethod = String(matchRow.match_method);
      score = 1.0;
    } else {
      const ftQuery = sanitizeFulltextQuery(queryStr);
      const qVec = hybrid && embeddingsByQuery ? embeddingsByQuery[queryStr] ?? null : null;

      if (hybrid && Array.isArray(qVec) && qVec.length > 0 && ftQuery) {
        try {
          const hybridRows = runNamed(execCypher, queries, "resolve_item_hybrid", {
            query: ftQuery,
            embedding: qVec,
            limit: 5,
            vec_min_score: vecMinScore,
          });
          if (hybridRows.length > 0) {
            matchRow = hybridRows[0];
            const vecScore = Number(matchRow.vec_score ?? 0);
            matchMethod = vecScore > 0 ? "hybrid" : "fulltext";
            score = Number(Number(matchRow.score ?? 0).toFixed(4));
          }
        } catch (_) {
          matchRow = null;
        }
      }

      if (!matchRow && hybrid && Array.isArray(qVec) && qVec.length > 0 && !ftQuery) {
        try {
          const vecRows = runNamed(execCypher, queries, "resolve_item_vector", {
            embedding: qVec,
            limit: 5,
          });
          for (const r of vecRows) {
            const vScore = Number(r.score ?? 0);
            if (vScore >= vecMinScore) {
              matchRow = r;
              matchMethod = "hybrid";
              score = Number(vScore.toFixed(4));
              break;
            }
          }
        } catch (_) {
          matchRow = null;
        }
      }

      if (!matchRow && ftQuery) {
        try {
          const ftRows = runNamed(execCypher, queries, "resolve_item_fulltext", {
            query: ftQuery,
            limit: 1,
          });
          if (ftRows.length > 0) {
            matchRow = ftRows[0];
            matchMethod = "fulltext";
            score = Number(matchRow.score ?? 0);
          }
        } catch (_) {
          matchRow = null;
        }
      }
    }

    if (matchRow) {
      const compRows = runNamed(execCypher, queries, "get_item_components", {
        item_id: matchRow.item_id,
      });
      resolved.push({
        item_query: queryStr,
        status: "resolved",
        item_id: matchRow.item_id,
        name: matchRow.name,
        category: matchRow.category,
        qty,
        unit_value: unitValue,
        match_method: matchMethod,
        score,
        has_removable_components: compRows.some((c) => Boolean(c.removable)),
        components: compRows,
      });
    } else {
      unresolved.push({
        item_query: queryStr,
        status: "unresolved",
        item_id: null,
        name: null,
        category: null,
        qty,
        unit_value: unitValue,
        match_method: "none",
        score: 0.0,
        has_removable_components: false,
        components: [],
      });
    }
  }

  return { resolved, unresolved };
}

/**
 * Compact a compliance report (mirrors MCP `check_itinerary_compliance(compact=true)`).
 */
export function compactComplianceReport(res) {
  if (!res) return null;
  const fullJson = JSON.stringify(res);
  const fullBytes = new TextEncoder().encode(fullJson).length;
  const decisions = res.decisions || [];
  const nonAllow = decisions.filter((d) => d.action !== "allow");
  const strippedAllowCount = decisions.length - nonAllow.length;
  const compactKeys = [
    "decision_id",
    "checkpoint_id",
    "packed_unit_id",
    "item_id",
    "component_id",
    "name",
    "bag_id",
    "placement",
    "reg_category",
    "unit_value",
    "leg_order",
    "airport",
    "airline",
    "checkpoint_type",
    "enforces_scope",
    "domain",
    "action",
    "rule_id",
    "evidence_id",
    "source",
    "selection_reason",
    "triggered_facts",
    "missing_evidence_reasons",
    "decisive_edges",
    "jurisdiction_code",
    "notes",
    "evidence",
    "missing_facts",
    "official_portals",
  ];
  const compactDecisions = nonAllow.map((d) => {
    const out = {};
    for (const k of compactKeys) {
      if (k in d && d[k] !== null && d[k] !== undefined) {
        if (Array.isArray(d[k]) && d[k].length === 0) continue;
        if (typeof d[k] === "object" && !Array.isArray(d[k]) && Object.keys(d[k]).length === 0) continue;
        out[k] = d[k];
      }
    }
    return out;
  });
  const compactRes = {
    itinerary_id: res.itinerary_id,
    traveler_id: res.traveler_id,
    overall_action: res.overall_action,
    decisions: compactDecisions,
    pending_approvals: res.pending_approvals || [],
    pending_verifications: res.pending_verifications || [],
    unresolved_obligations: res.unresolved_obligations || [],
    decisive_edges: res.decisive_edges || [],
    triggered_scopes: res.triggered_scopes || [],
    aggregation_violations: res.aggregation_violations || [],
    bag_constraint_violations: res.bag_constraint_violations || [],
    requires_violations: res.requires_violations || [],
    advisories: res.advisories || [],
    unresolved_items: res.unresolved_items || [],
    elapsed_ms: res.elapsed_ms,
  };
  const compactBytes = new TextEncoder().encode(JSON.stringify(compactRes)).length;
  const reductionPct =
    fullBytes > 0 ? Math.round((1.0 - compactBytes / fullBytes) * 1000) / 10 : 0.0;
  return {
    ...compactRes,
    compact_stats: {
      full_bytes: fullBytes,
      compact_bytes: compactBytes,
      reduction_pct: reductionPct,
      stripped_allow_count: strippedAllowCount,
    },
  };
}

const _HARD_BAN_RE = /\b(banned|prohibited|forbidden|not allowed|strictly illegal)\b/i;
const _ALL_CLEAR_RE =
  /\b(everything is allowed|all items are allowed|all clear|fully compliant|no restrictions apply|completely allowed)\b/i;

/**
 * In-browser guardrail check (mirrors `src/engine/guardrails.py:verify_agent_claims`).
 */
function containsAirportToken(textUpper, airportCode) {
  const ap = String(airportCode || "").trim().toUpperCase();
  if (!ap) return false;
  const escaped = ap.replace(/[.*+?^${}()|[\]\\]/g, "\\$&");
  return new RegExp(`\\b${escaped}\\b`).test(textUpper);
}

export function verifyAgentClaims(
  execCypher,
  responseText,
  complianceReport,
  { tripDate = null, citedDecisionIds = null, citedCheckpointIds = null } = {}
) {
  const text = String(responseText || "");
  const candidateTokens = new Set();
  for (const m of text.matchAll(/\b([a-zA-Z0-9]{2,6}_[a-zA-Z0-9_]+)\b/g)) {
    candidateTokens.add(m[1]);
  }
  const citedSet = new Set();
  for (const dec of complianceReport?.decisions || []) {
    if (dec.rule_id && text.includes(dec.rule_id)) {
      citedSet.add(String(dec.rule_id));
    }
  }
  if (candidateTokens.size > 0) {
    const tokenRows = execCypher(
      `MATCH (r:RuleTier) WHERE r.id IN $ids RETURN r.id AS rule_id`,
      { ids: [...candidateTokens] }
    ).rows;
    for (const r of tokenRows) {
      citedSet.add(String(r.rule_id));
    }
    for (const tok of candidateTokens) {
      if (tok.startsWith("rule_")) citedSet.add(tok);
    }
  }
  const citedRuleIds = [...citedSet].sort();
  const issues = [];
  const verifiedRules = [];

  const hasReport = complianceReport !== null && complianceReport !== undefined;
  const reportDecisions = hasReport ? complianceReport.decisions || [] : [];
  const reportRuleIds = new Set(reportDecisions.filter((d) => d.rule_id).map((d) => String(d.rule_id)));
  const reportDecisionIds = new Set(reportDecisions.filter((d) => d.decision_id).map((d) => String(d.decision_id)));
  const reportCheckpointIds = new Set(reportDecisions.filter((d) => d.checkpoint_id).map((d) => String(d.checkpoint_id)));
  for (const u of complianceReport?.unresolved_items || []) {
    if (u.decision_id) reportDecisionIds.add(String(u.decision_id));
    if (u.checkpoint_id) reportCheckpointIds.add(String(u.checkpoint_id));
  }

  const extractedCpIds = new Set();
  for (const m of text.matchAll(/\b(cp:(?:leg\d+|catalog):[A-Za-z0-9_:-]+)\b/g)) {
    extractedCpIds.add(m[1]);
  }
  const allCitedCpIds = [...new Set([...extractedCpIds, ...(citedCheckpointIds || [])])].sort();
  const allCitedDecIds = [...new Set(citedDecisionIds || [])].sort();

  for (const cid of allCitedCpIds) {
    if (!reportCheckpointIds.has(cid)) {
      issues.push({
        type: "unknown_checkpoint_id",
        checkpoint_id: cid,
        message: `Cited checkpoint_id '${cid}' is not present in this compliance report.`,
      });
    }
  }
  for (const did of allCitedDecIds) {
    if (!reportDecisionIds.has(did)) {
      issues.push({
        type: "unknown_decision_id",
        decision_id: did,
        message: `Cited decision_id '${did}' is not present in this compliance report.`,
      });
    }
  }

  const pendingVopDecisions = reportDecisions.filter((d) => d.action === ACTION_VERIFY_OFFICIAL_PORTAL);
  const hasPendingVerification = pendingVopDecisions.length > 0;

  if (citedRuleIds.length > 0) {
    const rows = execCypher(
      `MATCH (r:RuleTier) WHERE r.id IN $ids
       OPTIONAL MATCH (r)-[:BACKED_BY]->(ev:Evidence)
       RETURN r.id AS rule_id, r.verified AS verified, r.action AS action,
              ev.id AS evidence_id, ev.effective_date AS effective_date, ev.provenance_tier AS provenance_tier`,
      { ids: citedRuleIds }
    ).rows;
    const byId = new Map(rows.map((r) => [String(r.rule_id), r]));
    for (const rid of citedRuleIds) {
      const info = byId.get(rid);
      if (!info) {
        issues.push({
          type: "unknown_rule_id",
          rule_id: rid,
          message: `Cited rule_id '${rid}' does not exist in Relate store.`,
        });
      } else {
        verifiedRules.push(info);
        if (hasReport && !reportRuleIds.has(rid)) {
          issues.push({
            type: "out_of_scope_rule_citation",
            rule_id: rid,
            message: `Cited rule_id '${rid}' was not matched for this itinerary's checkpoints, scope, or trip_date.`,
          });
        }
        if (
          !AUTHORITATIVE_TIERS.has(info.provenance_tier) ||
          !info.evidence_id
        ) {
          if (_HARD_BAN_RE.test(text) || info.provenance_tier === "baseline_template") {
            issues.push({
              type: "template_cited_as_binding",
              rule_id: rid,
              message: `Rule '${rid}' lacks authoritative primary_excerpt/verified_exception evidence.`,
            });
          }
        }
        if (!info.verified && _HARD_BAN_RE.test(text)) {
          issues.push({
            type: "unverified_rule_as_hard_ban",
            rule_id: rid,
            message: `Unverified rule '${rid}' (verified=false) must not be stated as a hard ban.`,
          });
        }
        const effDate = info.effective_date;
        if (tripDate && effDate && String(effDate).slice(0, 10) > String(tripDate).slice(0, 10)) {
          issues.push({
            type: "future_effective_date",
            rule_id: rid,
            effective_date: String(effDate).slice(0, 10),
            trip_date: String(tripDate).slice(0, 10),
            message: `Cited rule '${rid}' is not effective until ${String(effDate).slice(0, 10)} (trip_date=${String(tripDate).slice(0, 10)}).`,
          });
        }
      }
    }
  }

  if (hasPendingVerification) {
    if (_ALL_CLEAR_RE.test(text)) {
      issues.push({
        type: "contradictory_all_clear_with_pending_verification",
        message: "Response claims everything is allowed/clear even though checkpoints require VERIFY_OFFICIAL_PORTAL.",
      });
    }
    const lower = text.toLowerCase();
    if (!["verify", "verification", "portal", "unverified", "official"].some((kw) => lower.includes(kw))) {
      issues.push({
        type: "missing_verification_warning",
        message: "Compliance report requires official portal verification, but response omits verification warning.",
      });
    } else {
      const vopAirports = [...new Set(pendingVopDecisions.map((d) => d.airport).filter(Boolean).map((a) => String(a).toUpperCase()))];
      const upper = text.toUpperCase();
      const missingAirports = vopAirports.filter((ap) => !containsAirportToken(upper, ap)).sort();
      if (missingAirports.length > 0) {
        issues.push({
          type: "missing_verification_checkpoint",
          airports: missingAirports,
          message: `Response omits pending verification airport(s) as whole tokens: ${missingAirports.join(", ")}.`,
        });
      }
      const scopesByAp = new Map();
      const cpsByAp = new Map();
      for (const d of pendingVopDecisions) {
        const ap = String(d.airport || "").toUpperCase();
        const sc = String(d.enforces_scope || "");
        const cpId = String(d.checkpoint_id || "");
        if (ap && sc) {
          if (!scopesByAp.has(ap)) scopesByAp.set(ap, new Set());
          scopesByAp.get(ap).add(sc);
        }
        if (ap && cpId) {
          if (!cpsByAp.has(ap)) cpsByAp.set(ap, new Set());
          cpsByAp.get(ap).add(cpId);
        }
      }
      for (const [ap, apCps] of [...cpsByAp.entries()].sort()) {
        if (apCps.size > 1) {
          const citedForAp = allCitedCpIds.filter((c) => apCps.has(c));
          if (citedForAp.length < apCps.size) {
            const multiScope = (scopesByAp.get(ap)?.size || 0) > 1;
            const apDecs = pendingVopDecisions.filter((d) => String(d.airport || "").toUpperCase() === ap);
            const unaddressed = [];
            for (const d of apDecs) {
              const cid = String(d.checkpoint_id || "");
              if (citedForAp.includes(cid)) continue;
              const cpType = String(d.checkpoint_type || "");
              const hasTypeKw =
                (cpType.includes("origin") && lower.includes("origin")) ||
                (cpType.includes("transit") && lower.includes("transit")) ||
                (cpType.includes("destination") && lower.includes("destination")) ||
                (multiScope && cpType.includes("security") && (lower.includes("security") || lower.includes("airside"))) ||
                (multiScope && cpType.includes("customs") && (lower.includes("customs") || lower.includes("landside")));
              if (!hasTypeKw) unaddressed.push(cid || cpType);
            }
            if (unaddressed.length > 0) {
              issues.push({
                type: "missing_verification_scope_distinction",
                airport: ap,
                scopes: [...(scopesByAp.get(ap) || [])].sort(),
                checkpoint_ids: [...apCps].sort(),
                unaddressed_checkpoints: unaddressed,
                message: `Airport ${ap} has ${apCps.size} distinct pending verification checkpoints (${[...apCps].sort().join(", ")}); distinguish each checkpoint or cite all checkpoint_ids.`,
              });
            }
          }
        }
      }
      if (allCitedCpIds.length > 0) {
        const pendingCpIds = new Set(pendingVopDecisions.map((d) => d.checkpoint_id).filter(Boolean).map(String));
        const uncovered = [...pendingCpIds].filter((c) => !allCitedCpIds.includes(c)).sort();
        if (uncovered.length > 0) {
          issues.push({
            type: "missing_verification_checkpoint_id",
            checkpoint_ids: uncovered,
            message: `Structured checkpoint_id citation omits pending verification(s): ${uncovered.join(", ")}.`,
          });
        }
      }
    }
  }

  if ((complianceReport?.overall_action === "allow" || reportDecisions.length === 0) && _HARD_BAN_RE.test(text)) {
    issues.push({
      type: "verdict_mismatch",
      message: "Response uses hard-ban language even though graph compliance report has no ban verdict.",
    });
  }

  return {
    ok: issues.length === 0,
    passed: issues.length === 0,
    cited_rule_ids: citedRuleIds,
    cited_checkpoint_ids: allCitedCpIds,
    cited_decision_ids: allCitedDecIds,
    verified_rules: verifiedRules,
    issues,
  };
}
