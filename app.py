
import streamlit as st
import pandas as pd
import time
import random
from datetime import datetime

st.set_page_config(
    page_title="FireNet AI Prototype",
    page_icon="🔥",
    layout="wide"
)

st.markdown("""
<style>
    .main { background-color: #080d17; }
    .block-container { padding-top: 1.5rem; }
    h1, h2, h3, h4, p, li, div, span { color: #f4f4f5; }
    .topbar {
        background: linear-gradient(90deg, #111827, #1f2937);
        border: 1px solid #2d3748;
        border-radius: 18px;
        padding: 18px 22px;
        margin-bottom: 18px;
    }
    .card {
        background: linear-gradient(145deg, #111827, #0b1220);
        border: 1px solid #263247;
        border-radius: 18px;
        padding: 18px;
        margin-bottom: 14px;
        box-shadow: 0 4px 18px rgba(0,0,0,0.35);
    }
    .alert-card {
        background: linear-gradient(145deg, #3b0d0d, #1f1111);
        border: 1px solid #ef4444;
        border-radius: 18px;
        padding: 18px;
        margin-bottom: 14px;
    }
    .ok-card {
        background: linear-gradient(145deg, #064e3b, #10231d);
        border: 1px solid #22c55e;
        border-radius: 18px;
        padding: 18px;
        margin-bottom: 14px;
    }
    .api-card {
        background: #0f172a;
        border: 1px solid #334155;
        border-left: 6px solid #f59e0b;
        border-radius: 14px;
        padding: 14px 16px;
        margin-bottom: 10px;
    }
    .orange { color: #f59e0b; font-weight: 800; }
    .green { color: #4ade80; font-weight: 800; }
    .red { color: #fb7185; font-weight: 800; }
    .blue { color: #60a5fa; font-weight: 800; }
    .muted { color: #a1a1aa; }
    .small { font-size: 0.88rem; }
</style>
""", unsafe_allow_html=True)

# -----------------------------
# Session State
# -----------------------------
if "scenario_started" not in st.session_state:
    st.session_state.scenario_started = False

if "incident_level" not in st.session_state:
    st.session_state.incident_level = "Normal"

if "events" not in st.session_state:
    st.session_state.events = []

if "api_calls" not in st.session_state:
    st.session_state.api_calls = []

if "network" not in st.session_state:
    st.session_state.network = {
        "latency": 48,
        "congestion": 78,
        "coverage": 52,
        "reliability": 91.5,
        "civilians_at_risk": 1240,
        "firefighters_connected": 18,
        "drone_status": "Streaming unstable",
        "selected_edge": "Not selected",
        "qod_status": "Inactive",
        "alerts_sent": 0
    }

def add_event(title, detail, level="info"):
    st.session_state.events.insert(0, {
        "time": datetime.now().strftime("%H:%M:%S"),
        "title": title,
        "detail": detail,
        "level": level
    })

def add_api(name, payload, result):
    st.session_state.api_calls.insert(0, {
        "time": datetime.now().strftime("%H:%M:%S"),
        "api": name,
        "payload": payload,
        "result": result
    })

def reset_demo():
    st.session_state.scenario_started = False
    st.session_state.incident_level = "Normal"
    st.session_state.events = []
    st.session_state.api_calls = []
    st.session_state.network = {
        "latency": 48,
        "congestion": 78,
        "coverage": 52,
        "reliability": 91.5,
        "civilians_at_risk": 1240,
        "firefighters_connected": 18,
        "drone_status": "Streaming unstable",
        "selected_edge": "Not selected",
        "qod_status": "Inactive",
        "alerts_sent": 0
    }

def run_fire_scenario():
    reset_demo()
    st.session_state.scenario_started = True
    st.session_state.incident_level = "Critical"

    steps = [
        (
            "🔥 Wildfire detected",
            "Drone and thermal sensors detect a fast-moving fire near a remote forest area.",
            lambda: st.session_state.network.update({"drone_status": "Thermal anomaly detected"})
        ),
        (
            "🤖 AI Agent analyzes danger zone",
            "AI estimates fire spread and detects civilians and rescue teams near the danger area.",
            lambda: st.session_state.network.update({"civilians_at_risk": 1240})
        ),
        (
            "📍 Device Location API called",
            "System requests approximate location of civilians, firefighters, drones and rescue vehicles.",
            lambda: add_api(
                "Device Location",
                {"area": "danger_zone_A", "targets": ["civilians", "firefighters", "drones"]},
                "Detected 1240 civilians and 18 firefighters near the risk zone."
            )
        ),
        (
            "📶 Connectivity Insights API called",
            "System checks weak coverage and network congestion around the wildfire area.",
            lambda: add_api(
                "Connectivity Insights",
                {"area": "danger_zone_A", "metrics": ["coverage", "congestion", "latency"]},
                "High congestion and weak coverage detected."
            )
        ),
        (
            "⚡ Quality on Demand activated",
            "Emergency drone video and firefighter voice traffic are prioritized.",
            lambda: (
                st.session_state.network.update({
                    "latency": 18,
                    "congestion": 42,
                    "reliability": 99.1,
                    "qod_status": "Active"
                }),
                add_api(
                    "Quality on Demand",
                    {"priority": "critical", "traffic": ["drone_video", "firefighter_voice"]},
                    "QoD session created. Emergency traffic prioritized."
                )
            )
        ),
        (
            "🛰️ Edge Site Selection API called",
            "The closest edge server is selected to reduce AI processing delay.",
            lambda: (
                st.session_state.network.update({"selected_edge": "Edge Site Barcelona-North", "latency": 15}),
                add_api(
                    "Edge Site Selection",
                    {"location": "danger_zone_A", "optimization": "lowest_latency"},
                    "Selected Edge Site Barcelona-North with 15 ms latency."
                )
            )
        ),
        (
            "🚨 Emergency alerts sent",
            "Civilians receive evacuation alerts and firefighters receive updated route guidance.",
            lambda: st.session_state.network.update({"alerts_sent": 1240})
        ),
        (
            "✅ Communication optimized",
            "The system stabilizes emergency communication and improves response coordination.",
            lambda: st.session_state.network.update({
                "drone_status": "Streaming stable",
                "coverage": 86,
                "reliability": 99.9,
                "firefighters_connected": 18
            })
        ),
    ]

    progress = st.progress(0)
    status_box = st.empty()

    for i, (title, detail, action) in enumerate(steps, start=1):
        action()
        add_event(title, detail, "critical" if i <= 4 else "success")
        status_box.markdown(f"""
        <div class="alert-card">
            <h3>{title}</h3>
            <p>{detail}</p>
        </div>
        """, unsafe_allow_html=True)
        progress.progress(i / len(steps))
        time.sleep(0.7)

# -----------------------------
# Sidebar
# -----------------------------
st.sidebar.title("🔥 FireNet AI")
page = st.sidebar.radio(
    "Prototype Pages",
    [
        "Command Center",
        "Scenario Control",
        "AI Decision Engine",
        "API Execution Log",
        "KPI Dashboard",
        "Architecture"
    ]
)

st.sidebar.divider()
if st.sidebar.button("Reset Prototype"):
    reset_demo()

# -----------------------------
# Shared Header
# -----------------------------
st.markdown("""
<div class="topbar">
    <h1>FireNet AI Prototype</h1>
    <p class="muted">A visual prototype for real-time wildfire response using AI Agent, MCP, CAMARA APIs and telecom network actions.</p>
</div>
""", unsafe_allow_html=True)

# -----------------------------
# Pages
# -----------------------------
if page == "Command Center":
    st.subheader("Emergency Command Center")

    col1, col2, col3, col4 = st.columns(4)
    col1.metric("Incident Level", st.session_state.incident_level)
    col2.metric("Network Latency", f"{st.session_state.network['latency']} ms")
    col3.metric("Congestion", f"{st.session_state.network['congestion']}%")
    col4.metric("Coverage", f"{st.session_state.network['coverage']}%")

    colA, colB = st.columns([1.3, 1])

    with colA:
        if st.session_state.incident_level == "Critical":
            st.markdown("""
            <div class="alert-card">
                <h3>🔥 Active Wildfire Incident</h3>
                <p>AI Agent detected a critical wildfire situation. The system is triggering telecom actions to protect civilians and support rescue teams.</p>
            </div>
            """, unsafe_allow_html=True)
        else:
            st.markdown("""
            <div class="ok-card">
                <h3>✅ System Standby</h3>
                <p>No active incident. Start the scenario from Scenario Control to simulate real-time emergency response.</p>
            </div>
            """, unsafe_allow_html=True)

        st.markdown("### Live Event Timeline")
        if not st.session_state.events:
            st.info("No events yet. Start the wildfire scenario.")
        for e in st.session_state.events[:8]:
            icon = "🚨" if e["level"] == "critical" else "✅"
            st.markdown(f"""
            <div class="card">
                <b>{icon} {e['time']} — {e['title']}</b>
                <p class="small">{e['detail']}</p>
            </div>
            """, unsafe_allow_html=True)

    with colB:
        st.markdown("### Operational Status")
        st.markdown(f"""
        <div class="card">
            <p><b>Drone Status:</b> {st.session_state.network['drone_status']}</p>
            <p><b>QoD Status:</b> {st.session_state.network['qod_status']}</p>
            <p><b>Selected Edge:</b> {st.session_state.network['selected_edge']}</p>
            <p><b>Civilians at Risk:</b> {st.session_state.network['civilians_at_risk']}</p>
            <p><b>Alerts Sent:</b> {st.session_state.network['alerts_sent']}</p>
            <p><b>Firefighters Connected:</b> {st.session_state.network['firefighters_connected']}</p>
        </div>
        """, unsafe_allow_html=True)

elif page == "Scenario Control":
    st.subheader("Scenario Control")

    st.markdown("""
    <div class="card">
        <h3>Scenario: Wildfire in Remote Forest Area</h3>
        <p>When the scenario starts, the system behaves like a real prototype: it detects the incident, analyzes risks, chooses the correct CAMARA APIs, updates network status and sends alerts.</p>
    </div>
    """, unsafe_allow_html=True)

    if st.button("▶ Start Wildfire Scenario", type="primary"):
        run_fire_scenario()
        st.success("Scenario completed. Go to Command Center, API Execution Log, or KPI Dashboard to show the result.")

    st.markdown("### What happens after pressing Start?")
    st.markdown("""
    1. Drone and sensors detect wildfire.  
    2. AI Agent analyzes danger zone and network quality.  
    3. MCP translates the AI decision into API requests.  
    4. Device Location identifies affected people and teams.  
    5. Connectivity Insights detects weak coverage and congestion.  
    6. QoD prioritizes drone video and firefighter voice traffic.  
    7. Edge Site Selection chooses the closest edge server.  
    8. Emergency alerts are sent to civilians and firefighters.
    """)

elif page == "AI Decision Engine":
    st.subheader("AI Decision Engine")

    st.markdown("""
    <div class="card">
        <h3>Monitor → Decide → Act</h3>
        <p>This page shows how the AI Agent reacts to changing emergency conditions.</p>
    </div>
    """, unsafe_allow_html=True)

    latency = st.slider("Drone Video Latency (ms)", 5, 160, st.session_state.network["latency"])
    congestion = st.slider("Network Congestion (%)", 0, 100, st.session_state.network["congestion"])
    coverage = st.slider("Coverage Quality (%)", 0, 100, st.session_state.network["coverage"])
    civilians = st.slider("Civilians Near Danger Zone", 0, 3000, st.session_state.network["civilians_at_risk"])

    actions = []
    api_plan = []

    if latency > 20:
        actions.append("High latency detected → prioritize drone video and firefighter communication.")
        api_plan.append("Quality on Demand")
    if congestion > 60:
        actions.append("Network congestion detected → inspect network performance.")
        api_plan.append("Connectivity Insights")
    if coverage < 70:
        actions.append("Weak coverage detected → locate affected devices and select better edge site.")
        api_plan.extend(["Device Location", "Edge Site Selection"])
    if civilians > 500:
        actions.append("Large number of civilians at risk → send emergency evacuation alerts.")
        api_plan.append("Device Location")

    api_plan = list(dict.fromkeys(api_plan))

    col1, col2 = st.columns(2)
    with col1:
        st.markdown("### AI Detected Issues")
        if actions:
            for a in actions:
                st.warning(a)
        else:
            st.success("No critical issue detected.")

    with col2:
        st.markdown("### API Action Plan")
        if api_plan:
            for api in api_plan:
                st.markdown(f"""
                <div class="api-card">
                    <b>{api}</b><br>
                    <span class="small">AI Agent recommends this API for the current situation.</span>
                </div>
                """, unsafe_allow_html=True)
        else:
            st.info("No API action needed.")

    if st.button("Apply AI Decision"):
        st.session_state.network.update({
            "latency": latency,
            "congestion": congestion,
            "coverage": coverage,
            "civilians_at_risk": civilians
        })
        for api in api_plan:
            add_api(api, {"generated_by": "AI Decision Engine"}, "API selected based on current emergency state.")
        add_event("🤖 AI Decision Applied", f"Selected APIs: {', '.join(api_plan) if api_plan else 'None'}", "critical")
        st.success("AI decision applied. Check Command Center and API Execution Log.")

elif page == "API Execution Log":
    st.subheader("MCP and CAMARA API Execution Log")

    st.markdown("""
    <div class="card">
        <h3>What this page represents</h3>
        <p>In the real system, MCP receives the AI Agent decision and transforms it into structured API calls. This log simulates those calls and their results.</p>
    </div>
    """, unsafe_allow_html=True)

    if not st.session_state.api_calls:
        st.info("No API calls yet. Start the wildfire scenario or apply an AI decision.")
    else:
        for call in st.session_state.api_calls:
            st.markdown(f"""
            <div class="api-card">
                <h4>{call['time']} — {call['api']}</h4>
                <p><b>Payload:</b> {call['payload']}</p>
                <p><b>Result:</b> {call['result']}</p>
            </div>
            """, unsafe_allow_html=True)

elif page == "KPI Dashboard":
    st.subheader("KPI Dashboard")

    col1, col2, col3 = st.columns(3)
    col1.metric("Network Latency", f"{st.session_state.network['latency']} ms", "Target < 20 ms")
    col2.metric("Connectivity Reliability", f"{st.session_state.network['reliability']}%", "Target 99.9%")
    col3.metric("Emergency Alerts Sent", st.session_state.network["alerts_sent"])

    df = pd.DataFrame({
        "Time": ["Before AI", "After QoD", "After Edge Selection", "Final"],
        "Latency_ms": [48, 28, 15, st.session_state.network["latency"]],
        "Congestion_%": [78, 58, 42, st.session_state.network["congestion"]],
        "Reliability_%": [91.5, 96.7, 99.1, st.session_state.network["reliability"]]
    })

    st.markdown("### Network Improvement Over Time")
    st.line_chart(df.set_index("Time"))

    st.markdown("### KPI Table")
    st.dataframe(df, use_container_width=True)

elif page == "Architecture":
    st.subheader("System Architecture")

    st.markdown("""
    <div class="card"><h3>1. Data Sources</h3><p>Drones, wildfire sensors, firefighter devices and civilian mobile devices.</p></div>
    <div class="card"><h3>2. Connectivity Layer</h3><p>Portable 5G base station and telecom network provide emergency communication.</p></div>
    <div class="card"><h3>3. AI Intelligence Layer</h3><p>AI Agent monitors data, detects risks, and decides the next action.</p></div>
    <div class="card"><h3>4. MCP Layer</h3><p>MCP translates AI decisions into structured CAMARA API requests.</p></div>
    <div class="card"><h3>5. CAMARA API Layer</h3><p>Device Location, Quality on Demand, Edge Site Selection, Connectivity Insights.</p></div>
    <div class="card"><h3>6. Outputs</h3><p>Emergency alerts, stable firefighter communication, optimized network and real-time dashboard.</p></div>
    """, unsafe_allow_html=True)
