# Drone DTI resource manifest (agent-actionable)

A single reference for every external code resource and dataset the platform can
lean on, tagged with what it serves and how to treat its license. The companion
bootstrapper is `scripts/fork_and_setup.sh` (hardened to protect the pinned
numeric stack and the license guardrails).

## Guardrails (read first)

1. **QUARANTINE (GPL/AGPL):** clone into `external/` and run as separate
   processes or services only. Never import, vendor, or statically link into the
   product codebase.
2. **EMBED-OK (MIT/BSD/Apache/Zlib):** safe to `pip install` and import.
3. **LINK-CAUTION (LGPL/MPL):** weak copyleft, keep at arm's length.
4. **DATASET-TERMS:** per-dataset license, confirm before redistributing. MANUAL
   datasets sit behind a form and must be fetched by a human who accepts terms.
5. **YOUR-DATA:** your own bench measurements, the only clean path to fidelity 1.0.
6. **Pin discipline:** numpy 2.2.6 / scipy 1.15.3 / wisdem 4.0.5 are exact. The
   CCBlade rotor engine breaks on any other numpy/scipy. Anything that would move
   them goes in a separate venv.

Fidelity scale: 0.3 heuristic, 0.5 reduced-order closed form, 0.6 reduced-order
time-stepped, 0.8 validated mid-fidelity open engine, 1.0 hardware-calibrated.

## What this repo has already wired

- Precision layer installed AND wired (pin-safe): crepes backs `conformal.py`
  (intervals verified identical to the native rank, plus conformal predictive
  distributions); SALib backs `robustness.sobol_sensitivity` (global Sobol
  indices); Uncertainty Toolbox backs `calibrate.calibration_quality`
  (miscalibration area, sharpness). MAPIE is installed but not yet wired. All
  import-guarded so the core runs without them.
- UIUC propeller database fetched to `data/` and read by `src/uiuc.py`, which
  feeds the rotor calibration through the evidence ladder (`src/evidence.py`).
  Honest by default: mismatched blade geometry does not raise fidelity.
- The pin-risky heavy ML deps (pymc, botorch, gpytorch, drake) are deliberately
  NOT installed in the working venv; use `HEAVY=1` in a separate venv.

## A. Core engines

| Resource | Git URL | Engine / role | Fidelity | License | Guardrail |
|---|---|---|---|---|---|
| WISDEM (CCBlade) | https://github.com/WISDEM/WISDEM | Rotor BEMT (integrated) | 0.8 | Apache 2.0 | EMBED-OK, keep pins |
| MuJoCo | https://github.com/google-deepmind/mujoco | Contact/landing | 0.6 to 0.8 | Apache 2.0 | EMBED-OK |
| Project Chrono | https://github.com/projectchrono/chrono | Multibody + terramechanics | 0.6 to 0.8 | BSD-3 | EMBED-OK (conda) |
| PyNite | https://github.com/JWock82/PyNite | Frame FEA (arm sizing) | 0.5 structural | MIT | EMBED-OK |
| FEniCS/DOLFINx | https://github.com/FEniCS/dolfinx | Continuum FEA | 0.8 structural | LGPL-3 | LINK-CAUTION |
| Code_Aster | https://gitlab.com/codeaster/src | Solid mechanics FEA | 0.8 structural | GPL | QUARANTINE |
| CalculiX | https://github.com/Dhondtguido/CalculiX | FEA solve | 0.8 structural | GPL | QUARANTINE |
| PX4 (+SITL) | https://github.com/PX4/PX4-Autopilot | Perception/autonomy SITL | 0.6 to 0.8 | BSD-3 | EMBED-OK (sim process) |
| Gazebo (gz-sim) | https://github.com/gazebosim/gz-sim | 3D world + sensors | 0.6 perception | Apache 2.0 | EMBED-OK |
| ArduPilot (+SITL) | https://github.com/ArduPilot/ardupilot | Flight stack SITL | 0.6 | GPL-3 | QUARANTINE |
| CadQuery | https://github.com/CadQuery/cadquery | Parametric CAD, STEP | factory | Apache 2.0 | EMBED-OK |
| build123d | https://github.com/gumyr/build123d | Parametric CAD (alt) | factory | Apache 2.0 | EMBED-OK |
| OpenSCAD | https://github.com/openscad/openscad | Scripted CAD | reference | GPL-2 | QUARANTINE |
| MCP Python SDK | https://github.com/modelcontextprotocol/python-sdk | Serving layer | n/a | MIT | EMBED-OK |

## B. Validation, calibration, uncertainty (precision layer)

| Resource | Git URL | Role | License | Guardrail |
|---|---|---|---|---|
| MAPIE | https://github.com/scikit-learn-contrib/MAPIE | Conformal intervals (Layer E) | BSD-3 | EMBED-OK, do first |
| Uncertainty Toolbox | https://github.com/uncertainty-toolbox/uncertainty-toolbox | Calibration metrics | MIT | EMBED-OK |
| crepes | https://github.com/henrikbostrom/crepes | Conformal predictive distributions | BSD-3 | EMBED-OK |
| TorchCP | https://github.com/ml-stat-Sustech/TorchCP | Conformal for NN detectors | check | LINK-CAUTION |
| PyMC | https://github.com/pymc-devs/pymc | Bayesian calibration | Apache 2.0 | EMBED-OK (pin-risky) |
| Emukit | https://github.com/EmuKit/emukit | Active learning: next test | Apache 2.0 | EMBED-OK |
| UQpy | https://github.com/SURGroup/UQpy | UQ, reliability, Sobol | MIT | EMBED-OK |
| SALib | https://github.com/SALib/SALib | Sensitivity (Sobol, Morris) | MIT | EMBED-OK |
| SMT | https://github.com/SMTorg/smt | Engineering surrogates | BSD-3 | EMBED-OK |
| GPyTorch | https://github.com/cornellius-gp/gpytorch | Scalable GPs | MIT | EMBED-OK (pin-risky) |
| BoTorch | https://github.com/pytorch/botorch | Bayesian optimization | MIT | EMBED-OK (pin-risky) |

## C. Flight-log and aero tooling

| Resource | Git URL | Role | License | Guardrail |
|---|---|---|---|---|
| pyulog | https://github.com/PX4/pyulog | Parse PX4 .ulg logs | BSD-3 | EMBED-OK |
| pymavlink | https://github.com/ArduPilot/pymavlink | Parse ArduPilot .bin | LGPL-3 | LINK-CAUTION |
| RotorPy | https://github.com/spencerfolk/rotorpy | Multirotor dynamics | MIT | EMBED-OK |
| AeroSandbox | https://github.com/peterdsharpe/AeroSandbox | Differentiable design | MIT | EMBED-OK |
| NeuralFoil | https://github.com/peterdsharpe/NeuralFoil | Airfoil polars | MIT | EMBED-OK |
| gym-pybullet-drones | https://github.com/utiasDSL/gym-pybullet-drones | Contact wiring reference | MIT | EMBED-OK |
| PyBullet | https://github.com/bulletphysics/bullet3 | Contact alternative | Zlib | EMBED-OK |
| Drake | https://github.com/RobotLocomotion/drake | Rigorous multibody contact | BSD-3 | EMBED-OK (pin-risky) |
| segmentation-models-pytorch | https://github.com/qubvel-org/segmentation_models.pytorch | Landing-zone segmentation | MIT | EMBED-OK |
| YOLO (Ultralytics) | https://github.com/ultralytics/ultralytics | Pad/marker detection | AGPL-3 | DECIDE: buy or swap |
| frame3dd | https://github.com/pslack/frame3dd | Frame solver | GPL | QUARANTINE |
| anastruct | https://github.com/ritchie46/anaStruct | 2D frame checks | GPL | QUARANTINE |

## D. Datasets (download, do not clone blindly)

| Dataset | URL | Calibrates | Fetch | License |
|---|---|---|---|---|
| UIUC Propeller DB | https://m-selig.ae.illinois.edu/props/download/UIUC-propDB.zip | Rotor thrust/torque vs RPM | AUTO (done) | DATASET-TERMS |
| NeuroBEM (UZH) | https://rpg.ifi.uzh.ch/NeuroBEM.html | Rotor + flight dynamics | MANUAL | DATASET-TERMS |
| UIUC Airfoil DB | https://m-selig.ae.illinois.edu/ads/coord_database.html | Airfoil sections | AUTO | DATASET-TERMS |
| APC prop geometry | https://www.apcprop.com/technical-information/file-downloads/ | Prop cross-reference | AUTO | DATASET-TERMS |
| UZH-FPV | https://rpg.ifi.uzh.ch/uzh-fpv.html | Perception / state est. | MANUAL | DATASET-TERMS |
| EuRoC MAV | https://projects.asl.ethz.ch/datasets/doku.php?id=kmavvisualinertialdatasets | Visual-inertial | MANUAL | DATASET-TERMS |
| Blackbird (MIT) | https://github.com/mit-aera/Blackbird-Dataset | Flight perception + dynamics | AUTO | DATASET-TERMS |
| NASA PCoE Battery | https://www.nasa.gov/intelligent-systems-division/discovery-and-systems-health/pcoe/pcoe-data-set-repository/ | Endurance | MANUAL | DATASET-TERMS |
| CALCE Battery | https://calce.umd.edu/battery-data | Endurance degradation | MANUAL | DATASET-TERMS |
| Oxford Battery | https://ora.ox.ac.uk/objects/uuid:03ba4b01-cfed-46d3-9b1a-7d4a7bdf6fac | Endurance aging | MANUAL | DATASET-TERMS |
| PX4 Flight Review | https://review.px4.io | Flight + perception | API | DATASET-TERMS |
| NASA NTRS | https://ntrs.nasa.gov/ | Multicopter test reports | MANUAL | US Gov / open |
| Your bench data | https://www.tytorobotics.com/ | The only path to 1.0 | GENERATE | YOUR-DATA |

## E. Materials and standards

| Resource | URL | Role | License |
|---|---|---|---|
| NCAMP | https://www.niar.wichita.edu/ncamp | Composite allowables | DATASET-TERMS (free) |
| CMH-17 Vol 2 | https://www.cmh17.org/ | Composite datasets | DATASET-TERMS (registered) |
| ASTM F2910 | https://www.astm.org/f2910-24.html | sUAS airworthiness bar | Purchase |
| ASTM F3478-20 | https://www.astm.org/f3478-20.html | Durability flight-demo | Purchase |

## F. Reference papers (model these effects, do not clone)

- NeuroBEM: https://arxiv.org/abs/2106.08015
- Quadrotor System ID with Motor Delays: https://arxiv.org/abs/2404.07837
- PX4 SITL vs Real: https://doi.org/10.3390/s26103188
- Digital Twin BLDC Motor-Prop: https://arxiv.org/abs/2312.09981
- GaPT (GP quadrotor dynamics): https://arxiv.org/abs/2303.08181
- Drone strike impact force: https://link.springer.com/article/10.1007/s13272-021-00552-4
- Agilicious open-hardware quadrotor: https://arxiv.org/abs/2307.06100

## G. Recommended order

1. Precision layer (MAPIE, Uncertainty Toolbox, SALib): done, pin-safe.
2. Calibration loop (PyMC + Emukit + pyulog): heavy, separate venv.
3. Matched datasets: UIUC propeller DB (done), then NeuroBEM (manual).
4. Engines in fidelity order: MuJoCo contact 0.6, PyNite structural 0.5, then PX4 + Gazebo.
5. Quarantine all GPL/AGPL in `external/` as services. Decide YOLO separately.
6. Your own bench data is the only route to 1.0; everything public tops out at 0.8.
