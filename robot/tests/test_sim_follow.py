import unittest

from laptop.calibration import ManualCompensator
from laptop.protocol import body_axes
from laptop.sim_follow import DRIBBLER_BUTTON, STOPPED, command_input


class CommandInputTest(unittest.TestCase):
    def test_tracked_robot_follows_the_command(self):
        command = {"forward": 0.5, "left": -0.2, "turn": 0.1, "dribble": True, "tracked": True}
        self.assertEqual(
            command_input(command),
            (body_axes(0.5, -0.2, 0.1), frozenset([DRIBBLER_BUTTON])),
        )

    def test_robot_the_camera_lost_is_stopped(self):
        command = {"forward": 0.5, "left": 0.0, "turn": 0.0, "dribble": True, "tracked": False}
        self.assertEqual(command_input(command), STOPPED)

    def test_no_command_is_stopped(self):
        self.assertEqual(command_input(None), STOPPED)

    def test_manual_compensator_adjusts_tracked_command(self):
        comp = ManualCompensator(
            deadband_forward=0.12,
            forward_scale=1.25,
            left_scale=0.80,
            turn_ccw_scale=1.10,
            turn_cw_scale=0.90,
        )
        cmd = {"forward": 0.6, "left": 0.4, "turn": 0.0, "dribble": False, "tracked": True}
        axes, buttons = command_input(cmd, compensator=comp)
        f_out, l_out, t_out = -axes[1], -axes[0], -axes[2]
        self.assertGreater(f_out, l_out * 2.0)
        self.assertAlmostEqual(t_out, 0.0, places=6)
        self.assertEqual(buttons, frozenset())


if __name__ == "__main__":
    unittest.main()
