"""
Smoke test for the WI Psychiatric Bed Registry schema.
Loads the DDL, seeds a small amount of realistic data,
and exercises each analytics view.
"""
import duckdb

con = duckdb.connect(':memory:')
with open('schema.sql','r') as f:
    con.execute(f.read())

# --- Seed 4 facilities (2 state MHI + 2 community) ---
con.execute("""
INSERT INTO facility (facility_id, facility_name, setting_type_id, operating_entity,
                      city, county, dhs_service_district, latitude, longitude) VALUES
    ('WMHI', 'Winnebago Mental Health Institute', 'STATE_MHI',     'WI DHS',           'Oshkosh',  'Winnebago', 'NORTH', 44.025, -88.541),
    ('MMHI', 'Mendota Mental Health Institute',   'STATE_MHI',     'WI DHS',           'Madison',  'Dane',      'SOUTH', 43.140, -89.428),
    ('AURORA_PSYCH_MKE','Aurora Psychiatric Hospital','PRIVATE_PSYCH','Aurora Health', 'Wauwatosa','Milwaukee', 'SOUTH', 43.057, -88.044),
    ('IOWA_CSU','Iowa County Crisis Stabilization Unit','CSU',     'Iowa County HS',   'Dodgeville','Iowa',     'SOUTH', 42.961, -90.130);
""")

# --- Seed bed types ---
con.execute("""
INSERT INTO bed_type (bed_type_id, facility_id, bed_type_name, min_age, max_age,
                      min_acuity, max_acuity, accepts_medical_complex, accepts_aggression_high,
                      accepts_elopement_high, accepts_uninsured, licensed_capacity) VALUES
    ('WMHI_ADULT_CIVIL',  'WMHI','Adult Civil Involuntary', 18, 64, 3, 5, FALSE, TRUE,  TRUE,  TRUE, 80),
    ('WMHI_ADOL_CIVIL',   'WMHI','Adolescent Civil',        12, 17, 3, 5, FALSE, TRUE,  TRUE,  TRUE, 24),
    ('MMHI_FORENSIC',     'MMHI','Adult Forensic',          18, 99, 4, 5, TRUE,  TRUE,  TRUE,  TRUE, 60),
    ('AURORA_ADULT',      'AURORA_PSYCH_MKE','Adult Acute', 18, 64, 2, 4, FALSE, FALSE, FALSE, FALSE,40),
    ('IOWA_CSU_ADULT',    'IOWA_CSU','Adult Crisis Stab',   18, 99, 1, 3, FALSE, FALSE, FALSE, TRUE, 8);
""")

con.execute("""
INSERT INTO bed_type_legal_status VALUES
    ('WMHI_ADULT_CIVIL','ED_5115'), ('WMHI_ADULT_CIVIL','COMMIT_5120'),
    ('WMHI_ADOL_CIVIL', 'ED_5115'), ('WMHI_ADOL_CIVIL','MINOR_5113'),
    ('MMHI_FORENSIC',   'FORENSIC_NGI'), ('MMHI_FORENSIC','FORENSIC_IST'),
    ('AURORA_ADULT',    'VOLUNTARY'), ('AURORA_ADULT','ED_5115'),
    ('IOWA_CSU_ADULT',  'VOLUNTARY'), ('IOWA_CSU_ADULT','ED_5115');
""")

# --- Seed bed inventory snapshots (latest only, for simplicity) ---
con.execute("""
INSERT INTO bed_inventory (inventory_id, bed_type_id, snapshot_at, current_census,
                           beds_on_hold, beds_offline, reporter_source) VALUES
    (1,'WMHI_ADULT_CIVIL', CURRENT_TIMESTAMP, 78, 2, 0, 'EHR_API'),
    (2,'WMHI_ADOL_CIVIL',  CURRENT_TIMESTAMP, 22, 1, 0, 'EHR_API'),
    (3,'MMHI_FORENSIC',    CURRENT_TIMESTAMP, 58, 0, 2, 'EHR_API'),
    (4,'AURORA_ADULT',     CURRENT_TIMESTAMP, 39, 1, 0, 'WEB_FORM'),
    (5,'IOWA_CSU_ADULT',   CURRENT_TIMESTAMP,  6, 0, 0, 'WEB_FORM');
""")

# --- Seed referral attempts: a realistic Iowa County scenario ---
# A 34-year-old in Iowa County under emergency detention. Crisis clinician
# tries the local CSU (no beds), Aurora (refused — uninsured), and ends up
# at WMHI 150 miles away.
con.execute("""
INSERT INTO referral_attempt (referral_id, initiated_at, originating_county, originating_entity,
                              patient_ref_hash, patient_age, patient_legal_status_id, patient_acuity,
                              aggression_risk, elopement_risk,
                              target_facility_id, target_bed_type_id,
                              outcome, refusal_reason_id, decision_at,
                              final_facility_id, transport_miles, transport_by_law_enf) VALUES
    (1, '2026-05-18 22:14:00', 'Iowa', 'County Crisis',
     'hash_pt001', 34, 'ED_5115', 4, 3, 2,
     'IOWA_CSU','IOWA_CSU_ADULT','REFUSED','NO_BED',     '2026-05-18 22:21:00', NULL, NULL, NULL),
    (2, '2026-05-18 22:28:00', 'Iowa', 'County Crisis',
     'hash_pt001', 34, 'ED_5115', 4, 3, 2,
     'AURORA_PSYCH_MKE','AURORA_ADULT','REFUSED','INSURANCE','2026-05-18 22:55:00', NULL, NULL, NULL),
    (3, '2026-05-18 23:10:00', 'Iowa', 'County Crisis',
     'hash_pt001', 34, 'ED_5115', 4, 3, 2,
     'WMHI','WMHI_ADULT_CIVIL','ACCEPTED', NULL,         '2026-05-18 23:45:00',
     'WMHI', 152.0, TRUE);
""")

print('=== v_current_bed_inventory ===')
print(con.execute("""
    SELECT facility_id, bed_type_name, licensed_capacity, current_census,
           beds_available, is_stale
    FROM v_current_bed_inventory
    ORDER BY facility_id
""").fetchdf().to_string(index=False))

print('\n=== v_refusal_patterns ===')
print(con.execute("""
    SELECT facility_id, refusal_category, refusal_reason, refusal_count
    FROM v_refusal_patterns
    WHERE refusal_reason IS NOT NULL
    ORDER BY refusal_count DESC
""").fetchdf().to_string(index=False))

print('\n=== v_county_transport_burden ===')
print(con.execute("""
    SELECT originating_county, total_referrals, avg_transport_miles,
           pct_law_enforcement_transport, pct_to_state_mhi
    FROM v_county_transport_burden
""").fetchdf().to_string(index=False))

print('\n=== v_placement_friction ===')
print(con.execute("""
    SELECT patient_ref_hash, total_attempts, refusals_before_placement,
           attempt_of_acceptance
    FROM v_placement_friction
""").fetchdf().to_string(index=False))
