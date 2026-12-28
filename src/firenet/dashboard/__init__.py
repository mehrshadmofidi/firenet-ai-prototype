"""Streamlit dashboard (V2).

The dashboard only reads experiment results and traces. It holds no
decision or simulation logic. Streamlit must be imported lazily inside
functions so that ``import firenet.dashboard`` never needs Streamlit.

Layering rule: may import ``firenet.core`` and ``firenet.metrics``.
Status: placeholder, no implementation yet.
"""
