
# FireNet AI — Wildfire Emergency Response Prototype

## Overview

FireNet AI is an interactive prototype designed to explore
how intelligent systems and telecommunications APIs can
support wildfire emergency response and network optimization.

The application demonstrates a simulated emergency scenario
through a Streamlit-based command center.

## Key Features

- Interactive emergency command center
- Wildfire response scenario simulation
- Rule-based decision engine
- Simulated MCP and CAMARA API execution logs
- Network latency and congestion monitoring
- Emergency connectivity KPI dashboard
- Conceptual system architecture

## System Architecture

```mermaid
flowchart TD
    A[Drones and Sensors] --> B[5G Connectivity]
    B --> C[Decision Engine]
    C --> D[MCP Layer - Conceptual]
    D --> E[CAMARA APIs - Simulated]
    E --> F[Emergency Response Actions]
    F --> G[KPI Dashboard]
```

## Telecommunications API Concepts

- Device Location
- Quality on Demand
- Connectivity Insights
- Edge Site Selection

## Technologies

- Python
- Streamlit
- Pandas
- Telecommunications API concepts
- Model Context Protocol concepts

## Installation

```bash
git clone https://github.com/mehrshadmofidi/firenet-ai-prototype.git
cd firenet-ai-prototype
pip install -r requirements.txt
streamlit run app.py
```

## Demo Workflow

1. Open the Emergency Command Center.
2. Navigate to Scenario Control.
3. Start the wildfire simulation.
4. Explore the API Execution Log.
5. Inspect the decision engine.
6. Review the network KPI dashboard.

## Limitations

This application is an academic proof of concept.

The network metrics, sensor events, emergency alerts
and API responses are simulated. The decision engine
uses predefined rules rather than a trained AI model.

Live CAMARA API integration and a functional MCP server
are not implemented in the current version.

## Future Work

- Real telecom API integration
- MCP server implementation
- Intelligent agent integration
- Real-time sensor connectivity
- Automated testing and deployment
