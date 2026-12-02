"""Object detection check before flight: runs the YOLO model and draws the boxes with cv2.rectangle.

Run from src/:
    python test_object_detection.py --source sim                  # Gazebo gimbal camera (sim must be running)
    python test_object_detection.py --source path/to/image.jpg    # one image
    python test_object_detection.py --source path/to/folder       # every image in a folder
    python test_object_detection.py --source path/to/video.mp4    # video -> annotated.mp4
    python test_object_detection.py --source 0                    # camera index (e.g. /dev/video0)
    python test_object_detection.py --source rtsp://192.168.144.25:8554/main.264

Annotated output goes to --out (default det_out/).
"""
import argparse
import os
import sys
import time

import cv2

IMAGE_EXTS = (".jpg", ".jpeg", ".png", ".bmp")
VIDEO_EXTS = (".mp4", ".avi", ".mov", ".mkv")

BOX_COLOR = (0, 255, 0)
TEXT_COLOR = (0, 0, 0)


def draw_detections(frame, result, names):
    """Draws a box + 'class conf' label for every detection. Returns the list of detections."""
    detections = []
    if result.boxes is None:
        return detections
    boxes = result.boxes.xyxy.cpu().numpy()
    confs = result.boxes.conf.cpu().numpy()
    classes = result.boxes.cls.cpu().numpy().astype(int)
    for (x1, y1, x2, y2), conf, cls in zip(boxes, confs, classes):
        x1, y1, x2, y2 = int(x1), int(y1), int(x2), int(y2)
        label = f"{names.get(cls, cls)} {conf:.2f}"
        cv2.rectangle(frame, (x1, y1), (x2, y2), BOX_COLOR, 2)
        (tw, th), base = cv2.getTextSize(label, cv2.FONT_HERSHEY_SIMPLEX, 0.5, 1)
        ty = max(y1, th + base + 2)
        cv2.rectangle(frame, (x1, ty - th - base - 2), (x1 + tw + 2, ty), BOX_COLOR, -1)
        cv2.putText(frame, label, (x1 + 1, ty - base), cv2.FONT_HERSHEY_SIMPLEX, 0.5, TEXT_COLOR, 1, cv2.LINE_AA)
        detections.append((x1, y1, x2, y2, int(cls), float(conf)))
    return detections


def frame_source(source, max_frames):
    """Yields (name, frame) from the sim camera, an image, a folder, a video, a camera index or a stream URL."""
    if source == "sim":
        from helper.sim_camera import open_sim_camera
        cap = open_sim_camera()
        if not cap.isOpened():
            sys.exit("Could not open the sim camera. Is Gazebo running (gz sim ... -r)?")
    elif os.path.isdir(source):
        files = sorted(f for f in os.listdir(source) if f.lower().endswith(IMAGE_EXTS))
        for f in files[:max_frames] if max_frames > 0 else files:
            frame = cv2.imread(os.path.join(source, f))
            if frame is not None:
                yield f, frame
        return
    elif source.lower().endswith(IMAGE_EXTS):
        frame = cv2.imread(source)
        if frame is None:
            sys.exit(f"Could not read image {source}")
        yield os.path.basename(source), frame
        return
    else:
        cap = cv2.VideoCapture(int(source) if source.isdigit() else source)
        if not cap.isOpened():
            sys.exit(f"Could not open {source}")

    i = 0
    try:
        while max_frames <= 0 or i < max_frames:
            ret, frame = cap.read()
            if not ret or frame is None:
                print("No more frames.")
                break
            yield f"frame_{i:04d}.jpg", frame
            i += 1
    finally:
        cap.release()


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--source", default="sim", help="sim | image | folder | video | camera index | stream URL")
    parser.add_argument("--model", default="best.onnx", help="YOLO weights (best.onnx, best.pt, best.engine)")
    parser.add_argument("--conf", type=float, default=0.5, help="confidence threshold")
    parser.add_argument("--out", default="det_out", help="output folder")
    parser.add_argument("--frames", type=int, default=30, help="max frames for sim/video/camera (0 = no limit)")
    parser.add_argument("--device", default=None, help="'0' for GPU, 'cpu' for CPU (default: auto)")
    parser.add_argument("--show", action="store_true", help="show frames in a window (needs a display)")
    args = parser.parse_args()

    from ultralytics import YOLO
    model = YOLO(args.model, task="detect")
    os.makedirs(args.out, exist_ok=True)

    is_video = args.source != "sim" and not os.path.isdir(args.source) \
        and not args.source.lower().endswith(IMAGE_EXTS)
    writer = None
    total = 0
    n_frames = 0
    start = time.perf_counter()

    for name, frame in frame_source(args.source, args.frames):
        result = model.predict(frame, conf=args.conf, device=args.device, verbose=False)[0]
        detections = draw_detections(frame, result, model.names)
        n_frames += 1
        total += len(detections)
        print(f"{name}: {len(detections)} detection(s)")
        for x1, y1, x2, y2, cls, conf in detections:
            print(f"    box=({x1},{y1},{x2},{y2}) class={model.names.get(cls, cls)} conf={conf:.2f}")

        if is_video:
            if writer is None:
                fourcc = cv2.VideoWriter_fourcc(*"mp4v")
                writer = cv2.VideoWriter(os.path.join(args.out, "annotated.mp4"), fourcc, 20.0,
                                         (frame.shape[1], frame.shape[0]))
            writer.write(frame)
        else:
            cv2.imwrite(os.path.join(args.out, name), frame)

        if args.show:
            cv2.imshow("detections", frame)
            if cv2.waitKey(1) & 0xFF == ord("q"):
                break

    if writer is not None:
        writer.release()
    if args.show:
        cv2.destroyAllWindows()
    elapsed = time.perf_counter() - start
    print(f"Done: {n_frames} frame(s), {total} detection(s), {elapsed:.1f}s. Output in {args.out}/")


if __name__ == "__main__":
    main()
