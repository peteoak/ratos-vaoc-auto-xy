#!/usr/bin/env python3
"""Stage 3.1 conservative VAOC nozzle-rim detector.

Unchanged nominal Hough method for properly illuminated frames.  For dark
frames, use three contrast normalisations and accept ONLY if independent
estimates agree.  No tool movement or offset writes here.

Image detection is not physical nozzle-axis accuracy; review calibration data.
"""
from pathlib import Path

import cv2
import numpy as np

DEFAULT_ROI = None  # None means entire current camera frame; no fixed screen crop
MIN_RADIUS, MAX_RADIUS = 115, 185
# 8 px ~0.028 mm with previously measured ~285 px/mm.
MAX_DARK_CENTRE_SPREAD_PX = 8.0
MAX_DARK_RADIUS_SPREAD_PX = 12.0
# Experimental independent coarse edge-pattern locator. Precision coordinates
# remain the legacy full-resolution Hough centres (no interpolation/averaging).
COARSE_DOWNSAMPLE = .25
COARSE_SEARCH_RADIUS_PX = 380.0
COARSE_MIN_SCORE = .19
COARSE_MAX_HOUGH_ERROR_PX = 18.0
# If the global coarse winner is a reflection/ooze artifact, a LOCAL
# independent annular peak may corroborate the *same* unique Hough circle.
# Keep within 4% of the global-best correlation: never accept a weak
# secondary match, and never remove the commissioned centre/radius guards.
COARSE_LOCAL_MIN_RELATIVE_SCORE = .96
# Hough dp=1.25: ROI origins on 5-pixel intervals preserve global accumulator
# quantisation. Any unaligned crop can alter the centre by several pixels.
PRECISION_ROI_HALF = 260
PRECISION_ROI_ORIGIN_GRID = 5
PRECISION_ROI_EDGE_MARGIN = 28



def _coarse_nozzle_location(gray, expected_center, expected_radius,
                            search_radius_px=COARSE_SEARCH_RADIUS_PX):
    """Fast independent annular edge-template matcher, at quarter resolution.

    Returns a ROUGH centre for rejecting unrelated Hough candidates, never
    directly as a calibration coordinate. No image history or motion shortcuts.
    By default the search window allows calibration sweeps and diagnostic
    deviations. A tightly localised search is used ONLY to independently
    corroborate an already commissioned and unambiguous Hough circle.
    """
    if expected_center is None or expected_radius is None:
        raise ValueError('Two-stage detector requires commissioned nozzle centre/radius')
    scale = COARSE_DOWNSAMPLE
    small = cv2.resize(gray, None, fx=scale, fy=scale,
                       interpolation=cv2.INTER_AREA)
    edges = cv2.Canny(small, 35, 100)
    rr = int(round(float(expected_radius)*scale))
    half = rr+7
    kernel = np.zeros((2*half+1, 2*half+1), dtype=np.uint8)
    cv2.circle(kernel, (half,half), rr, 255, 2, cv2.LINE_AA)
    cv2.circle(kernel, (half,half), int(round(rr*.35)), 128, 1, cv2.LINE_AA)
    if edges.shape[0]<kernel.shape[0] or edges.shape[1]<kernel.shape[1]:
        raise ValueError('Two-stage camera ROI too small for nozzle rim')
    corr = cv2.matchTemplate(edges, kernel, cv2.TM_CCORR_NORMED)
    # Coordinates in correlation image refer to template TOP-LEFT.
    cx = float(expected_center[0])*scale-half
    cy = float(expected_center[1])*scale-half
    if (not np.isfinite(search_radius_px) or
            not 0 < search_radius_px <= COARSE_SEARCH_RADIUS_PX):
        raise ValueError('Invalid independent annular search radius')
    maxdist = search_radius_px*scale
    left = max(0,int(np.floor(cx-maxdist)))
    right = min(corr.shape[1],int(np.ceil(cx+maxdist))+1)
    top = max(0,int(np.floor(cy-maxdist)))
    bottom = min(corr.shape[0],int(np.ceil(cy+maxdist))+1)
    if left>=right or top>=bottom:
        raise ValueError('Two-stage expected nozzle position is outside image')
    crop = corr[top:bottom,left:right]
    _,score,_,best = cv2.minMaxLoc(crop)
    coarse = np.asarray([(best[0]+left+half)/scale,
                         (best[1]+top+half)/scale],dtype=float)
    if not np.isfinite(score) or score < COARSE_MIN_SCORE:
        raise ValueError('Two-stage coarse nozzle location uncertain (score %.3f)' % score)
    if float(np.linalg.norm(coarse-expected_center)) > search_radius_px:
        raise ValueError('Two-stage coarse location exceeds commissioned search region')
    return coarse, float(score)


def _local_annular_corrob(gray, roi_origin, hough_circle,
                           expected_radius, global_score):
    """Second independent annular peak must support this SAME Hough circle.

    Preserve Hough's precision coordinates, enforce the original maximum
    18px independent error, and require a peak nearly as strong as the
    global annular winner. Only invoked for normal-light two_stage_roi
    after the original global-coarse cross-check rejects all candidates.
    """
    position = np.asarray(hough_circle[:2], dtype=float)
    local_center = position - np.asarray(roi_origin, dtype=float)
    try:
        other_local, score = _coarse_nozzle_location(
            gray, local_center, expected_radius,
            search_radius_px=COARSE_MAX_HOUGH_ERROR_PX)
    except ValueError:
        return False
    if score < max(COARSE_MIN_SCORE,
                   float(global_score) * COARSE_LOCAL_MIN_RELATIVE_SCORE):
        return False
    return (float(np.linalg.norm(other_local-local_center))
            <= COARSE_MAX_HOUGH_ERROR_PX)


def _aligned_precision_crop(gray, coarse_local, radius):
    """Produce a Hough-grid-aligned, conservative local search frame.

    The original ROI is the Hough coordinate origin: quantisation alignment is
    RELATIVE to that origin even if a user-specified ROI starts off-grid. The
    520px crop fully contains the large 185px nozzle rim with a spare margin.
    Where that cannot be guaranteed, the unmodified full ROI is retained.
    No resizing, interpolation, or synthetic centre estimation is performed.
    """
    h, w = gray.shape
    half, grid = PRECISION_ROI_HALF, PRECISION_ROI_ORIGIN_GRID
    x = max(0, int(np.floor((float(coarse_local[0]) - half) / grid)) * grid)
    y = max(0, int(np.floor((float(coarse_local[1]) - half) / grid)) * grid)
    x2, y2 = min(w, x + 2 * half), min(h, y + 2 * half)
    margin = float(radius[1]) + PRECISION_ROI_EDGE_MARGIN
    if (float(coarse_local[0])-x < margin or x2-float(coarse_local[0]) < margin
            or float(coarse_local[1])-y < margin or y2-float(coarse_local[1]) < margin):
        return gray, 0, 0
    return gray[y:y2, x:x2], x, y


def _hough(gray, x, y, radius, param2=36, expected_center=None,
           expected_radius=None, coarse_center=None, ambiguous_selector=None,
           expected_center_limit_px=96.0):
    smoothed = cv2.GaussianBlur(gray, (7, 7), 1.5)
    found = cv2.HoughCircles(smoothed, cv2.HOUGH_GRADIENT, dp=1.25,
                             minDist=105, param1=105, param2=param2,
                             minRadius=radius[0], maxRadius=radius[1])
    if found is None:
        return None
    circles = np.asarray(found[0], dtype=float)
    circles[:, 0] += x
    circles[:, 1] += y
    circles = [c for c in circles if radius[0] <= c[2] <= radius[1]]
    # RC14 opt-in profile gate: reject background rings and reflections
    # BEFORE resolving multiple Hough candidates; do not simply choose the
    # nearest circle. More than one plausible remaining candidate still fails.
    if expected_center is not None:
        circles=[c for c in circles
                 if float(np.linalg.norm(c[:2]-expected_center)) <= expected_center_limit_px]
    if expected_radius is not None:
        circles=[c for c in circles if abs(float(c[2])-expected_radius) <= 18.]
    if coarse_center is not None:
        # Cross-check two DIFFERENT algorithms. A Hough centre is eligible only
        # when it independently agrees with the rough annular edge match.
        # If several candidates agree (or none does), fail closed.
        circles=[c for c in circles if float(np.linalg.norm(c[:2]-coarse_center))
                 <= COARSE_MAX_HOUGH_ERROR_PX]
    if not circles:
        return None
    if len(circles) == 2 and ambiguous_selector is not None:
        # The selector sees only candidates already accepted by expected
        # position, expected radius AND independent coarse annular location.
        # Never use a photograph to rescue a geometrically rejected circle.
        index = ambiguous_selector(circles, coarse_center,
                                   expected_center, expected_radius)
        if type(index) is not int or index not in (0, 1):
            raise ValueError('Ambiguous nozzle tie-break returned invalid candidate')
        return circles[index]
    if len(circles) != 1:
        raise ValueError('Ambiguous camera ROI: %d nozzle-sized circles detected; '
                         'commission a tighter image crop rather than guessing' % len(circles))
    return circles[0]


def detect(path, roi=DEFAULT_ROI, radius=(MIN_RADIUS, MAX_RADIUS), annotate=None,
           expected_center=None, expected_radius=None, detector_mode='legacy',
           ambiguous_selector=None, expected_center_limit_px=96.0):
    if detector_mode not in ('legacy','two_stage','two_stage_roi'):
        raise ValueError('Unknown detector mode')
    if detector_mode in ('two_stage','two_stage_roi') and expected_center is None:
        raise ValueError('Two-stage detector requires an accepted commissioned profile')
    if not np.isfinite(expected_center_limit_px) or not 8.0 <= expected_center_limit_px <= 96.0:
        raise ValueError('Invalid commissioned/motion centre acceptance limit')
    if expected_center is None and expected_center_limit_px != 96.0:
        raise ValueError('Narrow motion centre guard requires a commissioned centre')
    if (expected_center is None) != (expected_radius is None):
        raise ValueError('Commissioned guard needs both nozzle centre and radius')
    if expected_center is not None:
        expected_center=np.asarray(expected_center,dtype=float)
        expected_radius=float(expected_radius)
        if (expected_center.shape!=(2,) or not np.all(np.isfinite(expected_center))
                or not np.isfinite(expected_radius) or not 115<=expected_radius<=185):
            raise ValueError('Invalid commissioned nozzle guard')
    im = cv2.imread(str(path))
    if im is None:
        raise ValueError(f'Cannot read {path}')
    if roi is None or roi == 'auto':
        x, y, w, h = (0, 0, im.shape[1], im.shape[0])
    else:
        x, y, w, h = roi
    if w <= 0 or h <= 0 or x < 0 or y < 0 or x+w > im.shape[1] or y+h > im.shape[0]:
        raise ValueError(f'Image {path} does not contain requested ROI')
    gray = cv2.cvtColor(im[y:y+h, x:x+w], cv2.COLOR_BGR2GRAY)
    # Brightness measured only around the nozzle, not over the entire frame.
    roi_mean = float(gray.mean())
    mode = 'normal'
    coarse_center = None
    if detector_mode in ('two_stage','two_stage_roi'):
        # The independent coarse detector NEVER supplies the precision result.
        # Hough still determines the same full-resolution centre as in legacy.
        # Use the entire current ROI with coordinates converted to that ROI.
        coarse_local, coarse_score = _coarse_nozzle_location(
            gray, expected_center-np.array([x,y],dtype=float), expected_radius)
        coarse_center = coarse_local + np.asarray([x,y],dtype=float)
        mode = 'two-stage'
    precision_gray, precision_x, precision_y = gray, x, y
    crop_x = crop_y = 0
    if detector_mode == 'two_stage_roi':
        precision_gray, crop_x, crop_y = _aligned_precision_crop(gray, coarse_local, radius)
        precision_x, precision_y = x + crop_x, y + crop_y
        mode = 'two-stage-roi' if precision_gray is not gray else 'two-stage-roi-fallback'
    if roi_mean >= 45:
        best = _hough(precision_gray, precision_x, precision_y, radius,
                      expected_center=expected_center,
                      expected_radius=expected_radius, coarse_center=coarse_center,
                      ambiguous_selector=ambiguous_selector,
                      expected_center_limit_px=expected_center_limit_px)
        if best is None and detector_mode == 'two_stage_roi':
            # The global coarse winner can be pulled away by nozzle ooze or
            # bright hardware despite the genuine Hough circle being clearly
            # present. Do NOT relax Hough thresholds, commissioned centre/
            # radius bounds, or ambiguity handling. Re-run Hough without
            # global-coarse filtering, then require a near-global-strength
            # INDEPENDENT local annular peak supporting that exact circle.
            # No appearance scoring can rescue a geometry ambiguity here.
            candidate = _hough(
                precision_gray, precision_x, precision_y, radius,
                expected_center=expected_center,
                expected_radius=expected_radius, coarse_center=None,
                ambiguous_selector=None,
                expected_center_limit_px=expected_center_limit_px)
            if candidate is None and precision_gray is not gray:
                # The mislocated coarse crop may have missed the true rim.
                # This slower full-ROI check occurs only after a rejection.
                candidate = _hough(
                    gray, x, y, radius,
                    expected_center=expected_center,
                    expected_radius=expected_radius, coarse_center=None,
                    ambiguous_selector=None,
                    expected_center_limit_px=expected_center_limit_px)
            if (candidate is not None and
                    _local_annular_corrob(
                        gray, (x,y), candidate,
                        expected_radius, coarse_score)):
                best = candidate
                mode = 'two-stage-roi-local-annular'
        if best is None:
            raise ValueError(f'No plausible nozzle rim in normally lit image {path}; '
                             f'ROI mean={roi_mean:.1f}; clean/focus/check lighting')
    else:
        # Reject effectively black frames before contrast enhancement;
        # stretching sensor noise into a circle would be unsafe.
        if roi_mean < 15 or np.percentile(gray, 98) < 55:
            raise ValueError(f'No usable nozzle illumination in {path}: '
                             f'ROI mean={roi_mean:.1f}. Restore lighting.')
        # The previous failure had ROI mean ~20 vs >90 for normal captures.
        # Different enhancement methods must produce consistent estimates.
        clahe = cv2.createCLAHE(clipLimit=2.0, tileGridSize=(8, 8)).apply(gray)
        equal = cv2.equalizeHist(gray)
        gamma = np.uint8(np.clip((gray / 255.) ** .45 * 255, 0, 255))
        variants = [('clahe', clahe), ('equalized', equal), ('gamma', gamma)]
        hits = []
        for name, image in variants:
            # Apply contrast enhancement to the full frame first, preserving
            # legacy brightness/CLAHE behaviour, then take the aligned ROI.
            local = image[crop_y:crop_y+precision_gray.shape[0],
                          crop_x:crop_x+precision_gray.shape[1]]
            circle = _hough(local, precision_x, precision_y, radius,
                            expected_center=expected_center,
                            expected_radius=expected_radius, coarse_center=coarse_center,
                      ambiguous_selector=ambiguous_selector,
                      expected_center_limit_px=expected_center_limit_px)
            if circle is not None:
                hits.append((name, circle))
        if len(hits) < 3:
            raise ValueError(f'Low-light nozzle image ambiguous ({len(hits)}/3 '
                             f'enhancement methods agreed to detect a candidate): '
                             f'{path}. ROI mean={roi_mean:.1f}. Improve lighting.')
        estimates = np.asarray([hit[1] for hit in hits])
        centers = estimates[:, :2]
        centre_spread = max(float(np.linalg.norm(a-b))
                            for a in centers for b in centers)
        radius_spread = float(np.ptp(estimates[:, 2]))
        if (centre_spread > MAX_DARK_CENTRE_SPREAD_PX or
                radius_spread > MAX_DARK_RADIUS_SPREAD_PX):
            raise ValueError(f'Low-light nozzle detection inconsistent for {path}: '
                             f'centre spread={centre_spread:.1f}px, '
                             f'radius spread={radius_spread:.1f}px. '
                             f'Improve illumination rather than relaxing QC.')
        best = np.median(estimates, axis=0)
        mode = (('two-stage-roi-low-light-consensus' if detector_mode == 'two_stage_roi'
                 else 'two-stage-low-light-consensus') if coarse_center is not None
                else 'low-light-consensus')

    if annotate is not None:
        out = im.copy()
        cv2.rectangle(out, (x,y), (x+w,y+h), (60,200,255), 2)
        cx, cy, r = [int(round(v)) for v in best]
        cv2.circle(out, (cx,cy), r, (0,230,0), 3)
        cv2.drawMarker(out, (cx,cy), (0,0,255), cv2.MARKER_CROSS, 35, 3)
        cv2.putText(out, f'{mode} ROI brightness={roi_mean:.1f}',
                    (24, 48), cv2.FONT_HERSHEY_SIMPLEX, .9,
                    (0, 230, 0) if mode=='normal' else (0,180,255), 2)
        if not cv2.imwrite(str(annotate), out,
                           [cv2.IMWRITE_JPEG_QUALITY,85]):
            raise ValueError(f'Failed to write detection diagnostic {annotate}')
    return best


def register_nozzle_features(anchor_path, sample_path, anchor_center, hough_center,
                             half_sizes=(64, 96), search_px=16,
                             min_score=.990, max_template_agreement_px=1.5,
                             max_hough_disagreement_px=8.0):
    """Fail-closed image registration for a single nozzle's calibration sweep.

    Use the existing Hough detection to locate the same nozzle in both images.
    Track interior nozzle features using two independent template sizes.
    This is EXPERIMENTAL; passing does not establish physical accuracy.
    """
    base = cv2.imread(str(anchor_path), cv2.IMREAD_GRAYSCALE)
    sample = cv2.imread(str(sample_path), cv2.IMREAD_GRAYSCALE)
    if base is None or sample is None or base.shape != sample.shape:
        raise ValueError('Registration images missing or dimensions differ')
    anchor = np.asarray(anchor_center, dtype=float)
    circle = np.asarray(hough_center, dtype=float)
    if (anchor.shape != (2,) or circle.shape != (2,)
            or not np.all(np.isfinite(anchor)) or not np.all(np.isfinite(circle))):
        raise ValueError('Non-finite or invalid registration centres')
    ax, ay = [int(round(v)) for v in anchor]
    cx, cy = [int(round(v)) for v in circle]
    estimates, scores = [], []
    for half in half_sizes:
        template = base[ay-half:ay+half, ax-half:ax+half]
        search = sample[cy-half-search_px:cy+half+search_px,
                        cx-half-search_px:cx+half+search_px]
        if (template.shape != (2*half, 2*half) or
                search.shape != (2*(half+search_px), 2*(half+search_px))):
            raise ValueError('Nozzle registration template outside camera frame')
        if float(template.std()) < 10 or float(search.std()) < 10:
            raise ValueError('Registration image has insufficient features')
        correlation = cv2.matchTemplate(search, template, cv2.TM_CCOEFF_NORMED)
        _, score, _, top_left = cv2.minMaxLoc(correlation)
        if not np.isfinite(score) or score < min_score:
            raise ValueError('Nozzle registration correlation too weak: %.4f' % score)
        # Top-left of match is offset from the sample's Hough-centred crop.
        estimate = anchor + np.asarray([cx+top_left[0]-search_px-ax,
                                        cy+top_left[1]-search_px-ay], dtype=float)
        estimates.append(estimate)
        scores.append(float(score))
    disagreement = float(np.linalg.norm(estimates[0]-estimates[1]))
    if disagreement > max_template_agreement_px:
        raise ValueError('Two nozzle templates disagree by %.2f px' % disagreement)
    refined = np.mean(estimates, axis=0)
    hough_gap = float(np.linalg.norm(refined-circle))
    if hough_gap > max_hough_disagreement_px:
        raise ValueError('Hough versus feature location differs by %.2f px' % hough_gap)
    return {'center_px': refined.tolist(),
            'hough_center_px': circle.tolist(),
            'scores': scores, 'template_disagreement_px': disagreement,
            'hough_disagreement_px': hough_gap}
