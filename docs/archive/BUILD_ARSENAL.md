# Build Arsenal: Drone Perception Test Harness

Everything you need to start building today. Organized so you can fork, download, and run fast.

## What we are building (one line)

A test harness for drone perception AI. You feed it recorded UFDS footage, it runs detection models against that footage, logs every detection as a replayable event, and lets you diff two runs to see what changed. The pitch: "CI for drone perception models."

The riskiest piece is detection over stylized game footage, so we build that first.

---

## 1. Detection models (pick by path)

Two paths. Pick based on whether you want speed now or a clean license for funding later.

### Path A: fastest to a working demo
**YOLO-World** (open vocabulary, detect by text prompt, no training needed)
- Repo: https://github.com/AILab-CVC/YOLO-World
- License: GPL-3.0 (fine for the hackathon, NOT clean for a closed-source startup)
- Why: you type "tank, person, truck" and it detects them with zero training. Perfect for a 48h demo.

### Path B: license-clean for the fundable version
**D-FINE** (closed vocab, SOTA real-time, Apache 2.0)
- Repo: https://github.com/Peterande/D-FINE
- License: Apache 2.0 (safe to build a company on)

**Grounding DINO 1.6** (open vocab, Apache 2.0)
- Repo: https://github.com/IDEA-Research/GroundingDINO
- License: Apache 2.0
- Why: open vocab like YOLO-World but with a clean license.

**RF-DETR** (Roboflow, Apache 2.0)
- Repo: https://github.com/roboflow/rf-detr
- License: Apache 2.0

### Avoid for the company (fine for hackathon)
**Ultralytics YOLOv8/11** is AGPL-3.0. This is the license trap. AGPL forces you to open-source anything you build on it if you serve it over a network. Great for the demo, poison for a closed product. If you use it this weekend, plan to swap it later.

### Tracking (stabilize detections across frames)
- **ByteTrack** and **BoT-SORT**, both MIT licensed, both bundled inside the `supervision` library so you do not install them separately.

**My recommendation:** start the demo with YOLO-World for speed, keep D-FINE plus Grounding DINO in your back pocket for the clean rebuild if funding talks get serious. The architecture stays identical, you only swap the model call.

---

## 2. Datasets (to fine-tune if prompts alone fail)

You may not need these at all. Try open-vocab prompts on raw UFDS footage first. If detection is weak on the stylized game look, annotate ~100 frames and fine-tune. These are your sources, ranked for a 48h window.

1. **Military Assets Dataset** (Kaggle, 12 classes, already in YOLOv8 format)
   - https://www.kaggle.com/datasets/rawsi18/military-assets-dataset-12-classes-yolo8-format
   - Best first pick: zero conversion work, drops straight into a YOLO pipeline.

2. **Military Vehicle Recognition** (Roboflow Universe)
   - Search Roboflow Universe for "military vehicle"; one-click export to any format.

3. **VisDrone** (drone-perspective objects, the right camera angle)
   - https://github.com/VisDrone/VisDrone-Dataset
   - Why: matches the overhead/aerial viewpoint UFDS uses.

Restricted but worth noting if you pursue this seriously: Brave1 Dataroom (Ukraine defense), Enabled Intelligence / OCHI labeled footage. These need access requests, not realistic for the weekend.

---

## 3. Forkable starter repos (do not build from scratch)

**Fork this as your API base:**
- **Alex-Lekov/yolov8-fastapi** (MIT) https://github.com/Alex-Lekov/yolov8-fastapi
  - Already wires YOLO into FastAPI with image upload and JSON detection output. This is 60% of your backend done.

**Video + detection reference:**
- **bisalgt/video-streamer-with-object-detection** for the frame-by-frame loop pattern.

**Detection utilities (use this everywhere):**
- **roboflow/supervision** (MIT) https://github.com/roboflow/supervision
  - Drawing boxes, running ByteTrack/BoT-SORT, filtering detections, frame iteration. Saves you hundreds of lines.

---

## 4. Minimal 48h stack

| Layer | Tool | Why |
|---|---|---|
| Model | YOLO-World (or Grounding DINO) | text-prompt detection, no training |
| Detection utils | supervision | boxes, tracking, filtering |
| API | FastAPI (fork yolov8-fastapi) | upload footage, return events |
| UI | Gradio | fastest way to show two runs side by side |
| Event log | SQLite or flat JSON | every detection becomes a replayable row |
| Run diffing | FiftyOne (or a small custom diff) | the "what changed between runs" view that sells the CI story |
| Annotation (only if fine-tuning) | CVAT or Roboflow | label ~100 frames fast |
| Footage capture (only if live) | dxcam or mss | screen grab from UFDS |

**Coding tools:** Claude Code or Cursor for the build itself. Roboflow Inference if you want a hosted model instead of running weights locally.

---

## 5. Should you fork? Yes.

Fork `Alex-Lekov/yolov8-fastapi` for the API skeleton and pull in `supervision` for the detection logic. That combination gives you upload, inference, and structured output on day one. You write the parts that are actually novel: the event log, the run-diff, and the replay. Do not reimplement the boring plumbing.

---

## 6. The three things I need from you to set the build path

1. **Machine and GPU.** What OS are you on, and do you have an NVIDIA GPU available (local or cloud)? This decides whether we run models locally or lean on Roboflow Inference / a cloud GPU.
2. **UFDS access.** Do you own UFDS on Steam, or are we building around recorded gameplay / trailer footage? We want recorded footage anyway because it makes runs deterministic and replayable, but I need to know what we actually have.
3. **AI conductor API key.** For the "AI plugs in and tests" part, do you have an API key (Claude, OpenAI, etc.) we can use, or do we keep that piece mocked for the demo?

Answer those and I will scaffold the detection-over-footage core immediately.
