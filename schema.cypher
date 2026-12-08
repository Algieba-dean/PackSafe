// PackSafe Knowledge Graph Schema & Ontology Constraints (Relate 1.5+ / Neo4j 5.x)
// Executed idempotently by src/ingest/ingest.py::ensure_schema()

// --- Node Key & Uniqueness Constraints ---
CREATE CONSTRAINT reg_cat_code IF NOT EXISTS FOR (n:RegCategory) REQUIRE n.code IS UNIQUE;
CREATE CONSTRAINT reg_body_code IF NOT EXISTS FOR (n:RegBody) REQUIRE n.code IS UNIQUE;
CREATE CONSTRAINT airline_code IF NOT EXISTS FOR (n:Airline) REQUIRE n.code IS UNIQUE;
CREATE CONSTRAINT country_code IF NOT EXISTS FOR (n:Country) REQUIRE n.code IS UNIQUE;
CREATE CONSTRAINT bloc_code IF NOT EXISTS FOR (n:Bloc) REQUIRE n.code IS UNIQUE;
CREATE CONSTRAINT airport_code IF NOT EXISTS FOR (n:Airport) REQUIRE n.code IS UNIQUE;
CREATE CONSTRAINT rule_tier_id IF NOT EXISTS FOR (n:RuleTier) REQUIRE n.id IS UNIQUE;
CREATE CONSTRAINT evidence_id IF NOT EXISTS FOR (n:Evidence) REQUIRE n.id IS UNIQUE;
CREATE CONSTRAINT item_id IF NOT EXISTS FOR (n:Item) REQUIRE n.id IS UNIQUE;
CREATE CONSTRAINT comp_id IF NOT EXISTS FOR (n:Component) REQUIRE n.id IS NODE KEY;
CREATE CONSTRAINT itin_id IF NOT EXISTS FOR (n:Itinerary) REQUIRE n.id IS UNIQUE;
CREATE CONSTRAINT feedback_id IF NOT EXISTS FOR (n:TravelerFeedback) REQUIRE n.id IS UNIQUE;
CREATE CONSTRAINT batch_id IF NOT EXISTS FOR (n:LearningBatch) REQUIRE n.id IS UNIQUE;
CREATE CONSTRAINT manifest_id IF NOT EXISTS FOR (n:StoreManifest) REQUIRE n.id IS UNIQUE;

// --- Ontology Property & Relationship Invariants ---
CREATE CONSTRAINT rule_action_nn IF NOT EXISTS FOR (n:RuleTier) REQUIRE n.action IS NOT NULL;
CREATE CONSTRAINT rule_place_nn IF NOT EXISTS FOR (n:RuleTier) REQUIRE n.placement IS NOT NULL;
CREATE CONSTRAINT ev_url_nn IF NOT EXISTS FOR (n:Evidence) REQUIRE n.source_url IS NOT NULL;
CREATE CONSTRAINT ev_quote_nn IF NOT EXISTS FOR (n:Evidence) REQUIRE n.quote IS NOT NULL;
CREATE CONSTRAINT ev_tier_nn IF NOT EXISTS FOR (n:Evidence) REQUIRE n.provenance_tier IS NOT NULL;
CREATE CONSTRAINT transit_recheck_nn IF NOT EXISTS FOR (n:Transit) REQUIRE n.recheck_baggage IS NOT NULL;
CREATE CONSTRAINT rel_enforces_scope_nn IF NOT EXISTS FOR ()-[r:ENFORCES]->() REQUIRE r.scope IS NOT NULL;

// --- Fulltext Search Index ---
CREATE FULLTEXT INDEX item_ft IF NOT EXISTS FOR (n:Item) ON EACH [n.name, n.aliases_text, n.description];

// --- Vector Search Index (created in hybrid mode by ingest_item_embeddings) ---
// CREATE VECTOR INDEX item_vec IF NOT EXISTS FOR (n:Item) ON (n.embedding) OPTIONS {indexConfig: {`vector.dimensions`: 384, `vector.similarity_function`: 'cosine'}};
