# Running the Simulation & Missions

How to launch the Gazebo + ArduPilot SITL simulation (headless or with GUI) and run missions with `src/main.py`.

> The repo has no dedicated sim launcher. `fly.sh` only starts `main.py` on the real drone (Jetson) inside tmux.
> The full sim sequence lives in `src/logs/pkgdrop_run/job.sh` (a SLURM headless run). The steps below break it apart so you can run it yourself.

---

## 0. Pick the mission — `src/info_files/config.txt`

```
connection=tcp:127.0.0.1:5763     # SITL (use /dev/ttyTHS1 on the real drone)
mission=4                         # single mission, or a sequence like 1,3,4
```

| # | Mission |
|---|---------|
| 1 | Waypoint navigation |
| 2 | Circuit time trial |
| 3 | Target localization |
| 4 | Package drop |
| 5 | Package delivery |
| 6 | Package recovery |
| 10 | Takeoff/land test |
| 11 | Geofence breach test |

Each mission reads its waypoints/params from the file mapped in `src/info_files/mission_files.txt` (e.g. `info_files/test_files/test_package_drop.txt`).

---

## 1. Environment (every terminal)

```bash
source ~/ardupilot/env.sh     # conda env autopilot_sim + GZ_* paths + headless OGRE
```

Note: `env.sh` sets `DISPLAY=:10` and `OGRE2_RENDER_SYSTEM_HEADLESS=True`. For the GUI, override these (see 2b).

---

## 2. Terminal 1 — Gazebo

Optional — regenerate a random target layout first:

```bash
cd ~/ardupilot/ardupilot_gazebo/worlds && python randomizer.py   # writes desert_mission_randomized.sdf
```

### 2a. Headless (no window, camera still renders)

```bash
cd ~/ardupilot/ardupilot_gazebo
gz sim -v4 -s -r worlds/desert_mission_randomized.sdf
```

### 2b. With GUI (needs a real display: local desktop, VNC, or `ssh -X`)

```bash
export DISPLAY=:0                         # or your VNC display / whatever ssh -X gave you
unset OGRE2_RENDER_SYSTEM_HEADLESS
cd ~/ardupilot/ardupilot_gazebo
gz sim -v4 -r worlds/desert_mission_randomized.sdf
```

Alternative: run the server headless (2a) and attach only a GUI client from a machine with a display:

```bash
gz sim -g
```

Wait ~15 s for the world to load.

---

## 3. Terminal 2 — ArduPilot SITL

```bash
source ~/ardupilot/env.sh
cd ~/ardupilot/ArduCopter
../Tools/autotest/sim_vehicle.py -v ArduCopter -f gazebo-iris --model JSON --no-rebuild -w \
  --add-param-file=$HOME/ardupilot/ardupilot_gazebo/config/gazebo-iris-gimbal.parm
```

- Leave off `--mavproxy-args="--non-interactive --daemon"` to get an interactive MAVProxy console (`mode guided`, `arm throttle`, …). Add it back for a fully headless run.
- Ready when you see `EKF3 IMU0 is using GPS` and port 5763 is listening: `ss -ltn | grep 5763`
- Optional: point QGroundControl at UDP 14550 to watch the map.

---

## 4. (Optional) Enable camera streaming

`job.sh` does this; `src/helper/sim_camera.py` reads frames directly over gz-transport, so it is probably not required:

```bash
gz topic -t /world/desert_mission/model/iris_drone/model/gimbal/link/pitch_link/sensor/camera/image/enable_streaming \
  -m gz.msgs.Boolean -p "data: 1"
```

---

## 5. Terminal 3 — Run the mission

```bash
source ~/ardupilot/env.sh
cd ~/autopliot/src                  # must run from src/ (relative info_files/ paths)
python -u main.py 2>&1 | tee logs/main_$(date +%F_%H-%M).log
```

`main.py` connects on `tcp:127.0.0.1:5763`, runs each mission listed in `config.txt` in order, and RTLs after the last one.

---

## 6. Shut down

```bash
pkill -x arducopter; pkill -f "gz sim"; pkill -f mavproxy
```

---

## All-in-one headless (batch)

`src/logs/pkgdrop_run/job.sh` runs everything above with timeouts and writes `gz.log`, `sitl.log` and `main.log` into its folder:

```bash
sbatch ~/autopliot/src/logs/pkgdrop_run/job.sh     # on the SLURM cluster
# or directly on a GPU node:
bash ~/autopliot/src/logs/pkgdrop_run/job.sh
```

Copy and edit the log paths for other runs; the mission is still taken from `config.txt`.

---

## Real drone (not sim)

Set `connection=/dev/ttyTHS1` in `config.txt`, then:

```bash
./fly.sh                   # starts main.py in tmux session 'drone'
tmux attach -t drone       # watch it; detach with Ctrl+B, D
```

`fly.sh` has the Jetson paths (`/home/ruauto/...`) hard-coded.
