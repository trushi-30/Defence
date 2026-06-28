"""
survey.py - reduced-order mapping / survey engine.

Mapping and inspection missions do not care about landing accuracy; they care
about how fast the aircraft covers ground and how fine the imagery is. This
engine gives those two numbers an honest home so the optimizer can be told the
truth about a mapping mission instead of borrowing the delivery objective.

From the camera geometry and the survey altitude it derives the ground swath,
the ground sample distance (GSD, centimetres per pixel, lower is finer), and,
with the cruise speed and the sidelap overlap, the area coverage rate. The
geometry itself is exact, but it rides on cruise-speed and altitude assumptions
the flight engine has not validated, so the engine reports at fidelity 0.5 and
says what it ignores.

Civilian only: aerial survey, inspection, and mapping.
"""

from __future__ import annotations

from typing import List

from events import Event

FIDELITY = 0.5

CAVEATS = [
    "ideal straight-leg survey: no turns, acceleration, or transit overhead",
    "rides on unvalidated cruise speed and altitude held perfectly steady",
    "single nadir camera, no motion blur, no exposure or lighting limits",
    "coverage uses sidelap only, frontlap and turn losses ignored",
]

REQUIRED_FIELDS = (
    "cruise_speed_ms", "survey_altitude_m", "camera_focal_length_mm",
    "camera_sensor_width_mm", "camera_image_width_px",
)


def swath_width_m(spec: dict) -> float:
    """Ground width seen across the sensor at the survey altitude."""
    alt = float(spec["survey_altitude_m"])
    sensor = float(spec["camera_sensor_width_mm"])
    focal = float(spec["camera_focal_length_mm"])
    if focal <= 0:
        return 0.0
    return alt * sensor / focal


def ground_sample_distance_cm(spec: dict) -> float:
    """GSD in centimetres per pixel (lower is finer detail)."""
    image_px = float(spec["camera_image_width_px"])
    if image_px <= 0:
        return float("inf")
    return swath_width_m(spec) * 100.0 / image_px


def coverage_rate_km2_h(spec: dict) -> float:
    """Effective area covered per hour, after sidelap overlap is removed."""
    speed = float(spec["cruise_speed_ms"])
    sidelap = float(spec.get("survey_sidelap", 0.30))
    effective_swath = swath_width_m(spec) * max(0.0, 1.0 - sidelap)
    return speed * effective_swath * 3600.0 / 1.0e6


def simulate_survey(spec: dict, run_id: str) -> List[Event]:
    """
    Emit the mapping metrics: coverage rate, ground sample distance, and swath,
    all at fidelity 0.5. Emits a single honest fidelity-0.0 event if the spec is
    missing the camera geometry this engine needs.
    """
    meta = {"engine_version": "survey-closedform-v0",
            "model": "ideal straight-leg photogrammetric survey geometry",
            "not_modeled": CAVEATS}

    missing = [f for f in REQUIRED_FIELDS if f not in spec or spec[f] is None]
    if missing:
        return [Event(run_id=run_id, engine="survey", t=0.0, kind="event",
                      label="survey_unavailable", value=0.0,
                      payload={"missing_fields": missing}, fidelity=0.0,
                      meta={"note": "spec lacks the camera geometry this engine needs"})]

    swath = swath_width_m(spec)
    gsd = ground_sample_distance_cm(spec)
    coverage = coverage_rate_km2_h(spec)

    def metric(label, value, payload=None):
        return Event(run_id=run_id, engine="survey", t=0.0, kind="metric",
                     label=label, value=round(float(value), 4),
                     payload=payload or {}, fidelity=FIDELITY, meta=meta)

    return [
        metric("coverage_rate_km2_h", coverage),
        metric("ground_sample_distance_cm", gsd),
        metric("swath_width_m", swath),
    ]


if __name__ == "__main__":
    from platform_spec import ACCURATE_VEHICLE
    for alt in (60.0, 120.0, 200.0):
        d = ACCURATE_VEHICLE.to_dict()
        d["survey_altitude_m"] = alt
        ev = {e.label: e.value for e in simulate_survey(d, "demo")}
        print(f"alt {alt:5.0f} m  swath {ev['swath_width_m']:.1f} m  "
              f"GSD {ev['ground_sample_distance_cm']:.2f} cm/px  "
              f"coverage {ev['coverage_rate_km2_h']:.2f} km2/h")
