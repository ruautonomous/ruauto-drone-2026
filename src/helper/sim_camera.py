"""Simulated gimbal camera, read straight from Gazebo over gz-transport.

Replaces cv2.VideoCapture("drone.sdp"): no SDP file, UDP port 5600 or
enable_streaming call needed. The returned object has the same isOpened(),
read() and release() calls, plus read_depth() for the depth camera.

The reader lives in the ArduPilot tree (ardupilot_gazebo/scripts); set
ARDUPILOT_HOME if that isn't ~/ardupilot.
"""
import os
import sys

_SCRIPTS = os.path.join(
    os.environ.get("ARDUPILOT_HOME", os.path.expanduser("~/ardupilot")),
    "ardupilot_gazebo", "scripts",
)
if _SCRIPTS not in sys.path:
    sys.path.append(_SCRIPTS)

from gz_image_capture import GazeboVideoCapture  # noqa: E402


def open_sim_camera(timeout=10.0):
    """Open the Gazebo gimbal camera; read() gives (ret, BGR frame)."""
    return GazeboVideoCapture(timeout=timeout)
