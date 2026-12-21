"""Synthetic, offline RC16 motion reacquisition proof regression suite.

This verifies the *read-only advisory-only* temporal geometry selector,
NOT actual nozzle identity, printer motion, camera shape or print permission.
"""
import importlib.util
from pathlib import Path
import unittest

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location(
    "motion_reacquisition", ROOT / "src/auto_xy_motion_reacquisition_rc16.py")
proof = importlib.util.module_from_spec(spec)
spec.loader.exec_module(proof)

POSES = {k: list(v) for k, v in proof.POSES.items()}


def circle(x, y, r=151., **extras):
    return dict(center_px=[float(x), float(y)], radius_px=float(r),
                hough_rim=True, annular_corrob=True, normal_light=True,
                **extras)


class BootstrapMotionEvidence(unittest.TestCase):
    def setUp(self):
        self.frames = {
            "zero_before": [circle(1100., 540.)],
            "x_negative": [circle(1025., 540.)],
            "y_negative": [circle(1100., 465.)],
            "zero_return": [circle(1102., 542.)],
        }

    def check(self, frames=None, poses=None, center=(960., 546.), radius=151.):
        return proof.propose_motion_reacquisition(
            commissioned_center_px=list(center),
            commissioned_radius_px=radius,
            frames=self.frames if frames is None else frames,
            verified_poses_mm=POSES if poses is None else poses)

    def test_large_initial_shift_reacquired_for_review_not_print(self):
        result = self.check()
        self.assertGreater(result["distance_from_commissioned_px"], 96.)
        self.assertLess(result["return_error_px"], 8.)
        self.assertEqual(result["action"], "SUPERVISED_REVIEW_ONLY_DO_NOT_PRINT")
        self.assertFalse(result["printer_print_authorized"])
        self.assertFalse(result["saved_offsets_modified"])
        self.assertFalse(result["commissioning_modified"])

    def test_stationary_reflection_does_not_follow_two_axes(self):
        f={k:[circle(960.,546.)] for k in self.frames}
        with self.assertRaisesRegex(proof.ReacquisitionRefused,
                                    "stationary background rings"):
            self.check(frames=f)

    def test_reflection_may_be_present_but_only_unique_motion_matches(self):
        f={k: rows + [circle(960., 546., r=150.)]
           for k,rows in self.frames.items()}
        result = self.check(frames=f)
        self.assertGreater(result["distance_from_commissioned_px"],96.)

    def test_two_independent_moving_circles_are_ambiguous(self):
        f={k:rows+[circle(rows[0]["center_px"][0]+12,
                          rows[0]["center_px"][1]+6)]
           for k,rows in self.frames.items()}
        with self.assertRaisesRegex(proof.ReacquisitionRefused,
                                    "Ambiguous nozzle correspondence"):
            self.check(frames=f)

    def test_missed_second_axis_refuses(self):
        f={k:list(rows) for k,rows in self.frames.items()}
        f["y_negative"]=[circle(1099.,540.)]
        with self.assertRaisesRegex(proof.ReacquisitionRefused,
                                    "No uniquely reversible"):
            self.check(frames=f)

    def test_unrealistic_movement_refuses(self):
        f={k:list(rows) for k,rows in self.frames.items()}
        f["x_negative"]=[circle(850.,540.)]
        with self.assertRaises(proof.ReacquisitionRefused):
            self.check(frames=f)

    def test_return_position_instability_refuses(self):
        f={k:list(rows) for k,rows in self.frames.items()}
        f["zero_return"]=[circle(1125.,555.)]
        with self.assertRaisesRegex(proof.ReacquisitionRefused,
                                    "No uniquely reversible"):
            self.check(frames=f)

    def test_temperature_shift_beyond_conservative_envelope_refuses(self):
        # Candidate starts 240px away from commissioned reference.
        f={
            "zero_before":[circle(1200,546)],
            "x_negative":[circle(1125,546)],
            "y_negative":[circle(1200,471)],
            "zero_return":[circle(1201,546)]}
        with self.assertRaises(proof.ReacquisitionRefused):
            self.check(frames=f)

    def test_residual_filament_radius_changes_refuse(self):
        f={k:list(rows) for k,rows in self.frames.items()}
        f["y_negative"]=[circle(1100,465,r=166)]
        with self.assertRaises(proof.ReacquisitionRefused):
            self.check(frames=f)

    def test_unqualified_reflection_or_blob_refuses_before_tracking(self):
        f={k:list(rows) for k,rows in self.frames.items()}
        f["zero_before"]=[dict(self.frames["zero_before"][0],
                               annular_corrob=False)]
        with self.assertRaisesRegex(proof.ReacquisitionRefused,
                                    "Unqualified candidate"):
            self.check(frames=f)

    def test_missing_or_wrong_pose_receipts_refuse(self):
        bad=dict(POSES)
        bad["x_negative"]=[-.19,0.]
        with self.assertRaisesRegex(proof.ReacquisitionRefused,
                                    "controller-verified backlash pose"):
            self.check(poses=bad)
        bad.pop("x_negative")
        with self.assertRaises(proof.ReacquisitionRefused):
            self.check(poses=bad)

    def test_no_camera_images_or_partial_sequence_refuses(self):
        with self.assertRaisesRegex(proof.ReacquisitionRefused,
                                    "Four exact fresh frame"):
            self.check(frames={"zero_before": self.frames["zero_before"]})
        with self.assertRaisesRegex(proof.ReacquisitionRefused,
                                    "No image candidates"):
            self.check(frames={**self.frames,"zero_return":[]})

    def test_collinear_camera_paths_not_valid_2d_proof(self):
        f={k:list(rows) for k,rows in self.frames.items()}
        f["y_negative"]=[circle(1100-60, 540-7)]
        with self.assertRaisesRegex(proof.ReacquisitionRefused,
                                    "No uniquely reversible"):
            self.check(frames=f)

    def test_nonfinite_or_invalid_radius_never_provisional(self):
        f={k:list(rows) for k,rows in self.frames.items()}
        f["zero_before"]=[circle(float("nan"),546.)]
        with self.assertRaises(proof.ReacquisitionRefused):
            self.check(frames=f)
        with self.assertRaises(proof.ReacquisitionRefused):
            self.check(radius=210.)

    def test_overflowing_or_unknown_candidates_refuse(self):
        f={k:list(rows) for k,rows in self.frames.items()}
        f["zero_before"]=[circle(1100.,540.) for _ in range(13)]
        with self.assertRaisesRegex(proof.ReacquisitionRefused,"excessive ambiguity"):
            self.check(frames=f)


if __name__ == "__main__":
    unittest.main()
