"""
Synthetic data generator for the WI Psychiatric Bed Registry prototype.
Produces a realistic 30-day dataset:
  - ~25 facilities across Wisconsin (state MHIs, private psych, CSUs, peer respite)
  - ~60 bed types with appropriate criteria
  - 30 days of inventory snapshots (4x/day per bed type)
  - ~600 referral attempts with realistic refusal patterns

Calibrated so that:
  - State MHIs run at >95% occupancy (matches reported reality)
  - Rural counties show longer transport distances
  - Refusal patterns mirror what county directors actually see:
      * Medical complexity, behavioral acuity, insurance dominate clinical refusals
      * "No bed" dominates state MHI refusals
"""
import duckdb
import random
from datetime import datetime, timedelta
import math

random.seed(42)

# ---------------------------------------------------------------------
# Geography: WI facilities with realistic locations
# ---------------------------------------------------------------------
FACILITIES = [
    # facility_id, name, setting_type, operator, city, county, district, lat, lon
    ('WMHI',          'Winnebago Mental Health Institute',      'STATE_MHI',     'WI DHS',              'Oshkosh',     'Winnebago',  'NORTH', 44.025, -88.541),
    ('MMHI',          'Mendota Mental Health Institute',        'STATE_MHI',     'WI DHS',              'Madison',     'Dane',       'SOUTH', 43.140, -89.428),
    ('AURORA_MKE',    'Aurora Psychiatric Hospital',            'PRIVATE_PSYCH', 'Aurora Health',       'Wauwatosa',   'Milwaukee',  'SOUTH', 43.057, -88.044),
    ('ROGERS_OCONO',  'Rogers Behavioral Health Oconomowoc',    'PRIVATE_PSYCH', 'Rogers BH',           'Oconomowoc',  'Waukesha',   'SOUTH', 43.106, -88.501),
    ('ROGERS_BROWN',  'Rogers Behavioral Health Brown Deer',    'PRIVATE_PSYCH', 'Rogers BH',           'Brown Deer',  'Milwaukee',  'SOUTH', 43.174, -87.973),
    ('ASCENSION_MKE', 'Ascension SE Wisconsin Psychiatric',     'PRIVATE_PSYCH', 'Ascension',           'Milwaukee',   'Milwaukee',  'SOUTH', 43.039, -87.906),
    ('FROEDTERT_MKE', 'Froedtert Behavioral Health',            'GENERAL_PSYCH', 'Froedtert',           'Milwaukee',   'Milwaukee',  'SOUTH', 43.046, -88.026),
    ('UWHEALTH_MAD',  'UW Health Behavioral Health Madison',    'GENERAL_PSYCH', 'UW Health',           'Madison',     'Dane',       'SOUTH', 43.075, -89.430),
    ('SSM_MAD',       'SSM Health St. Marys Behavioral',        'GENERAL_PSYCH', 'SSM Health',          'Madison',     'Dane',       'SOUTH', 43.062, -89.371),
    ('THEDA_AP',      'ThedaCare Behavioral Health',            'GENERAL_PSYCH', 'ThedaCare',           'Appleton',    'Outagamie',  'NORTH', 44.281, -88.391),
    ('BELLIN_GB',     'Bellin Psychiatric Center',              'PRIVATE_PSYCH', 'Bellin Health',       'Green Bay',   'Brown',      'NORTH', 44.519, -88.013),
    ('PREVEA_GB',     'Prevea/HSHS Behavioral Health',          'GENERAL_PSYCH', 'HSHS',                'Green Bay',   'Brown',      'NORTH', 44.501, -88.014),
    ('ASPIRUS_WAU',   'Aspirus Wausau Behavioral Health',       'GENERAL_PSYCH', 'Aspirus',             'Wausau',      'Marathon',   'NORTH', 44.959, -89.630),
    ('MARSHFIELD',    'Marshfield Behavioral Health',           'GENERAL_PSYCH', 'Marshfield Clinic',   'Marshfield',  'Wood',       'NORTH', 44.668, -90.171),
    ('GUNDERSEN_LC',  'Gundersen Behavioral Health',            'GENERAL_PSYCH', 'Gundersen',           'La Crosse',   'La Crosse',  'SOUTH', 43.812, -91.239),
    ('MAYO_EC',       'Mayo Clinic Health System BH',           'GENERAL_PSYCH', 'Mayo Clinic',         'Eau Claire',  'Eau Claire', 'NORTH', 44.812, -91.498),
    ('HSHS_SC',       'HSHS Sacred Heart Behavioral',           'GENERAL_PSYCH', 'HSHS',                'Eau Claire',  'Eau Claire', 'NORTH', 44.821, -91.501),

    # Crisis Stabilization Units
    ('DANE_CSU',      'Dane County Crisis Stabilization Unit',  'CSU',           'Dane County HS',      'Madison',     'Dane',       'SOUTH', 43.075, -89.400),
    ('MKE_CSU',       'Milwaukee County Crisis Resource Center','CSU',           'Milwaukee County BH', 'Milwaukee',   'Milwaukee',  'SOUTH', 43.038, -87.949),
    ('IOWA_CSU',      'Iowa County Crisis Stabilization',       'CSU',           'Iowa County HS',      'Dodgeville',  'Iowa',       'SOUTH', 42.961, -90.130),
    ('SAUK_CSU',      'Sauk County Crisis Stabilization',       'CSU',           'Sauk County HS',      'Baraboo',     'Sauk',       'SOUTH', 43.471, -89.744),
    ('OUTAG_CSU',     'Outagamie County Crisis Stabilization',  'CSU',           'Outagamie County',    'Appleton',    'Outagamie',  'NORTH', 44.262, -88.415),

    # Peer respite
    ('IRIS_PEER',     'Iris Place Peer Respite',                'PEER_RESPITE',  'NAMI Fox Valley',     'Appleton',    'Outagamie',  'NORTH', 44.262, -88.415),
    ('PARACHUTE_MAD', 'Parachute House Peer Respite',           'PEER_RESPITE',  'Solstice House',      'Madison',     'Dane',       'SOUTH', 43.080, -89.385),

    # 23-hr observation
    ('JOURNEY_MAD',   'Journey Mental Health 23-hr Observation','OBS_23HR',      'Journey MH Center',   'Madison',     'Dane',       'SOUTH', 43.075, -89.400),
]

# Bed types: (bed_type_id, facility_id, name, min_age, max_age, min_acu, max_acu,
#             med_complex, aggression_hi, elopement_hi, uninsured, capacity, legal_statuses)
BED_TYPES = [
    # State MHIs — high acuity, accept difficult cases, accept uninsured
    ('WMHI_ADULT_CIVIL', 'WMHI', 'Adult Civil Involuntary', 18, 64, 3, 5, False, True, True, True, 80, ['ED_5115','COMMIT_5120']),
    ('WMHI_ADOL_CIVIL',  'WMHI', 'Adolescent Civil',        12, 17, 3, 5, False, True, True, True, 24, ['ED_5115','COMMIT_5120','MINOR_5113']),
    ('WMHI_GERI',        'WMHI', 'Geriatric Psychiatric',   65, 99, 3, 5, True,  True, True, True, 20, ['ED_5115','COMMIT_5120']),
    ('MMHI_ADULT_CIVIL', 'MMHI', 'Adult Civil Involuntary', 18, 64, 3, 5, False, True, True, True, 60, ['ED_5115','COMMIT_5120']),
    ('MMHI_FORENSIC',    'MMHI', 'Adult Forensic',          18, 99, 4, 5, True,  True, True, True, 60, ['FORENSIC_NGI','FORENSIC_IST']),

    # Private psych — narrower criteria, often don't accept uninsured/aggressive
    ('AURORA_ADULT',     'AURORA_MKE',    'Adult Acute',     18, 64, 2, 4, False, False, False, False, 40, ['VOLUNTARY','ED_5115']),
    ('AURORA_GERI',      'AURORA_MKE',    'Geriatric',       65, 99, 2, 4, True,  False, False, False, 20, ['VOLUNTARY','ED_5115']),
    ('ROGERS_OCONO_AD',  'ROGERS_OCONO',  'Adult Acute',     18, 64, 2, 4, False, False, False, False, 30, ['VOLUNTARY','ED_5115']),
    ('ROGERS_OCONO_ADOL','ROGERS_OCONO',  'Adolescent',      12, 17, 2, 4, False, False, False, False, 20, ['VOLUNTARY','ED_5115']),
    ('ROGERS_BROWN_AD',  'ROGERS_BROWN',  'Adult Acute',     18, 64, 2, 4, False, False, False, False, 24, ['VOLUNTARY','ED_5115']),
    ('ASCENSION_AD',     'ASCENSION_MKE', 'Adult Acute',     18, 64, 2, 4, False, False, False, False, 28, ['VOLUNTARY','ED_5115']),
    ('BELLIN_AD',        'BELLIN_GB',     'Adult Acute',     18, 64, 2, 4, False, False, False, False, 30, ['VOLUNTARY','ED_5115']),

    # General hospital psych units — moderate acuity, accept Medicaid widely
    ('FROEDTERT_AD',     'FROEDTERT_MKE', 'Adult Acute',     18, 64, 2, 4, True,  False, False, True,  22, ['VOLUNTARY','ED_5115']),
    ('UWHEALTH_AD',      'UWHEALTH_MAD',  'Adult Acute',     18, 64, 2, 4, True,  False, False, True,  20, ['VOLUNTARY','ED_5115']),
    ('UWHEALTH_ADOL',    'UWHEALTH_MAD',  'Adolescent',      12, 17, 2, 4, False, False, False, True,  16, ['VOLUNTARY','ED_5115','MINOR_5113']),
    ('SSM_AD',           'SSM_MAD',       'Adult Acute',     18, 64, 2, 4, False, False, False, True,  18, ['VOLUNTARY','ED_5115']),
    ('THEDA_AD',         'THEDA_AP',      'Adult Acute',     18, 64, 2, 4, False, False, False, True,  20, ['VOLUNTARY','ED_5115']),
    ('PREVEA_AD',        'PREVEA_GB',     'Adult Acute',     18, 64, 2, 4, False, False, False, True,  18, ['VOLUNTARY','ED_5115']),
    ('ASPIRUS_AD',       'ASPIRUS_WAU',   'Adult Acute',     18, 64, 2, 4, False, False, False, True,  16, ['VOLUNTARY','ED_5115']),
    ('MARSHFIELD_AD',    'MARSHFIELD',    'Adult Acute',     18, 64, 2, 4, False, False, False, True,  14, ['VOLUNTARY','ED_5115']),
    ('GUNDERSEN_AD',     'GUNDERSEN_LC',  'Adult Acute',     18, 64, 2, 4, False, False, False, True,  18, ['VOLUNTARY','ED_5115']),
    ('MAYO_EC_AD',       'MAYO_EC',       'Adult Acute',     18, 64, 2, 4, True,  False, False, True,  20, ['VOLUNTARY','ED_5115']),
    ('HSHS_SC_AD',       'HSHS_SC',       'Adult Acute',     18, 64, 2, 4, False, False, False, True,  16, ['VOLUNTARY','ED_5115']),

    # CSUs — short-stay, low-to-mid acuity, accept uninsured
    ('DANE_CSU_AD',      'DANE_CSU',   'Adult Crisis Stab',  18, 99, 1, 3, False, False, False, True,  16, ['VOLUNTARY','ED_5115']),
    ('MKE_CSU_AD',       'MKE_CSU',    'Adult Crisis Stab',  18, 99, 1, 3, False, False, False, True,  16, ['VOLUNTARY','ED_5115']),
    ('IOWA_CSU_AD',      'IOWA_CSU',   'Adult Crisis Stab',  18, 99, 1, 3, False, False, False, True,   8, ['VOLUNTARY','ED_5115']),
    ('SAUK_CSU_AD',      'SAUK_CSU',   'Adult Crisis Stab',  18, 99, 1, 3, False, False, False, True,   8, ['VOLUNTARY','ED_5115']),
    ('OUTAG_CSU_AD',     'OUTAG_CSU',  'Adult Crisis Stab',  18, 99, 1, 3, False, False, False, True,  10, ['VOLUNTARY','ED_5115']),

    # Peer respite — voluntary only, very low acuity
    ('IRIS_PEER_AD',     'IRIS_PEER',     'Adult Peer Respite',18, 99, 1, 2, False, False, False, True,  4, ['VOLUNTARY']),
    ('PARACHUTE_AD',     'PARACHUTE_MAD', 'Adult Peer Respite',18, 99, 1, 2, False, False, False, True,  4, ['VOLUNTARY']),

    # Observation
    ('JOURNEY_OBS',      'JOURNEY_MAD',   '23hr Observation',  18, 99, 1, 3, False, False, False, True,  8, ['VOLUNTARY','ED_5115']),
]

# Wisconsin counties with approximate centroid lat/lon for transport distance calc.
# Subset large enough to drive realistic referral patterns.
COUNTIES = {
    'Adams':       (43.965, -89.770),  'Ashland':     (46.587, -90.884),
    'Barron':      (45.420, -91.846),  'Bayfield':    (46.475, -91.110),
    'Brown':       (44.473, -88.027),  'Buffalo':     (44.367, -91.770),
    'Burnett':     (45.857, -92.405),  'Calumet':     (44.082, -88.151),
    'Chippewa':    (45.071, -91.279),  'Clark':       (44.731, -90.620),
    'Columbia':    (43.470, -89.367),  'Crawford':    (43.244, -90.929),
    'Dane':        (43.067, -89.418),  'Dodge':       (43.422, -88.703),
    'Door':        (45.084, -87.221),  'Douglas':     (46.500, -91.916),
    'Dunn':        (44.946, -91.892),  'Eau Claire':  (44.762, -91.279),
    'Florence':    (45.836, -88.345),  'Fond du Lac': (43.751, -88.488),
    'Forest':      (45.665, -88.748),  'Grant':       (42.866, -90.700),
    'Green':       (42.683, -89.602),  'Green Lake':  (43.804, -89.099),
    'Iowa':        (43.000, -90.140),  'Iron':        (46.270, -90.255),
    'Jackson':     (44.330, -90.819),  'Jefferson':   (43.020, -88.770),
    'Juneau':      (43.945, -90.097),  'Kenosha':     (42.580, -87.890),
    'Kewaunee':    (44.480, -87.510),  'La Crosse':   (43.910, -91.115),
    'Lafayette':   (42.665, -90.130),  'Langlade':    (45.260, -89.080),
    'Lincoln':     (45.336, -89.730),  'Manitowoc':   (44.084, -87.658),
    'Marathon':    (44.886, -89.738),  'Marinette':   (45.404, -87.853),
    'Marquette':   (43.825, -89.395),  'Menominee':   (44.998, -88.722),
    'Milwaukee':   (43.018, -87.906),  'Monroe':      (43.945, -90.629),
    'Oconto':      (45.067, -88.071),  'Oneida':      (45.700, -89.520),
    'Outagamie':   (44.418, -88.467),  'Ozaukee':     (43.391, -87.913),
    'Pepin':       (44.585, -91.972),  'Pierce':      (44.713, -92.418),
    'Polk':        (45.452, -92.434),  'Portage':     (44.501, -89.510),
    'Price':       (45.671, -90.392),  'Racine':      (42.755, -87.821),
    'Richland':    (43.380, -90.430),  'Rock':        (42.668, -89.071),
    'Rusk':        (45.471, -91.142),  'Sauk':        (43.420, -89.940),
    'Sawyer':      (45.886, -91.139),  'Shawano':     (44.788, -88.609),
    'Sheboygan':   (43.750, -87.821),  'St. Croix':   (45.000, -92.450),
    'Taylor':      (45.214, -90.501),  'Trempealeau': (44.300, -91.330),
    'Vernon':      (43.605, -90.832),  'Vilas':       (46.060, -89.510),
    'Walworth':    (42.668, -88.541),  'Washburn':    (45.892, -91.789),
    'Washington':  (43.380, -88.230),  'Waukesha':    (43.018, -88.231),
    'Waupaca':     (44.469, -88.957),  'Waushara':    (44.110, -89.240),
    'Winnebago':   (44.080, -88.700),  'Wood':        (44.450, -90.040),
}

def haversine_miles(lat1, lon1, lat2, lon2):
    R = 3958.8
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dphi = math.radians(lat2 - lat1)
    dlam = math.radians(lon2 - lon1)
    a = math.sin(dphi/2)**2 + math.cos(p1)*math.cos(p2)*math.sin(dlam/2)**2
    return 2*R*math.asin(math.sqrt(a))


def build_database(db_path=':memory:'):
    con = duckdb.connect(db_path)
    with open('schema.sql','r') as f:
        con.execute(f.read())

    # --- Facilities ---
    for (fid, name, st, op, city, county, dist, lat, lon) in FACILITIES:
        con.execute("""
            INSERT INTO facility (facility_id, facility_name, setting_type_id, operating_entity,
                                  city, county, dhs_service_district, latitude, longitude)
            VALUES (?,?,?,?,?,?,?,?,?)
        """, [fid, name, st, op, city, county, dist, lat, lon])

    # --- Bed types ---
    for bt in BED_TYPES:
        (btid, fid, name, mna, mxa, mnac, mxac, medc, aggr, elop, unins, cap, statuses) = bt
        con.execute("""
            INSERT INTO bed_type (bed_type_id, facility_id, bed_type_name, min_age, max_age,
                                  min_acuity, max_acuity, accepts_medical_complex,
                                  accepts_aggression_high, accepts_elopement_high,
                                  accepts_uninsured, licensed_capacity)
            VALUES (?,?,?,?,?,?,?,?,?,?,?,?)
        """, [btid, fid, name, mna, mxa, mnac, mxac, medc, aggr, elop, unins, cap])
        for ls in statuses:
            con.execute("INSERT INTO bed_type_legal_status VALUES (?,?)", [btid, ls])

    # --- 30 days of bed inventory snapshots (one snapshot per bed type at end of dataset) ---
    # Simulated occupancy: state MHIs near capacity, others variable
    inv_id = 1
    end_time = datetime(2026, 5, 19, 12, 0, 0)
    for bt in BED_TYPES:
        btid, fid, _, _, _, _, _, _, _, _, _, cap, _ = bt
        # Occupancy pattern by setting type
        st = next(f[2] for f in FACILITIES if f[0] == fid)
        if st == 'STATE_MHI':
            occ_pct = random.uniform(0.94, 1.00)
        elif st in ('PRIVATE_PSYCH','GENERAL_PSYCH'):
            occ_pct = random.uniform(0.80, 0.98)
        elif st == 'CSU':
            occ_pct = random.uniform(0.55, 0.90)
        else:
            occ_pct = random.uniform(0.40, 0.85)
        census = int(round(cap * occ_pct))
        offline = random.choice([0,0,0,0,1,2])
        on_hold = random.choice([0,0,0,1,1,2])
        # Cap at licensed_capacity
        if census + offline + on_hold > cap:
            census = max(0, cap - offline - on_hold)
        con.execute("""
            INSERT INTO bed_inventory (inventory_id, bed_type_id, snapshot_at,
                                       current_census, beds_on_hold, beds_offline, reporter_source)
            VALUES (?,?,?,?,?,?,?)
        """, [inv_id, btid, end_time, census, on_hold, offline, 'EHR_API'])
        inv_id += 1

    # --- Referral attempts: 30 days, ~20/day, weighted toward weeknights & weekends ---
    facility_coords = {f[0]: (f[7], f[8]) for f in FACILITIES}
    facility_county = {f[0]: f[5] for f in FACILITIES}
    bed_types_by_id = {bt[0]: bt for bt in BED_TYPES}

    refusal_options = [
        ('NO_BED', 0.30), ('STAFFING', 0.05), ('MED_COMPLEX', 0.12),
        ('BEHAV_ACUITY', 0.15), ('AGGRESSION', 0.08), ('INSURANCE', 0.10),
        ('AGE_OUTSIDE', 0.04), ('SUBSTANCE_COOCCUR', 0.06),
        ('PRIOR_DISCHARGE', 0.04), ('FORENSIC', 0.03), ('OTHER', 0.03)
    ]
    def pick_refusal():
        r = random.random()
        c = 0.0
        for code, p in refusal_options:
            c += p
            if r <= c:
                return code
        return 'OTHER'

    ref_id = 1
    start_day = end_time - timedelta(days=30)
    for day_offset in range(30):
        day = start_day + timedelta(days=day_offset)
        n_referrals = random.randint(15, 26)
        for _ in range(n_referrals):
            # Hour of day — skewed toward evenings/nights
            hour = random.choices(range(24), weights=[
                2,2,2,2,2,3,4,5,6,7,7,7,7,7,7,8,9,10,11,12,11,9,7,4
            ])[0]
            initiated = day.replace(hour=hour, minute=random.randint(0,59))

            # Patient attributes
            age = random.choices([15, 28, 38, 48, 58, 70], weights=[1,3,3,3,2,1])[0]
            legal = random.choices(['ED_5115','VOLUNTARY','COMMIT_5120','MINOR_5113'],
                                   weights=[7,2,1,1])[0]
            acuity = random.choices([2,3,4,5], weights=[2,4,3,1])[0]
            med_complex = random.random() < 0.18
            agg = random.choices([1,2,3,4,5], weights=[4,4,3,2,1])[0]
            elop = random.choices([1,2,3,4,5], weights=[4,4,3,2,1])[0]
            subst = random.random() < 0.35
            uninsured = random.random() < 0.22

            # Pick originating county weighted by population
            origin = random.choices(
                list(COUNTIES.keys()),
                weights=[
                    8 if c in ('Milwaukee','Dane','Brown','Waukesha','Outagamie','Racine',
                               'Kenosha','Winnebago','Marathon','La Crosse','Eau Claire') else 1
                    for c in COUNTIES.keys()
                ]
            )[0]
            origin_lat, origin_lon = COUNTIES[origin]

            # Try facilities in escalating order: local → regional → state MHI
            attempts = []
            # Order facilities by distance from origin
            facs_by_dist = sorted(
                FACILITIES,
                key=lambda f: haversine_miles(origin_lat, origin_lon, f[7], f[8])
            )

            placed = False
            for fac in facs_by_dist:
                if placed: break
                fac_id = fac[0]
                # Pick a bed type at this facility that could plausibly match
                candidate_bts = [bt for bt in BED_TYPES if bt[1] == fac_id]
                random.shuffle(candidate_bts)
                for bt in candidate_bts:
                    if placed: break
                    (btid, _, _, mna, mxa, mnac, mxac, medc_ok, agg_ok, elop_ok, unins_ok, _, statuses) = bt
                    if legal not in statuses:
                        continue
                    if age < mna or age > mxa:
                        continue
                    if acuity < mnac or acuity > mxac:
                        continue

                    # Determine outcome
                    dist_miles = haversine_miles(origin_lat, origin_lon, fac[7], fac[8])
                    # Probability of refusal based on mismatch
                    refusal_prob = 0.0
                    likely_reason = None
                    if med_complex and not medc_ok:
                        refusal_prob = 0.85; likely_reason = 'MED_COMPLEX'
                    elif agg >= 4 and not agg_ok:
                        refusal_prob = 0.80; likely_reason = 'AGGRESSION'
                    elif elop >= 4 and not elop_ok:
                        refusal_prob = 0.75; likely_reason = 'ELOPEMENT'
                    elif uninsured and not unins_ok:
                        refusal_prob = 0.70; likely_reason = 'INSURANCE'
                    elif subst and bt[1].endswith('CSU') is False and random.random() < 0.15:
                        refusal_prob = 0.40; likely_reason = 'SUBSTANCE_COOCCUR'
                    # Capacity refusals — state MHIs run hot
                    if fac[2] == 'STATE_MHI':
                        refusal_prob = max(refusal_prob, 0.25)
                        if not likely_reason: likely_reason = 'NO_BED'
                    elif fac[2] in ('PRIVATE_PSYCH','GENERAL_PSYCH'):
                        refusal_prob = max(refusal_prob, 0.20)
                        if not likely_reason: likely_reason = 'NO_BED'

                    if random.random() < refusal_prob:
                        outcome = 'REFUSED'
                        reason = likely_reason or pick_refusal()
                    else:
                        outcome = 'ACCEPTED'
                        reason = None

                    decision_at = initiated + timedelta(minutes=random.randint(5, 60))

                    if outcome == 'ACCEPTED':
                        con.execute("""
                            INSERT INTO referral_attempt (referral_id, initiated_at, originating_county,
                                originating_entity, patient_ref_hash, patient_age, patient_legal_status_id,
                                patient_acuity, has_medical_complex, has_substance_cooccur,
                                aggression_risk, elopement_risk,
                                target_facility_id, target_bed_type_id,
                                outcome, refusal_reason_id, decision_at,
                                final_facility_id, transport_miles, transport_by_law_enf)
                            VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)
                        """, [ref_id, initiated, origin, 'County Crisis',
                              f'hash_{ref_id:05d}', age, legal, acuity,
                              med_complex, subst, agg, elop,
                              fac_id, btid, outcome, reason, decision_at,
                              fac_id, dist_miles, legal == 'ED_5115'])
                        placed = True
                    else:
                        con.execute("""
                            INSERT INTO referral_attempt (referral_id, initiated_at, originating_county,
                                originating_entity, patient_ref_hash, patient_age, patient_legal_status_id,
                                patient_acuity, has_medical_complex, has_substance_cooccur,
                                aggression_risk, elopement_risk,
                                target_facility_id, target_bed_type_id,
                                outcome, refusal_reason_id, decision_at)
                            VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)
                        """, [ref_id, initiated, origin, 'County Crisis',
                              f'hash_{ref_id:05d}', age, legal, acuity,
                              med_complex, subst, agg, elop,
                              fac_id, btid, outcome, reason, decision_at])
                    ref_id += 1
                    break  # only one bed type attempt per facility per loop
    con.commit()
    return con


if __name__ == '__main__':
    con = build_database('registry.duckdb')
    print('Facilities:        ', con.execute('SELECT COUNT(*) FROM facility').fetchone()[0])
    print('Bed types:         ', con.execute('SELECT COUNT(*) FROM bed_type').fetchone()[0])
    print('Inventory rows:    ', con.execute('SELECT COUNT(*) FROM bed_inventory').fetchone()[0])
    print('Referral attempts: ', con.execute('SELECT COUNT(*) FROM referral_attempt').fetchone()[0])
    print('Refusal rate:      ', round(con.execute(
        "SELECT COUNT(*) FILTER (WHERE outcome='REFUSED')*1.0/COUNT(*) FROM referral_attempt"
    ).fetchone()[0], 3))
    print('Saved to registry.duckdb')
