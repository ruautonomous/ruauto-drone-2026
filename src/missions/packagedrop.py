import asyncio 
from pymavlink import mavutil
from pymavlink.dialects.v20 import common

from utils.drone import Drone
from utils.takeoff import *
from utils.armdisarm import *
from utils.reposition import *
import utils.mode as mode
from helper.servo_test import *
from helper.file_reader import read_config_file
from helper.gimbal import reposition_gimbal

import cv2
import numpy as np
import time
import os
from typing import Tuple, Optional
os.environ["OPENCV_FFMPEG_CAPTURE_OPTIONS"] = "protocol_whitelist;file,rtp,udp"
class PackageDrop:

    def __init__(self, drone: Drone, file, sim: bool = False):
        self.drone = drone
        self.sim = sim
        config = read_config_file(file=file)
        self.config = config
        self.newest_frame = None
        self.takeoff_alt = float(config["takeoff_alt"])
        self.drop_alt = float(config["drop_alt"])
        drop_loc: str = config['drop_loc'] 
        drop_loc = drop_loc.removesuffix('\n').split(',')
        self.drop_loc = [float(drop_loc[0]), float(drop_loc[1])]
        self.status_frame = False
        # Bullseye mission constants
        self.MIN_ALT_METERS = 7
        self.PIXEL_TOLERANCE = 20
        self.GAIN = 0.002
        self.MAX_VEL =0.8 
        self.SLEEP_WAIT = 0.1
        pass

    async def upload_mission(self, rtl: bool = True):
        # camera runs in the background for the whole mission. it must NOT be awaited (it never returns)
        camera_task = asyncio.create_task(self.sim_camera() if self.sim else self.camera())
        await self.movement_mission(rtl)
        camera_task.cancel()
        pass

    async def movement_mission(self, rtl: bool = True):
        #swap back if u need to current: 1.  reposition the gimbal 2. takeoff
        effective_alt = max(self.takeoff_alt, self.MIN_ALT_METERS)
        try:
            await reposition_gimbal(drone=self.drone, pitch=-90)
        except Exception as err:
            print(f'Error repositioning gimbal: {err}')
        await takeoff(drone=self.drone, target_alt=effective_alt)
        await reposition_drone_deg(drone=self.drone, coordinates=self.drop_loc)


        print(f'DROP LOC IS {self.drop_loc}')
        try:
            current_frame = await self.wait_for_frame()
            if current_frame is None:
                print("Warning: no camera frame. dropping without centering")
            else:
                cv2.imwrite("frame_drop.jpg", current_frame)
                # ~20 seconds of centering attempts
                await self.center_on_bullseye(max_iterations=20 / self.SLEEP_WAIT)
        except Exception as err:
            print(f'camera does not work ({err}). dropping now')
        await self.drop_package()
        
        if rtl:
            await return_to_launch(drone=self.drone)

    def detect_bullseye(self, image) -> Optional[Tuple[int, int, int]]:
        """
        Detect bullseye center using concentric circles
        Returns: (x, y, radius) of the detected bullseye, or None if not found
        """
        # Convert to grayscale if needed
        if len(image.shape) == 3:
            gray = cv2.cvtColor(image, cv2.COLOR_BGR2GRAY)
        else:
            gray = image.copy()
        
        # Blur to reduce noise
        gray = cv2.GaussianBlur(gray, (9, 9), 2)
        
        # Detect circles using HoughCircles
        circles = cv2.HoughCircles(
            gray,
            cv2.HOUGH_GRADIENT,
            dp=1.2,
            minDist=100,
            param1=100,
            param2=30,
            minRadius=20,
            maxRadius=0
        )
        
        if circles is not None:
            circles = np.int32(np.around(circles))
            
            # If multiple circles detected, find the center of concentric circles
            if len(circles[0]) > 1:
                centers = [(circle[0], circle[1]) for circle in circles[0]]
                # Average center for concentric circles
                cx = int(np.mean([c[0] for c in centers]))
                cy = int(np.mean([c[1] for c in centers]))
                # Use radius of the largest circle
                radius = max([circle[2] for circle in circles[0]])
                return (cx, cy, radius)
            else:
                # Single circle detected
                x, y, r = circles[0][0]
                return (x, y, r)
        
        return None
    async def sim_camera(self):
        from helper.sim_camera import open_sim_camera
        cap = await asyncio.to_thread(open_sim_camera)
        if not cap.isOpened():
            print("CRITICAL ERROR: Cannot open sim camera.")
            return

        print("Camera connected! Waiting for frames...")

        while True:
            ret, frame = await asyncio.to_thread(cap.read)
            if not ret:
                print("Can't receive frame. Is Gazebo streaming?")
                break
            else:
                self.set_camera_frame(frame)
                #cv2.imwrite(f"frame{i}.jpg",frame)
            await asyncio.sleep(0.01) #for simulation

    async def camera(self):
        cam_id = 0

        # Initialize capture
        # We try V4L2 first as it's standard for the SIYI A8 Mini
        cap = cv2.VideoCapture(cam_id, cv2.CAP_V4L2)

        # Set the resolution to match your SIYI output
        cap.set(cv2.CAP_PROP_FRAME_WIDTH, 1920)
        cap.set(cv2.CAP_PROP_FRAME_HEIGHT, 1080)

        if not cap.isOpened():
            print(f"Error: Could not open camera at /dev/video{cam_id}")
            return

        print("Stream Started. Press 'q' to exit.")
        counter = 0
        while True:
            ret, frame = await asyncio.to_thread(cap.read)
            if not ret:
                print("Empty frame received. Check connections.")
                counter += 1
                if counter >= 15:
                    cap.release()
                    await return_to_launch(drone=self.drone)
                    return
            else:
                counter = 0
                self.set_camera_frame(frame)
            await asyncio.sleep(0.5)
 
    def calculate_movement_to_center(self, target_x, target_y, frame_width, frame_height):
        """
        Calculate velocity commands to center drone on target
        Returns: (vx, vy, vz, is_centered) - velocity commands and centering status
        """
        frame_center_x = frame_width // 2
        frame_center_y = frame_height // 2
        
        error_x = target_x - frame_center_x
        error_y = target_y - frame_center_y
        
        print(f"Error X: {error_x}, Error Y: {error_y}")
        
        # Check if centered within tolerance
        is_centered = (abs(error_x) < self.PIXEL_TOLERANCE and 
                      abs(error_y) < self.PIXEL_TOLERANCE)
      
        if is_centered:
            return (0, 0, 0, True)
        
        # Apply deadband to prevent oscillation
        if abs(error_x) < self.PIXEL_TOLERANCE:
            error_x = 0
        if abs(error_y) < self.PIXEL_TOLERANCE:
            error_y = 0
        
        # Convert to velocity commands
        vx = -error_y * self.GAIN  # forward/back (NED frame)
        vy = error_x * self.GAIN  # left/right (NED frame)
        vz = 0  # hold altitude by default
        
        # Clamp velocities to maximum
        vx = max(min(vx, self.MAX_VEL), -self.MAX_VEL)
        vy = max(min(vy, self.MAX_VEL), -self.MAX_VEL)
        
        return (vx, vy, vz, False)

    def stop_movement_when_centered(self, is_centered):
        """
        Stop drone movement when centered on target
        Returns: True if mission should continue, False if complete
        """
        if is_centered:
            # Send zero velocity command to stop movement
            #print("Drone centered on target - movement stopped")
            return False
        
        return True

    async def wait_for_frame(self, timeout=10.0):
        """Waits up to timeout seconds for the first camera frame. Returns the frame or None"""
        waited = 0.0
        while self._get_camera_frame() is None and waited < timeout:
            await asyncio.sleep(0.1)
            waited += 0.1
        return self._get_camera_frame()

    async def center_on_bullseye(self, max_iterations):
        """Runs bullseye_mission until centered or max_iterations, recording the frames to output.mp4"""
        out = None
        is_centered = False
        for _ in range(int(max_iterations)):
            frame = self._get_camera_frame()
            if frame is not None:
                if out is None:
                    fourcc = cv2.VideoWriter_fourcc(*'mp4v')
                    out = cv2.VideoWriter('output.mp4', fourcc, 1 / self.SLEEP_WAIT, (frame.shape[1], frame.shape[0]))
                out.write(frame)
            is_centered = await self.bullseye_mission()
            print(is_centered)
            if is_centered:
                break
            await asyncio.sleep(self.SLEEP_WAIT)
        if out is not None:
            out.release()
        return is_centered

    def set_camera_frame(self, frame):
        self.newest_frame = frame

    def _get_camera_frame(self):
        """
        Placeholder for camera frame acquisition
        You need to implement this based on your camera setup
        """
        return self.newest_frame
        # Example implementation:
        # return your_camera.get_frame()
        pass

    async def bullseye_mission(self):
        # -*- coding: utf-8 -*-
        """opencv bullseye detection
        Processes the current frame to detect the bullseye and adjust drone velocity.
        Returns True if the drone is successfully centered, False otherwise.
        """
        i =0
    
        try:
            # 1. DETECTION PHASE - Detect bullseye using concentric circles
            frame = self._get_camera_frame()
        
            if frame is None:
                print("No camera frame available")
                return False

            
            detection_result = self.detect_bullseye(frame)
        
            frame_height, frame_width = frame.shape[:2]

            if detection_result is None:
                print("No bullseye detected")
                return False
            #cv2.imwrite("frame.jpg",frame)
            target_x, target_y, radius = detection_result
            print(f"Bullseye detected at: ({target_x}, {target_y}), radius: {radius}")
        
            # 2. MOVEMENT PHASE - Calculate movement using detected center
            current_alt = await self.drone.get_altitude()
            vx, vy, vz, is_centered = self.calculate_movement_to_center(
                int(target_x), int(target_y), frame_width, frame_height
            )
        
            # Altitude safety check
            if current_alt < self.MIN_ALT_METERS:
                vz = -0.5  # ascend slightly
        
            # 3. STOPPING PHASE - Stop when drone reaches center within tolerance
            if not self.stop_movement_when_centered(is_centered):
                print("Mission complete - drone centered on bullseye!")
                cv2.imwrite("finalframe.jpg", frame)
                await reposition_velocity(drone=self.drone, vx=0, vy=0, vz=0) # CHANGE TO LOITER IF NECESSARY
                return True
        
            # Send movement commands if not centered
            await reposition_velocity(drone=self.drone, vx=vx, vy=vy, vz=vz)
            
            return False
        except KeyboardInterrupt:
            print("Mission interrupted by user")
            self.stop_movement_when_centered(True)  # Force stop
        except Exception as e:
            print(f"Error in bullseye mission: {e}")
            self.stop_movement_when_centered(True)  # Force stop
            return False


    async def drop_package(self, servo_num = 1, servo_value = SERVO_MIN_DROP):
        log_system(msgname="DROPPING PACKAGE", msg=f"Dropping package")
        await servo_open_close(drone=self.drone, servo_num=servo_num, servo_value=servo_value)
        log_system(msgname="DROPPED PACKAGE", msg=f"Hopefully it dropped :pray:")
        pass
