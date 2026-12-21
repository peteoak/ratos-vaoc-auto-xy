#!/usr/bin/env python3
"""RC16 standalone, advisory-only four-pose nozzle-motion reacquisition proof.

NOT connected to Klipper, G-code, camera acquisition, the installed gate, or
print authorization. Inputs must be independently qualified nozzle-rim
candidates from fresh images at controller-verified poses. This function cannot
approve printing, update camera commissioning, or write XY offsets.

Four photographs at poses in the ORIGINAL backlash movement envelope:
  ZERO_BEFORE (0,0), X_NEG (-0.25,0), Y_NEG (0,-0.25),
  ZERO_RETURN (0,0).
The carrier moves back to x=0 between X_NEG and Y_NEG as in the original
approach() macro; the package proves association, not the motion itself.

The code is small/pure Python so unsafe combinations can be exhaustively
tested before any camera worker or Klipper integration is considered.
"""
import itertools
import math

LABELS = ("zero_before", "x_negative", "y_negative", "zero_return")
POSES = {
    "zero_before": (0.0, 0.0),
    "x_negative": (-0.25, 0.0),
    "y_negative": (0.0, -0.25),
    "zero_return": (0.0, 0.0),
}
COMMISSIONED_BOOTSTRAP_LIMIT_PX = 180.0
SWEEP_EXTRA_ENVELOPE_PX = 175.0
CENTRE_RETURN_LIMIT_PX = 8.0
RADIUS_SPREAD_LIMIT_PX = 8.0
AXIS_MIN_PX = 32.5  # 0.25 mm * existing calibrated 130 px/mm lower limit
AXIS_MAX_PX = 175.0  # 0.25 mm * existing calibrated 700 px/mm upper limit
MAX_AXIS_COSINE = 0.45  # two independent image-space movement directions
MAX_CANDIDATES_PER_IMAGE = 12


class ReacquisitionRefused(ValueError):
    pass


def require(ok, reason):
    if not ok:
        raise ReacquisitionRefused(reason)


def _vector(a, b):
    return (a[0] - b[0], a[1] - b[1])


def _norm(point):
    return math.hypot(*point)


def _distance(a, b):
    return _norm(_vector(a, b))


def _point(value, label):
    require(isinstance(value, (list, tuple)) and len(value) == 2,
            "Bad centre in " + label)
    require(all(type(x) in (int, float) and math.isfinite(x) for x in value),
            "Nonfinite centre in " + label)
    return tuple(float(x) for x in value)


def _candidate(row, label):
    require(isinstance(row, dict), "Non-object candidate in " + label)
    centre = _point(row.get("center_px"), label)
    radius = row.get("radius_px")
    require(type(radius) in (int, float) and math.isfinite(radius),
            "Bad candidate radius in " + label)
    # A moving filament curl/reflector can also track a nozzle. Mandatory
    # independent full-resolution Hough, annular and illumination evidence
    # must precede the temporal association. None/unknown is not accepted.
    require(row.get("hough_rim") is True
            and row.get("annular_corrob") is True
            and row.get("normal_light") is True,
            "Unqualified candidate in " + label)
    require(115.0 <= radius <= 185.0, "Radius outside camera profile")
    return {"center_px": centre, "radius_px": float(radius)}


def _pose(value, label):
    pose = _point(value, label)
    target = POSES[label]
    require(max(abs(a-b) for a, b in zip(pose, target)) <= 0.002,
            "Missing/wrong controller-verified backlash pose: " + label)


def propose_motion_reacquisition(*, commissioned_center_px,
                                  commissioned_radius_px, frames,
                                  verified_poses_mm):
    """Return only a *provisional* tracked candidate; NEVER authorize a print.

    frames: {label: [qualified candidate dict, ...]} for four fresh JPGs.
    verified_poses_mm: {label: [x_mm, y_mm]}, checked from actual pose receipts.
    No candidate in a single image is trusted as the nozzle until the entire
    reversible XY pattern and unambiguous return correspondence agree.
    """
    commissioned = _point(commissioned_center_px, "commissioned")
    radius = commissioned_radius_px
    require(type(radius) in (int, float) and math.isfinite(radius)
            and 115.0 <= radius <= 185.0, "Unsafe commissioned radius")
    require(isinstance(frames, dict) and set(frames) == set(LABELS),
            "Four exact fresh frame groups required")
    require(isinstance(verified_poses_mm, dict)
            and set(verified_poses_mm) == set(LABELS),
            "Four exact verified poses required")

    candidates = {}
    for label in LABELS:
        _pose(verified_poses_mm[label], label)
        rows = frames[label]
        require(isinstance(rows, list)
                and 1 <= len(rows) <= MAX_CANDIDATES_PER_IMAGE,
                "No image candidates or excessive ambiguity in " + label)
        keep = []
        for row in rows:
            item = _candidate(row, label)
            require(abs(item["radius_px"] - radius) <= 18.0,
                    "Rim mismatches commissioned radius in " + label)
            allowed = (COMMISSIONED_BOOTSTRAP_LIMIT_PX if label.startswith("zero")
                       else COMMISSIONED_BOOTSTRAP_LIMIT_PX + SWEEP_EXTRA_ENVELOPE_PX)
            if _distance(item["center_px"], commissioned) <= allowed:
                keep.append(item)
        require(keep, "No geometrically qualified rim inside bounded camera area: " + label)
        candidates[label] = keep

    # Before associating moving candidates, exclude any candidate that
    # independently remains in the same image position across ALL four
    # commanded poses. A static background circle otherwise allows hybrid
    # tracks (some real nozzle frames, some reflection frames) to look like
    # superficially plausible orthogonal movements.
    stationary = []
    for candidate in candidates["zero_before"]:
        centre, radius = candidate["center_px"], candidate["radius_px"]
        if all(any(
                _distance(centre, row["center_px"]) <= CENTRE_RETURN_LIMIT_PX
                and abs(radius - row["radius_px"]) <= RADIUS_SPREAD_LIMIT_PX
                for row in candidates[label])
                for label in LABELS[1:]):
            stationary.append(candidate)
    if stationary:
        def is_stationary(row):
            return any(
                _distance(row["center_px"], point["center_px"]) <= CENTRE_RETURN_LIMIT_PX
                and abs(row["radius_px"]-point["radius_px"]) <= RADIUS_SPREAD_LIMIT_PX
                for point in stationary)
        for label in LABELS:
            candidates[label] = [c for c in candidates[label]
                                 if not is_stationary(c)]
            require(candidates[label],
                    "Only stationary background rings remain in "+label)

    matches = []
    for zero, xneg, yneg, returned in itertools.product(*(candidates[k] for k in LABELS)):
        p0, px, py, p1 = [row["center_px"] for row in (zero, xneg, yneg, returned)]
        if _distance(p0, p1) > CENTRE_RETURN_LIMIT_PX:
            continue
        radii = [row["radius_px"] for row in (zero, xneg, yneg, returned)]
        if max(radii) - min(radii) > RADIUS_SPREAD_LIMIT_PX:
            continue
        dx, dy = _vector(px, p0), _vector(py, p0)
        lx, ly = _norm(dx), _norm(dy)
        if not AXIS_MIN_PX <= lx <= AXIS_MAX_PX or not AXIS_MIN_PX <= ly <= AXIS_MAX_PX:
            continue
        cosine = abs((dx[0]*dy[0] + dx[1]*dy[1]) / (lx * ly))
        if cosine > MAX_AXIS_COSINE:
            continue
        reference = ((p0[0] + p1[0]) / 2, (p0[1] + p1[1]) / 2)
        distance = _distance(reference, commissioned)
        if distance > COMMISSIONED_BOOTSTRAP_LIMIT_PX:
            continue
        matches.append({
            "reference_center_px": list(reference),
            "distance_from_commissioned_px": round(distance, 3),
            "x_displacement_px": [round(x, 3) for x in dx],
            "y_displacement_px": [round(y, 3) for y in dy],
            "return_error_px": round(_distance(p0, p1), 3),
            "radius_spread_px": round(max(radii) - min(radii), 3),
            "axis_cosine": round(cosine, 4),
            "centre_originally_within_96px": distance <= 96.0,
            "action": "SUPERVISED_REVIEW_ONLY_DO_NOT_PRINT",
            "printer_print_authorized": False,
            "saved_offsets_modified": False,
            "commissioning_modified": False,
        })
        if len(matches) > 1:
            raise ReacquisitionRefused(
                "Ambiguous nozzle correspondence: more than one independent moving circle")

    require(len(matches) == 1,
            "No uniquely reversible XY motion correspondence; retain fail-closed state")
    return matches[0]
