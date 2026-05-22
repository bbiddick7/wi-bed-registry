"""
Wisconsin Psychiatric Bed & Acuity Registry — Prototype Dashboard
North Bridge Solutions

Three audiences, three pages:
  1. CLINICIAN — point-of-crisis bed search with structured matching
  2. FACILITY — single-facility view of refusal patterns and inventory
  3. DHS / COUNTY — statewide analytics on placement friction and transport burden

Run:  streamlit run app.py
Data: registry.duckdb (built by seed.py)
"""
import streamlit as st
import duckdb
import pandas as pd
import math
import pydeck as pdk
from datetime import datetime

# ---------------------------------------------------------------------
# Page config & connection
# ---------------------------------------------------------------------
st.set_page_config(
    page_title="WI Psychiatric Bed Registry",
    page_icon="🏥",
    layout="wide",
)

@st.cache_resource
def get_con():
    return duckdb.connect('registry.duckdb', read_only=True)

con = get_con()

def q(sql, params=None):
    return con.execute(sql, params or []).fetchdf()

def haversine_miles(lat1, lon1, lat2, lon2):
    R = 3958.8
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dphi = math.radians(lat2 - lat1)
    dlam = math.radians(lon2 - lon1)
    a = math.sin(dphi/2)**2 + math.cos(p1)*math.cos(p2)*math.sin(dlam/2)**2
    return 2*R*math.asin(math.sqrt(a))

# County centroids (kept here so the app is self-contained)
COUNTY_COORDS = dict(q("""
    SELECT DISTINCT originating_county AS county,
           CAST(NULL AS DOUBLE) AS lat, CAST(NULL AS DOUBLE) AS lon
    FROM referral_attempt
""").set_index('county').to_dict('index'))

# Pull from facility table where possible
fac_df = q("SELECT county, AVG(latitude) lat, AVG(longitude) lon FROM facility GROUP BY county")
for _, row in fac_df.iterrows():
    COUNTY_COORDS[row['county']] = {'lat': row['lat'], 'lon': row['lon']}

# Fallback hardcoded centroids for counties without a facility
FALLBACK = {
    'Adams': (43.965, -89.770), 'Ashland': (46.587, -90.884),
    'Barron': (45.420, -91.846), 'Bayfield': (46.475, -91.110),
    'Buffalo': (44.367, -91.770), 'Burnett': (45.857, -92.405),
    'Calumet': (44.082, -88.151), 'Chippewa': (45.071, -91.279),
    'Clark': (44.731, -90.620), 'Columbia': (43.470, -89.367),
    'Crawford': (43.244, -90.929), 'Dodge': (43.422, -88.703),
    'Door': (45.084, -87.221), 'Douglas': (46.500, -91.916),
    'Dunn': (44.946, -91.892), 'Florence': (45.836, -88.345),
    'Fond du Lac': (43.751, -88.488), 'Forest': (45.665, -88.748),
    'Grant': (42.866, -90.700), 'Green': (42.683, -89.602),
    'Green Lake': (43.804, -89.099), 'Iron': (46.270, -90.255),
    'Jackson': (44.330, -90.819), 'Jefferson': (43.020, -88.770),
    'Juneau': (43.945, -90.097), 'Kenosha': (42.580, -87.890),
    'Kewaunee': (44.480, -87.510), 'Lafayette': (42.665, -90.130),
    'Langlade': (45.260, -89.080), 'Lincoln': (45.336, -89.730),
    'Manitowoc': (44.084, -87.658), 'Marinette': (45.404, -87.853),
    'Marquette': (43.825, -89.395), 'Menominee': (44.998, -88.722),
    'Monroe': (43.945, -90.629), 'Oconto': (45.067, -88.071),
    'Oneida': (45.700, -89.520), 'Ozaukee': (43.391, -87.913),
    'Pepin': (44.585, -91.972), 'Pierce': (44.713, -92.418),
    'Polk': (45.452, -92.434), 'Portage': (44.501, -89.510),
    'Price': (45.671, -90.392), 'Racine': (42.755, -87.821),
    'Richland': (43.380, -90.430), 'Rock': (42.668, -89.071),
    'Rusk': (45.471, -91.142), 'Sauk': (43.420, -89.940),
    'Sawyer': (45.886, -91.139), 'Shawano': (44.788, -88.609),
    'Sheboygan': (43.750, -87.821), 'St. Croix': (45.000, -92.450),
    'Taylor': (45.214, -90.501), 'Trempealeau': (44.300, -91.330),
    'Vernon': (43.605, -90.832), 'Vilas': (46.060, -89.510),
    'Walworth': (42.668, -88.541), 'Washburn': (45.892, -91.789),
    'Washington': (43.380, -88.230), 'Waupaca': (44.469, -88.957),
    'Waushara': (44.110, -89.240), 'Wood': (44.450, -90.040),
}
for c, (la, lo) in FALLBACK.items():
    if c not in COUNTY_COORDS or COUNTY_COORDS[c].get('lat') is None:
        COUNTY_COORDS[c] = {'lat': la, 'lon': lo}

# ---------------------------------------------------------------------
# Sidebar navigation
# ---------------------------------------------------------------------
st.sidebar.title("WI Psychiatric Bed Registry")
st.sidebar.caption("Prototype — North Bridge Solutions")

page = st.sidebar.radio(
    "View",
    ["Clinician — Bed Search",
     "Facility Dashboard",
     "DHS / County Analytics",
     "About"]
)

st.sidebar.divider()
st.sidebar.caption(f"Synthetic data — {q('SELECT COUNT(*) AS n FROM referral_attempt').iloc[0]['n']:,} referral attempts")
st.sidebar.caption(f"{q('SELECT COUNT(*) AS n FROM facility').iloc[0]['n']} facilities, {q('SELECT COUNT(*) AS n FROM bed_type').iloc[0]['n']} bed types")


# =====================================================================
# PAGE 1 — CLINICIAN BED SEARCH
# =====================================================================
if page == "Clinician — Bed Search":
    st.title("Find an appropriate bed")
    st.caption("Enter patient attributes. The registry returns matching available beds, ranked by distance.")

    with st.form("bed_search"):
        c1, c2, c3 = st.columns(3)
        with c1:
            origin = st.selectbox("County of origin", sorted(COUNTY_COORDS.keys()),
                                  index=sorted(COUNTY_COORDS.keys()).index('Iowa'))
            age = st.number_input("Patient age", 5, 100, 34)
            legal = st.selectbox("Legal status",
                ['ED_5115','VOLUNTARY','COMMIT_5120','MINOR_5113','FORENSIC_NGI','FORENSIC_IST'])
        with c2:
            acuity = st.slider("Acuity (1=low, 5=highest)", 1, 5, 4)
            agg_risk = st.slider("Aggression risk", 1, 5, 3)
            elop_risk = st.slider("Elopement risk", 1, 5, 2)
        with c3:
            med_complex = st.checkbox("Medical complexity (e.g. complex meds, dialysis)")
            substance = st.checkbox("Substance use co-occurrence")
            uninsured = st.checkbox("Uninsured")
            max_miles = st.number_input("Max transport radius (miles)", 25, 400, 150)

        submitted = st.form_submit_button("Search beds", type="primary")

    if submitted:
        origin_lat = COUNTY_COORDS[origin]['lat']
        origin_lon = COUNTY_COORDS[origin]['lon']

        # Pull all current bed inventory with criteria
        results = q("""
            SELECT
                f.facility_id, f.facility_name, f.setting_type_id, f.city, f.county AS facility_county,
                f.latitude, f.longitude, f.referral_phone,
                bt.bed_type_id, bt.bed_type_name,
                bt.min_age, bt.max_age, bt.min_acuity, bt.max_acuity,
                bt.accepts_medical_complex, bt.accepts_aggression_high,
                bt.accepts_elopement_high, bt.accepts_uninsured,
                bt.licensed_capacity, ci.current_census, ci.beds_on_hold, ci.beds_offline,
                ci.beds_available, ci.is_stale
            FROM v_current_bed_inventory ci
            JOIN bed_type bt ON bt.bed_type_id = ci.bed_type_id
            JOIN facility f ON f.facility_id = bt.facility_id
            WHERE bt.is_active = TRUE AND f.is_active = TRUE
        """)

        # Filter by legal status acceptance
        legal_ok = q("""
            SELECT bed_type_id FROM bed_type_legal_status WHERE legal_status_id = ?
        """, [legal])['bed_type_id'].tolist()
        results = results[results['bed_type_id'].isin(legal_ok)]

        # Apply matching rules
        def matches(row):
            reasons = []
            if age < row['min_age'] or age > row['max_age']:
                reasons.append(f"Age outside {row['min_age']}–{row['max_age']}")
            if acuity < row['min_acuity'] or acuity > row['max_acuity']:
                reasons.append(f"Acuity outside {row['min_acuity']}–{row['max_acuity']}")
            if med_complex and not row['accepts_medical_complex']:
                reasons.append("Medical complexity not accepted")
            if agg_risk >= 4 and not row['accepts_aggression_high']:
                reasons.append("Aggression ceiling")
            if elop_risk >= 4 and not row['accepts_elopement_high']:
                reasons.append("Elopement ceiling")
            if uninsured and not row['accepts_uninsured']:
                reasons.append("Uninsured not accepted")
            if row['beds_available'] <= 0:
                reasons.append("No beds available")
            return reasons

        results['mismatch_reasons'] = results.apply(matches, axis=1)
        results['miles'] = results.apply(
            lambda r: round(haversine_miles(origin_lat, origin_lon, r['latitude'], r['longitude']), 1),
            axis=1
        )
        results = results[results['miles'] <= max_miles]
        results['match'] = results['mismatch_reasons'].apply(lambda x: len(x) == 0)

        matched = results[results['match']].sort_values('miles')
        unmatched = results[~results['match']].sort_values('miles')

        if matched.empty:
            st.warning(f"No matching beds within {max_miles} miles. "
                       f"Showing closest non-matching options below — the registry logs why each was excluded.")
        else:
            st.success(f"{len(matched)} matching beds found within {max_miles} miles.")
            display = matched[[
                'facility_name','setting_type_id','city','facility_county',
                'bed_type_name','beds_available','miles','referral_phone'
            ]].rename(columns={
                'facility_name':'Facility','setting_type_id':'Setting',
                'city':'City','facility_county':'County','bed_type_name':'Bed type',
                'beds_available':'Available','miles':'Miles','referral_phone':'Phone'
            })
            st.dataframe(display, use_container_width=True, hide_index=True)

        if not unmatched.empty:
            st.subheader("Closest non-matching facilities (would be refused)")
            st.caption("Each refusal reason logs to the registry — building the dataset that drives policy.")
            for _, r in unmatched.head(5).iterrows():
                with st.expander(f"{r['facility_name']} — {r['miles']} mi — {', '.join(r['mismatch_reasons'])}"):
                    st.write(f"**{r['bed_type_name']}** at {r['city']}, {r['facility_county']} County")
                    st.write(f"Available: {r['beds_available']} | Capacity: {r['licensed_capacity']}")
                    st.write(f"Exclusion reasons: {'; '.join(r['mismatch_reasons'])}")

        # Map
        if not results.empty:
            st.subheader("Map")
            map_df = results.copy()
            map_df['color'] = map_df['match'].apply(lambda m: [40, 160, 80, 200] if m else [200, 80, 80, 160])
            origin_df = pd.DataFrame([{'lat': origin_lat, 'lon': origin_lon, 'name': f'{origin} County (origin)'}])

            layers = [
                pdk.Layer(
                    "ScatterplotLayer",
                    data=map_df,
                    get_position='[longitude, latitude]',
                    get_fill_color='color',
                    get_radius=4000,
                    pickable=True,
                ),
                pdk.Layer(
                    "ScatterplotLayer",
                    data=origin_df,
                    get_position='[lon, lat]',
                    get_fill_color=[30, 90, 200, 220],
                    get_radius=6000,
                    pickable=True,
                ),
            ]
            st.pydeck_chart(pdk.Deck(
                map_style=None,
                initial_view_state=pdk.ViewState(
                    latitude=origin_lat, longitude=origin_lon, zoom=6.2),
                layers=layers,
                tooltip={"text": "{facility_name}\n{bed_type_name}\nAvailable: {beds_available}"}
            ))


# =====================================================================
# PAGE 2 — FACILITY DASHBOARD
# =====================================================================
elif page == "Facility Dashboard":
    st.title("Facility view")
    st.caption("How this facility appears in the registry — current inventory, recent referrals, refusal patterns.")

    facilities = q("SELECT facility_id, facility_name FROM facility ORDER BY facility_name")
    fac_choice = st.selectbox("Facility", facilities['facility_name'])
    fac_id = facilities[facilities['facility_name'] == fac_choice]['facility_id'].iloc[0]

    fac_info = q("SELECT * FROM facility WHERE facility_id = ?", [fac_id]).iloc[0]

    c1, c2, c3 = st.columns(3)
    c1.metric("Setting type", fac_info['setting_type_id'])
    c2.metric("County", fac_info['county'])
    c3.metric("DHS district", fac_info['dhs_service_district'])

    # Inventory
    st.subheader("Current bed inventory")
    inv = q("""
        SELECT bed_type_name, licensed_capacity AS capacity,
               current_census AS census, beds_on_hold AS on_hold,
               beds_offline AS offline, beds_available AS available,
               ROUND(hours_since_update, 1) AS hrs_since_update
        FROM v_current_bed_inventory
        WHERE facility_id = ?
        ORDER BY bed_type_name
    """, [fac_id])
    if not inv.empty:
        st.dataframe(inv, use_container_width=True, hide_index=True)
    else:
        st.info("No bed inventory data.")

    # Referral activity
    st.subheader("Referral activity (last 30 days)")
    activity = q("""
        SELECT outcome, COUNT(*) AS n
        FROM referral_attempt WHERE target_facility_id = ?
        GROUP BY outcome ORDER BY n DESC
    """, [fac_id])
    if not activity.empty:
        total = activity['n'].sum()
        accepted = int(activity[activity['outcome']=='ACCEPTED']['n'].sum())
        refused = int(activity[activity['outcome']=='REFUSED']['n'].sum())
        c1, c2, c3 = st.columns(3)
        c1.metric("Total referrals", total)
        c2.metric("Accepted", accepted)
        c3.metric("Refusal rate", f"{refused/total:.0%}" if total else "—")

        # Refusal breakdown
        ref_breakdown = q("""
            SELECT rr.category, rr.description AS reason, COUNT(*) AS n
            FROM referral_attempt ra
            JOIN refusal_reason rr ON rr.refusal_reason_id = ra.refusal_reason_id
            WHERE ra.target_facility_id = ? AND ra.outcome = 'REFUSED'
            GROUP BY rr.category, rr.description
            ORDER BY n DESC
        """, [fac_id])
        if not ref_breakdown.empty:
            st.subheader("Refusal reasons")
            st.bar_chart(ref_breakdown.set_index('reason')['n'])
            st.dataframe(ref_breakdown, use_container_width=True, hide_index=True)
    else:
        st.info("No referral activity for this facility.")


# =====================================================================
# PAGE 3 — DHS / COUNTY ANALYTICS
# =====================================================================
elif page == "DHS / County Analytics":
    st.title("Statewide placement & transport analytics")
    st.caption("The dataset Wisconsin currently does not have: structured visibility into placement friction.")

    # Top-line metrics
    metrics = q("""
        SELECT
            COUNT(*) AS total_attempts,
            COUNT(*) FILTER (WHERE outcome='REFUSED') AS refused,
            COUNT(*) FILTER (WHERE outcome='ACCEPTED') AS accepted,
            COUNT(DISTINCT patient_ref_hash) AS unique_patients,
            AVG(CASE WHEN outcome='ACCEPTED' THEN transport_miles END) AS avg_miles,
            MAX(transport_miles) AS max_miles
        FROM referral_attempt
    """).iloc[0]
    c1, c2, c3, c4 = st.columns(4)
    c1.metric("Referral attempts (30d)", f"{int(metrics['total_attempts']):,}")
    c2.metric("Unique patients", f"{int(metrics['unique_patients']):,}")
    c3.metric("System refusal rate", f"{metrics['refused']/metrics['total_attempts']:.0%}")
    c4.metric("Avg transport (miles)", f"{metrics['avg_miles']:.0f}")

    st.divider()

    # Refusal patterns statewide
    st.subheader("Why referrals are refused, statewide")
    refusals = q("""
        SELECT rr.category, rr.description AS reason, COUNT(*) AS n
        FROM referral_attempt ra
        JOIN refusal_reason rr ON rr.refusal_reason_id = ra.refusal_reason_id
        WHERE ra.outcome = 'REFUSED'
        GROUP BY rr.category, rr.description
        ORDER BY n DESC
    """)
    c1, c2 = st.columns([2,1])
    with c1:
        st.bar_chart(refusals.set_index('reason')['n'])
    with c2:
        cat_summary = refusals.groupby('category')['n'].sum().reset_index().sort_values('n', ascending=False)
        cat_summary['pct'] = (cat_summary['n'] / cat_summary['n'].sum() * 100).round(1)
        st.write("**By category**")
        st.dataframe(cat_summary, use_container_width=True, hide_index=True)

    st.divider()

    # Transport burden by county
    st.subheader("Transport burden by county")
    st.caption("Counties with the longest average transports to accepted placements.")
    transport = q("""
        SELECT originating_county,
               COUNT(*) AS accepted_referrals,
               ROUND(AVG(transport_miles), 1) AS avg_miles,
               ROUND(MAX(transport_miles), 1) AS max_miles,
               ROUND(COUNT(*) FILTER (WHERE final_facility_id IN ('WMHI','MMHI')) * 100.0 / COUNT(*), 1) AS pct_to_state_mhi,
               ROUND(COUNT(*) FILTER (WHERE transport_by_law_enf) * 100.0 / COUNT(*), 1) AS pct_law_enf_transport
        FROM referral_attempt
        WHERE outcome = 'ACCEPTED'
        GROUP BY originating_county
        HAVING COUNT(*) >= 2
        ORDER BY avg_miles DESC
        LIMIT 20
    """)
    st.dataframe(transport, use_container_width=True, hide_index=True)

    st.divider()

    # Placement friction — refusals before acceptance
    st.subheader("Placement friction — refusals before successful placement")
    st.caption("Each row is a patient. This is the phone-tree metric the registry is meant to kill.")
    friction = q("""
        WITH per_patient AS (
            SELECT patient_ref_hash,
                   COUNT(*) AS attempts,
                   COUNT(*) FILTER (WHERE outcome='REFUSED') AS refusals,
                   BOOL_OR(outcome='ACCEPTED') AS was_placed
            FROM referral_attempt
            WHERE patient_ref_hash IS NOT NULL
            GROUP BY patient_ref_hash
        )
        SELECT refusals AS refusals_before_placement,
               COUNT(*) AS n_patients
        FROM per_patient
        WHERE was_placed
        GROUP BY refusals
        ORDER BY refusals
    """)
    c1, c2 = st.columns([2,1])
    with c1:
        st.bar_chart(friction.set_index('refusals_before_placement')['n_patients'])
    with c2:
        st.write("**Patients by refusals encountered**")
        st.dataframe(friction, use_container_width=True, hide_index=True)


# =====================================================================
# PAGE 4 — ABOUT
# =====================================================================
else:
    st.title("About this prototype")
    st.markdown("""
This is a working prototype of a **Wisconsin Statewide Psychiatric Bed & Acuity Registry**.
The single most damaging information gap in Wisconsin's Chapter 51 emergency detention process
is that county crisis clinicians often don't know where appropriate beds exist at the moment
they need one. The result: long phone-tree searches, default referrals to state Mental Health
Institutes, law-enforcement transports across hundreds of miles, and a system without the data
to measure its own behavior.

**What this registry does:**
1. Matches patients to beds on the dimensions that actually matter — legal status, acuity,
   medical complexity, behavioral risk, age, insurance — not just availability.
2. Captures every referral attempt and structured refusal reason, building the first
   quantitative dataset of placement friction in Wisconsin.
3. Surfaces patterns that DHS, county directors, and the legislature cannot currently see.

**Status:** Prototype with synthetic data calibrated to mirror reported reality.
**Stack:** DuckDB · Streamlit · Python · pydeck
**Built by:** North Bridge Solutions
""")
