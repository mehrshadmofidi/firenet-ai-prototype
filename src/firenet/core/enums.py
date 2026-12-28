"""Enumerations shared by ground truth, observations, actions and events.

These live in their own module so that ``observation`` never has to import
the ground-truth module ``state``.
"""

from enum import IntEnum, StrEnum


class SiteStatus(StrEnum):
    """Operational status of a base station or edge server."""

    OPERATIONAL = "operational"
    DEGRADED = "degraded"  # serving, with reduced capability; the model decides how much
    FAILED = "failed"  # serving nothing


class TrafficClass(StrEnum):
    """What a flow carries. This is a FireNet modelling vocabulary, not a 3GPP one."""

    RESPONDER_VOICE = "responder_voice"
    RESPONDER_VIDEO = "responder_video"  # e.g. drone or body-camera video
    RESPONDER_DATA = "responder_data"
    SENSOR_TELEMETRY = "sensor_telemetry"
    CIVILIAN_ALERT = "civilian_alert"
    CIVILIAN_BEST_EFFORT = "civilian_best_effort"


class Priority(IntEnum):
    """Relative scheduling priority. A higher value is more important.

    This ordinal scale is internal to FireNet. It is deliberately **not**
    the 3GPP ARP or 5QI scale; any mapping to standardised QoS parameters
    belongs to the CAMARA adapter layer (Phase 3), TODO(verify) against the
    specifications.
    """

    BACKGROUND = 0
    STANDARD = 1
    HIGH = 2
    MISSION_CRITICAL = 3
