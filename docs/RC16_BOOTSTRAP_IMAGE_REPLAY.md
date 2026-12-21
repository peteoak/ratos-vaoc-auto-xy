# RC16: offline four-frame bootstrap image replay (NO printer access)

**21 December 2026 — laboratory replay tool; NOT a release for printer installation.**

The previous nozzle reacquisition proof accepted geometry candidate arrays but did not extract them from actual photographs. This iteration adds three matched files:

- src/auto_xy_bootstrap_image_evidence_rc16.py: bounded local JPEG/PNG decoding, production-like Hough settings, commissioned radius ±18px, global annular comparison and independent strong local annular corroboration. It does NOT select whichever circle is nearest.
- scripts/rc16_bootstrap_image_replay.py: four-image local manifest, strict ordered capture and *declared* pose checks, same tool/session/homing labels, distinct SHA256 image bytes, unchanged dimensions, provisional-or-refused output.
- tests/test_rc16_bootstrap_image_replay.py: synthetic JPEG tests, mock independent corroboration, tampering, duplicate images, wrong homing, unsafe paths, missing captures and oversized circle sets.

### Private replay manifest schema

**The poses in this example are operator declarations, NOT Klipper-verified position receipts.** This program can explain an image hypothesis but cannot authorize a print. Each run must use a real commissioned profile, not the illustrative numbers.

Create a private folder with replay.json and four fresh raw camera images:

    {
      "schema": 1,
      "commissioned_center_px": [960.0, 546.0],
      "commissioned_radius_px": 151.0,
      "tool": 0,
      "session_id": "your_unique_run_20261221",
      "homing_epoch": "home_after_motors_on_001",
      "frames": [
        {"label": "zero_before", "image": "zero_before.jpg", "pose_mm": [0.0, 0.0], "tool": 0, "session_id": "your_unique_run_20261221", "homing_epoch": "home_after_motors_on_001", "captured_at_ms": 1000},
        {"label": "x_negative", "image": "x_negative.jpg", "pose_mm": [-0.25, 0.0], "tool": 0, "session_id": "your_unique_run_20261221", "homing_epoch": "home_after_motors_on_001", "captured_at_ms": 2000},
        {"label": "y_negative", "image": "y_negative.jpg", "pose_mm": [0.0, -0.25], "tool": 0, "session_id": "your_unique_run_20261221", "homing_epoch": "home_after_motors_on_001", "captured_at_ms": 3000},
        {"label": "zero_return", "image": "zero_return.jpg", "pose_mm": [0.0, 0.0], "tool": 0, "session_id": "your_unique_run_20261221", "homing_epoch": "home_after_motors_on_001", "captured_at_ms": 4000}
      ]
    }

The real December failure ZIPs have later scale-sweep frames, not these four exact backlash positions: **never relabel existing images as equivalent evidence**.

### Offline usage

In a non-printer Python environment with reviewed OpenCV/numpy:

    python3 -B scripts/rc16_bootstrap_image_replay.py --manifest /PRIVATE/CAPTURE_DIR/replay.json

Optionally: --output /PRIVATE/REPORT_DIR/replay_output.json (creates only a *new* output file). No SSH, live camera, G-code, print controls, offsets, or image modification are involved.

The report is marked UNVERIFIED_OFFLINE_IMAGE_REPLAY. It returns PROVISIONAL_UNTRUSTED_POSES or REFUSED and always has printer_print_authorized=false, saved_offsets_modified=false, commissioning_modified=false.

### Safety / qualification

An attached filament blob or reflection can move with the nozzle; two-axis tracking is evidence but not proof of nozzle identity. The original production initial 96px guard is unchanged. The PR #29 default-off later-sweep 12px mechanism remains separate. This replay cannot distinguish a genuine thermal shift from failed homing without real printer evidence.

Before any printer integration: conduct supervised measure-only capture at controlled cold/warm temperatures with fresh endstop homing; verify Klipper pose/homing/motors across all four actual moves, repeat the sequence, test false moving blobs, distinguish common camera shifts from tool-specific shifts and keep print release locked. A separate, exact-version installer/rollback and real hardware verification will be needed for any live candidate.


### Two rehomes at the same temperature (advisory repeatability)

The same four-pose camera sequence should be captured TWICE after distinct completed physical endstop homes, with motors enabled and temperatures stabilized. Each manifest requires the same commissioned profile, tool and camera_id, but distinct session_id and homing_epoch. Add this declaration to each manifest:

    "camera_id": "camera_fixed_0001",
    "temperatures_c": {"bed": 90.0, "t0": 155.0, "t1": 155.0}

Capture four independent JPEGs per home and provide unique, nonoverlapping image byte hashes. This is for *same-temperature* homing repeatability only: bed temperatures must agree within 2°C and both nozzle temperatures within 5°C. Cold and hot sessions must each have their own repeated-home test; comparing directly across a large temperature change cannot establish homing repeatability.

Use this **offline** command (no printer actions):

    python3 -B scripts/rc16_bootstrap_image_replay.py --manifest /PRIVATE/HOME_A/replay.json --repeat-manifest /PRIVATE/HOME_B/replay.json

The additional comparison checks whether the two independently tracked zero centres agree within 8px and both observed 0.25mm X/Y image movement vectors agree within 12px. Divergence indicates that repeatability is not proven; if repeatable, the response is still PROVISIONAL_REPEATABLE_IMAGE_SHIFT_NEEDS_REAL_HOMING_EVIDENCE and explicitly printer_print_authorized=false.

**Critical limitation:** The manifests merely *declare* the commanded poses, homing epochs, camera identity and temperatures. This cannot prove an endstop actually switched, the motors stayed enabled, the nozzle was mechanically seated, or that a photograph was taken after motion completed. A controller-produced signed/time-stamped physical pose/motor/homing trace would be necessary for a qualified live decision. No part of this offline replay loosens the production 96px commissioned initial limit or changes the PR #29 experimental 12px later-sweep path.
