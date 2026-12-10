import { compareRoutes } from "./route_diff.js";

/**
 * Explore a synthetic network. Connections are not flight schedules.
 * The network and every evaluated itinerary are rolled back.
 */
export function discoverRoutes(execCypher, queries, data, {
  origin, destination, traveler, bags, items, trip_date: tripDate = null,
  existing_traveler_id: existingTravelerId = null, max_legs: maxLegs = 2, max_candidates: maxCandidates = 20,
}) {
  const db = execCypher.db;
  if (!db || typeof db.begin !== "function" || typeof db.rollback !== "function") {
    throw new Error("Route discovery requires a transactional Relate database.");
  }
  if (!Number.isInteger(maxLegs) || maxLegs < 1 || maxLegs > 3) throw new Error("max_legs must be an integer from 1 to 3.");
  if (!Number.isInteger(maxCandidates) || maxCandidates < 1 || maxCandidates > 50) throw new Error("max_candidates must be an integer from 1 to 50.");
  if (typeof origin !== "string" || typeof destination !== "string") throw new Error("Origin and destination must be airport codes.");
  origin = origin.trim().toUpperCase();
  destination = destination.trim().toUpperCase();
  if (!origin || !destination || origin === destination) throw new Error("Specify distinct origin and destination airport codes.");
  if (!Array.isArray(data?.connections)) throw new Error("Illustrative route data is missing.");

  const batchId = globalThis.crypto?.randomUUID?.() || `${Date.now()}-${Math.random()}`;
  let rows;
  db.begin();
  try {
    for (const link of data.connections) {
      const created = execCypher(
        queries.create_illustrative_connection,
        { ...link, batch_id: batchId }
      ).rows;
      if (created.length !== 1) throw new Error(`Illustrative connection references unknown topology: ${JSON.stringify(link)}`);
    }
    rows = execCypher(queries.discover_illustrative_routes, {
      origin, destination, batch_id: batchId, max_legs: maxLegs, limit: maxCandidates + 1,
    }).rows;
  } finally {
    db.rollback();
  }

  const truncated = rows.length > maxCandidates;
  const routes = rows.slice(0, maxCandidates)
    .filter(({ codes }) => new Set(codes).size === codes.length)
    .map(({ codes, airlines }) => ({
      name: codes.join(" -> "),
      legs: airlines.map((airline, index) => ({
        leg_order: index + 1, origin: codes[index], destination: codes[index + 1], airline,
      })),
    }));
  const results = routes.length
    ? compareRoutes(execCypher, queries, {
      traveler, bags, items, routes, trip_date: tripDate, existing_traveler_id: existingTravelerId, _allow_single: true,
    }).routes
    : [];
  const candidates = [];
  const excluded = [];
  for (const [index, result] of results.entries()) {
    const report = result.report;
    const bans = report.decisions.filter((decision) => decision.action === "ban");
    const aggregateBans = report.aggregation_violations.filter((violation) => violation.action === "ban");
    const entry = {
      route: routes[index], report,
      classification: bans.length || aggregateBans.length ? "modeled_ban" : "not_excluded_by_modeled_ban",
    };
    (bans.length || aggregateBans.length ? excluded : candidates).push(entry);
  }
  return {
    origin, destination, max_legs: maxLegs, truncated, candidates, excluded,
    note: "Invented example connections only: not flight schedules, actual operating airlines, " +
      "bookable journeys or travel clearance. Transit mode and recheck facts are unspecified. " +
      "No modeled ban does not mean safe or permitted; inspect every verification and obligation. " +
      "The network is incomplete and temporary graph edges and itineraries are rolled back.",
  };
}
