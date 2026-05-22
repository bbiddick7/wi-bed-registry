-- =====================================================================
-- Wisconsin Psychiatric Bed & Acuity Registry
-- Schema v0.1 — DuckDB-compatible (also runs on Postgres with minor edits)
--
-- Author: North Bridge Solutions
-- Purpose: Statewide registry to match Chapter 51 emergency detention
--          patients to appropriate psychiatric beds in real time, and
--          to create the first structured dataset of referral refusals
--          in Wisconsin.
--
-- Design notes:
--   - Four core entities: facility, bed_type, bed_inventory, referral_attempt
--   - bed_inventory is the dynamic table; everything else is reference data
--   - referral_attempt is the analytics gold — every query and outcome logged
--   - All timestamps in UTC; convert at presentation layer
--   - Soft deletes via `is_active` flag on reference tables
-- =====================================================================


-- ---------------------------------------------------------------------
-- LOOKUP / ENUM TABLES
-- Using tables rather than native ENUMs for portability and easier
-- governance updates (adding a refusal reason shouldn't require a migration).
-- ---------------------------------------------------------------------

CREATE TABLE setting_type (
    setting_type_id     VARCHAR PRIMARY KEY,
    description         VARCHAR NOT NULL,
    is_inpatient        BOOLEAN NOT NULL,
    sort_order          INTEGER
);

INSERT INTO setting_type VALUES
    ('STATE_MHI',       'State Mental Health Institute (Winnebago, Mendota)', TRUE,  10),
    ('PRIVATE_PSYCH',   'Private psychiatric hospital',                       TRUE,  20),
    ('GENERAL_PSYCH',   'General hospital with psychiatric unit',             TRUE,  30),
    ('CSU',             'Crisis Stabilization Unit',                          TRUE,  40),
    ('PEER_RESPITE',    'Peer-run respite',                                   FALSE, 50),
    ('CBRF_PSYCH',      'Community-Based Residential Facility (psych)',       FALSE, 60),
    ('DETOX_PSYCH',     'Detox with psychiatric capacity',                    TRUE,  70),
    ('OBS_23HR',        '23-hour observation / crisis assessment',            TRUE,  80);


CREATE TABLE legal_status (
    legal_status_id     VARCHAR PRIMARY KEY,
    description         VARCHAR NOT NULL,
    statute_ref         VARCHAR,
    is_involuntary      BOOLEAN NOT NULL
);

INSERT INTO legal_status VALUES
    ('VOLUNTARY',       'Voluntary admission',                          NULL,           FALSE),
    ('ED_5115',         'Emergency detention',                          'Wis. 51.15',   TRUE),
    ('COMMIT_5120',     'Final commitment',                             'Wis. 51.20',   TRUE),
    ('PROT_PLACE_55',   'Protective placement',                         'Wis. 55',      TRUE),
    ('FORENSIC_NGI',    'Not guilty by reason of mental disease',       'Wis. 971.17',  TRUE),
    ('FORENSIC_IST',    'Incompetent to stand trial',                   'Wis. 971.14',  TRUE),
    ('MINOR_5113',      'Minor admission',                              'Wis. 51.13',   FALSE);


CREATE TABLE refusal_reason (
    refusal_reason_id   VARCHAR PRIMARY KEY,
    category            VARCHAR NOT NULL,
    description         VARCHAR NOT NULL,
    is_clinical         BOOLEAN NOT NULL,
    is_capacity         BOOLEAN NOT NULL,
    is_administrative   BOOLEAN NOT NULL
);

-- Controlled vocabulary — this is the analytical heart of the registry.
-- Free-text refusal reasons would destroy the dataset; structured codes
-- make it possible to see patterns like "10% of refusals are insurance,
-- 30% are medical complexity, 40% are behavioral acuity."
INSERT INTO refusal_reason VALUES
    ('NO_BED',              'CAPACITY',        'No beds available',                                  FALSE, TRUE,  FALSE),
    ('STAFFING',            'CAPACITY',        'Bed exists but insufficient staffing',               FALSE, TRUE,  FALSE),
    ('MED_COMPLEX',         'CLINICAL',        'Medical complexity exceeds facility capability',      TRUE,  FALSE, FALSE),
    ('MED_NOT_CLEARED',     'CLINICAL',        'Patient not medically cleared',                       TRUE,  FALSE, FALSE),
    ('BEHAV_ACUITY',        'CLINICAL',        'Behavioral acuity exceeds facility capability',       TRUE,  FALSE, FALSE),
    ('AGGRESSION',          'CLINICAL',        'Aggression / violence risk exceeds ceiling',          TRUE,  FALSE, FALSE),
    ('ELOPEMENT',           'CLINICAL',        'Elopement risk exceeds facility security',            TRUE,  FALSE, FALSE),
    ('SUBSTANCE_COOCCUR',   'CLINICAL',        'Substance use co-occurrence outside scope',           TRUE,  FALSE, FALSE),
    ('AGE_OUTSIDE',         'CLINICAL',        'Age outside accepted range',                          TRUE,  FALSE, FALSE),
    ('FORENSIC',            'CLINICAL',        'Forensic status not accepted',                        TRUE,  FALSE, FALSE),
    ('INSURANCE',           'ADMINISTRATIVE',  'Insurance not accepted',                              FALSE, FALSE, TRUE),
    ('COUNTY_OF_ORIGIN',    'ADMINISTRATIVE',  'County of origin not in service district',            FALSE, FALSE, TRUE),
    ('COURT_ORDER_SPEC',    'ADMINISTRATIVE',  'Court order specifies different facility',            FALSE, FALSE, TRUE),
    ('PRIOR_DISCHARGE',     'ADMINISTRATIVE',  'Prior against-medical-advice / behavioral ban',       FALSE, FALSE, TRUE),
    ('OTHER',               'OTHER',           'Other (requires free-text explanation)',              FALSE, FALSE, FALSE);


-- ---------------------------------------------------------------------
-- CORE ENTITY: FACILITY
-- One row per physical site. Roughly 80–120 rows for Wisconsin.
-- ---------------------------------------------------------------------

CREATE TABLE facility (
    facility_id             VARCHAR PRIMARY KEY,           -- e.g. 'WMHI', 'MMHI', 'AURORA_PSYCH_MKE'
    facility_name           VARCHAR NOT NULL,
    setting_type_id         VARCHAR NOT NULL REFERENCES setting_type(setting_type_id),
    operating_entity        VARCHAR NOT NULL,              -- 'WI DHS', 'Aurora Health Care', etc.
    address_line1           VARCHAR,
    city                    VARCHAR NOT NULL,
    county                  VARCHAR NOT NULL,
    state                   VARCHAR DEFAULT 'WI',
    zip                     VARCHAR,
    latitude                DOUBLE,                        -- for transport radius calculations
    longitude               DOUBLE,
    main_phone              VARCHAR,
    referral_phone          VARCHAR,                       -- 24/7 referral line
    referral_email          VARCHAR,
    dhs_service_district    VARCHAR,                       -- per Wis. statute service district assignments
    is_active               BOOLEAN DEFAULT TRUE,
    created_at              TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    updated_at              TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);


-- ---------------------------------------------------------------------
-- CORE ENTITY: BED_TYPE
-- The matching layer. One facility has many bed_types.
-- A "bed_type" is a category of bed at a facility with consistent
-- admission criteria — NOT a physical bed.
--
-- Example rows for Winnebago MHI:
--   WMHI / adult_civil_involuntary  (capacity 80, accepts ED_5115, ages 18-64)
--   WMHI / adult_forensic           (capacity 60, accepts FORENSIC_NGI/IST, ages 18+)
--   WMHI / adolescent_civil         (capacity 24, accepts ED_5115, ages 12-17)
-- ---------------------------------------------------------------------

CREATE TABLE bed_type (
    bed_type_id                 VARCHAR PRIMARY KEY,       -- composite-style id, e.g. 'WMHI_ADULT_CIVIL'
    facility_id                 VARCHAR NOT NULL REFERENCES facility(facility_id),
    bed_type_name               VARCHAR NOT NULL,          -- 'Adult Civil Involuntary', etc.

    -- Age range (NULL = no limit)
    min_age                     INTEGER,
    max_age                     INTEGER,

    -- Acuity ceiling: 1 (low, e.g. peer respite) to 5 (highest, state MHI forensic)
    min_acuity                  INTEGER CHECK (min_acuity BETWEEN 1 AND 5),
    max_acuity                  INTEGER CHECK (max_acuity BETWEEN 1 AND 5),

    -- Clinical capability flags
    accepts_medical_complex     BOOLEAN DEFAULT FALSE,     -- e.g. vent, dialysis, complex meds
    accepts_substance_cooccur   BOOLEAN DEFAULT TRUE,
    accepts_aggression_high     BOOLEAN DEFAULT FALSE,
    accepts_elopement_high      BOOLEAN DEFAULT FALSE,
    accepts_developmental_dx    BOOLEAN DEFAULT FALSE,

    -- Administrative
    accepts_uninsured           BOOLEAN DEFAULT FALSE,
    accepts_medicaid            BOOLEAN DEFAULT TRUE,
    accepts_medicare            BOOLEAN DEFAULT TRUE,

    -- Capacity (static — the maximum this bed type can ever hold)
    licensed_capacity           INTEGER NOT NULL,

    is_active                   BOOLEAN DEFAULT TRUE,
    notes                       VARCHAR,
    created_at                  TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    updated_at                  TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);


-- Join table: which legal statuses each bed type accepts.
-- Many-to-many because most bed types accept several statuses.
CREATE TABLE bed_type_legal_status (
    bed_type_id         VARCHAR NOT NULL REFERENCES bed_type(bed_type_id),
    legal_status_id     VARCHAR NOT NULL REFERENCES legal_status(legal_status_id),
    PRIMARY KEY (bed_type_id, legal_status_id)
);


-- ---------------------------------------------------------------------
-- CORE ENTITY: BED_INVENTORY
-- The dynamic table — one row per bed_type per snapshot.
-- This is what gets pushed via PUT /beds/{facility}/{bed_type} from EHRs.
--
-- We append rather than update so we have a full history of availability
-- (essential for retrospective analysis: "what was bed availability at
-- 11pm on the night this patient was transported 180 miles?").
-- ---------------------------------------------------------------------

CREATE TABLE bed_inventory (
    inventory_id            BIGINT PRIMARY KEY,            -- use sequence in Postgres
    bed_type_id             VARCHAR NOT NULL REFERENCES bed_type(bed_type_id),
    snapshot_at             TIMESTAMP NOT NULL,            -- when this count was taken
    reported_at             TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,  -- when it hit the registry

    current_census          INTEGER NOT NULL,              -- patients currently occupying
    beds_on_hold            INTEGER DEFAULT 0,             -- reserved for inbound transfers
    beds_offline            INTEGER DEFAULT 0,             -- staffing/maintenance unavailable
    -- (beds_available is derived in v_current_bed_inventory below, since
    --  DuckDB doesn't allow subqueries in generated columns)

    reporter_user_id        VARCHAR,                       -- who pushed this update
    reporter_source         VARCHAR,                       -- 'EHR_API' | 'WEB_FORM' | 'MANUAL'

    notes                   VARCHAR
);

CREATE INDEX idx_bed_inv_lookup ON bed_inventory(bed_type_id, snapshot_at DESC);


-- View for "latest" inventory — what GET /beds/search actually hits.
CREATE VIEW v_current_bed_inventory AS
SELECT
    bi.*,
    bt.facility_id,
    bt.bed_type_name,
    bt.licensed_capacity,
    (bt.licensed_capacity - bi.current_census - bi.beds_on_hold - bi.beds_offline) AS beds_available,
    EXTRACT(EPOCH FROM (CURRENT_TIMESTAMP - bi.reported_at)) / 3600.0 AS hours_since_update,
    CASE
        WHEN EXTRACT(EPOCH FROM (CURRENT_TIMESTAMP - bi.reported_at)) / 3600.0 > 4 THEN TRUE
        ELSE FALSE
    END AS is_stale
FROM bed_inventory bi
JOIN bed_type bt ON bt.bed_type_id = bi.bed_type_id
QUALIFY ROW_NUMBER() OVER (PARTITION BY bi.bed_type_id ORDER BY bi.snapshot_at DESC) = 1;


-- ---------------------------------------------------------------------
-- CORE ENTITY: REFERRAL_ATTEMPT
-- The analytics gold. Every query → contact → outcome logged with
-- structured refusal reason. After six months of data this becomes
-- the first quantitative picture of why Wisconsin patients end up
-- where they do.
--
-- Privacy: no patient-identifying fields. patient_ref_hash is a
-- one-way hash maintained at the county level so longitudinal
-- patterns can be studied without exposing PHI to the registry.
-- ---------------------------------------------------------------------

CREATE TABLE referral_attempt (
    referral_id                 BIGINT PRIMARY KEY,
    initiated_at                TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,

    -- WHO is referring
    originating_county          VARCHAR NOT NULL,
    originating_entity          VARCHAR,                   -- 'County Crisis', 'ED', 'Law Enforcement', etc.
    referring_clinician_id      VARCHAR,                   -- registry-internal ID, not PHI

    -- WHO is being referred (no PHI — hashed reference + clinical attributes only)
    patient_ref_hash            VARCHAR,                   -- county-side hash for longitudinal tracking
    patient_age                 INTEGER,
    patient_legal_status_id     VARCHAR REFERENCES legal_status(legal_status_id),
    patient_acuity              INTEGER CHECK (patient_acuity BETWEEN 1 AND 5),

    -- Clinical attributes that drive matching
    has_medical_complex         BOOLEAN DEFAULT FALSE,
    has_substance_cooccur       BOOLEAN DEFAULT FALSE,
    aggression_risk             INTEGER CHECK (aggression_risk BETWEEN 1 AND 5),
    elopement_risk              INTEGER CHECK (elopement_risk BETWEEN 1 AND 5),
    has_developmental_dx        BOOLEAN DEFAULT FALSE,

    -- WHERE was the referral attempted
    target_facility_id          VARCHAR NOT NULL REFERENCES facility(facility_id),
    target_bed_type_id          VARCHAR REFERENCES bed_type(bed_type_id),

    -- OUTCOME
    outcome                     VARCHAR NOT NULL CHECK (outcome IN ('ACCEPTED','REFUSED','PENDING','WITHDRAWN')),
    refusal_reason_id           VARCHAR REFERENCES refusal_reason(refusal_reason_id),
    refusal_notes               VARCHAR,                   -- only used when reason = 'OTHER'

    -- Timing
    decision_at                 TIMESTAMP,
    response_minutes            INTEGER GENERATED ALWAYS AS (
        CAST(EXTRACT(EPOCH FROM (decision_at - initiated_at)) / 60 AS INTEGER)
    ) VIRTUAL,

    -- For accepted referrals: where the patient ultimately went
    final_facility_id           VARCHAR REFERENCES facility(facility_id),
    transport_miles             DOUBLE,
    transport_by_law_enf        BOOLEAN,

    created_at                  TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);

CREATE INDEX idx_referral_county   ON referral_attempt(originating_county, initiated_at DESC);
CREATE INDEX idx_referral_facility ON referral_attempt(target_facility_id, initiated_at DESC);
CREATE INDEX idx_referral_outcome  ON referral_attempt(outcome, refusal_reason_id);


-- ---------------------------------------------------------------------
-- ANALYTICS VIEWS
-- These are the queries that turn the registry from a directory into
-- a policy instrument. Each one answers a question Wisconsin currently
-- cannot answer with data.
-- ---------------------------------------------------------------------

-- Q: Which facilities refuse the most, and why?
CREATE VIEW v_refusal_patterns AS
SELECT
    f.facility_id,
    f.facility_name,
    f.setting_type_id,
    rr.category               AS refusal_category,
    rr.description            AS refusal_reason,
    COUNT(*)                  AS refusal_count,
    COUNT(*) FILTER (WHERE ra.outcome = 'REFUSED') * 1.0 /
        NULLIF(COUNT(*), 0)   AS refusal_rate
FROM referral_attempt ra
JOIN facility f       ON f.facility_id = ra.target_facility_id
LEFT JOIN refusal_reason rr ON rr.refusal_reason_id = ra.refusal_reason_id
GROUP BY f.facility_id, f.facility_name, f.setting_type_id, rr.category, rr.description;


-- Q: For each county, how far do patients actually travel, and why?
CREATE VIEW v_county_transport_burden AS
SELECT
    ra.originating_county,
    COUNT(*)                              AS total_referrals,
    AVG(ra.transport_miles)               AS avg_transport_miles,
    PERCENTILE_CONT(0.5) WITHIN GROUP (ORDER BY ra.transport_miles) AS median_transport_miles,
    MAX(ra.transport_miles)               AS max_transport_miles,
    COUNT(*) FILTER (WHERE ra.transport_by_law_enf) * 1.0 /
        NULLIF(COUNT(*), 0)               AS pct_law_enforcement_transport,
    COUNT(*) FILTER (WHERE ra.final_facility_id IN ('WMHI','MMHI')) * 1.0 /
        NULLIF(COUNT(*), 0)               AS pct_to_state_mhi
FROM referral_attempt ra
WHERE ra.outcome = 'ACCEPTED'
GROUP BY ra.originating_county;


-- Q: How often does a patient get refused N times before placement?
-- (The "phone tree" metric — the thing the registry is meant to kill.)
CREATE VIEW v_placement_friction AS
WITH numbered AS (
    SELECT
        patient_ref_hash,
        initiated_at,
        outcome,
        ROW_NUMBER() OVER (PARTITION BY patient_ref_hash ORDER BY initiated_at) AS attempt_num
    FROM referral_attempt
    WHERE patient_ref_hash IS NOT NULL
)
SELECT
    patient_ref_hash,
    COUNT(*)                                          AS total_attempts,
    COUNT(*) FILTER (WHERE outcome = 'REFUSED')       AS refusals_before_placement,
    MAX(attempt_num) FILTER (WHERE outcome = 'ACCEPTED') AS attempt_of_acceptance
FROM numbered
GROUP BY patient_ref_hash;
