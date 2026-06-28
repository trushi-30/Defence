"""
ui.py - the demo screen.

Two delivery-drone configs, run side by side, with the landing points and
scatter rings drawn on the same downrange/crossrange plot, plus the structured
diff and the honesty (fidelity) floor. This is the "one config lands on the
pad, one lands short, and you can see exactly why" moment.

Calls the engine + store + diff directly (no HTTP), so there is nothing to
babysit during the demo.

    pip install gradio matplotlib numpy
    python ui.py
"""

import uuid
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import gradio as gr

from airdrop import simulate_airdrop
from store import save_events, get_run
from diff_runs import diff_runs

DB = "output/ui_runs.db"


def _config(release_alt, release_speed, payload_mass, drag_coeff,
            frontal_area, wind_x, wind_y, dropzone_x, seed):
    return dict(
        release_pos=[0.0, 0.0, float(release_alt)],
        release_vel=[float(release_speed), 0.0, 0.0],
        payload_mass=float(payload_mass),
        drag_coeff=float(drag_coeff),
        frontal_area=float(frontal_area),
        wind=[float(wind_x), float(wind_y), 0.0],
        drop_zone=[float(dropzone_x), 0.0],
        n_scatter=200,
        seed=int(seed),
    )


def _trajectory_xy(run):
    xs, ys = [], []
    for e in run["events"]:
        if e["kind"] == "state":
            xs.append(e["payload"]["x"])
            ys.append(e["payload"]["y"])
    return xs, ys


def _landing(run):
    m = run["metrics"]
    return m.get("landing_x"), m.get("landing_y")


def _plot(run_a, run_b, dropzone_x):
    fig, ax = plt.subplots(figsize=(8, 4.5))

    for run, color, name in [(run_a, "#2b8cbe", "A"), (run_b, "#e34a33", "B")]:
        xs, ys = _trajectory_xy(run)
        if xs:
            ax.plot(xs, ys, color=color, alpha=0.5, lw=1.5,
                    label=f"{name} trajectory")
        lx, ly = _landing(run)
        scatter = run["metrics"].get("scatter_radius_m")
        if lx is not None:
            ax.scatter([lx], [ly], color=color, s=60, zorder=5,
                       label=f"{name} landing")
            if scatter:
                ring = plt.Circle((lx, ly), scatter, color=color, fill=False,
                                  ls="--", lw=1.5, alpha=0.8)
                ax.add_patch(ring)

    ax.scatter([dropzone_x], [0], marker="x", color="black", s=120,
               zorder=6, label="drop zone")
    ax.axhline(0, color="#bbbbbb", lw=0.6)
    ax.set_xlabel("downrange (m)")
    ax.set_ylabel("crossrange (m)")
    ax.set_title("Landing points + scatter rings (dashed)")
    ax.legend(loc="upper left", fontsize=8)
    ax.set_aspect("equal", adjustable="datalim")
    fig.tight_layout()
    return fig


def _summary_md(run, name):
    m = run["metrics"]
    return (
        f"**Run {name}**  (`{run['run_id'][:8]}`)\n\n"
        f"- landing error: **{m.get('landing_error_m', '?')} m**\n"
        f"- scatter radius: **{m.get('scatter_radius_m', '?')} m**\n"
        f"- landing: ({m.get('landing_x', '?')}, {m.get('landing_y', '?')}) m\n"
        f"- fall time: {m.get('fall_time_s', '?')} s\n"
        f"- fidelity: {run['min_fidelity']} (reduced-order)\n"
    )


def _diff_md(d):
    lines = [f"### Diff\n", f"**{d['verdict']}**\n",
             f"_fidelity floor on every line: {d['fidelity_floor']}_\n",
             "\n| metric | A | B | delta |", "|---|---|---|---|"]
    for md in d["metric_deltas"]:
        lines.append(f"| {md['metric']} | {md['a']} | {md['b']} | {md['delta']} |")
    if d["landing_shift"]:
        s = d["landing_shift"]
        lines.append(f"\nLanding point moved **{s['shift_m']} m** "
                     f"(dx {s['dx']}, dy {s['dy']}).")
    return "\n".join(lines)


def run_both(alt_a, spd_a, mass_a, cd_a, area_a, wx_a, wy_a, dz_a, seed_a,
             alt_b, spd_b, mass_b, cd_b, area_b, wx_b, wy_b, dz_b, seed_b):
    a_id, b_id = f"A-{uuid.uuid4().hex[:6]}", f"B-{uuid.uuid4().hex[:6]}"
    cfg_a = _config(alt_a, spd_a, mass_a, cd_a, area_a, wx_a, wy_a, dz_a, seed_a)
    cfg_b = _config(alt_b, spd_b, mass_b, cd_b, area_b, wx_b, wy_b, dz_b, seed_b)

    save_events(simulate_airdrop(cfg_a, run_id=a_id), DB)
    save_events(simulate_airdrop(cfg_b, run_id=b_id), DB)

    run_a, run_b = get_run(a_id, DB), get_run(b_id, DB)
    d = diff_runs(a_id, b_id, DB)

    fig = _plot(run_a, run_b, float(dz_a))
    return (fig, _summary_md(run_a, "A"), _summary_md(run_b, "B"), _diff_md(d))


def _column(label, defaults):
    gr.Markdown(f"#### Config {label}")
    alt = gr.Number(value=defaults["alt"], label="release altitude (m)")
    spd = gr.Number(value=defaults["spd"], label="release speed (m/s)")
    mass = gr.Number(value=defaults["mass"], label="payload mass (kg)")
    cd = gr.Number(value=defaults["cd"], label="drag coeff Cd")
    area = gr.Number(value=defaults["area"], label="frontal area (m^2)")
    wx = gr.Number(value=defaults["wx"], label="wind x (m/s)")
    wy = gr.Number(value=defaults["wy"], label="wind y (m/s)")
    dz = gr.Number(value=defaults["dz"], label="drop zone downrange (m)")
    seed = gr.Number(value=defaults["seed"], label="seed")
    return [alt, spd, mass, cd, area, wx, wy, dz, seed]


# an ACCURATE config vs a POOR config, preloaded for the demo
# A: 3 kg parcel, fast clean release -> lands on the pad, error inside the scatter ring
# B: 9 kg load, draggier, slower release -> lands ~60 m short, pad outside the ring
GOOD = dict(alt=120, spd=42, mass=3.0, cd=0.30, area=0.02, wx=4, wy=2, dz=190, seed=7)
BAD = dict(alt=120, spd=30, mass=9.0, cd=0.90, area=0.06, wx=4, wy=2, dz=190, seed=7)

with gr.Blocks(title="Precision Airdrop Validation") as demo:
    gr.Markdown("# Will it land on the pad?  Precision airdrop validation\n"
                "Two configs, same drop zone. See the landing points, the scatter "
                "rings, and exactly why one lands on target and one lands short.")
    with gr.Row():
        with gr.Column():
            inputs_a = _column("A (baseline)", GOOD)
        with gr.Column():
            inputs_b = _column("B (changed design)", BAD)
    run_btn = gr.Button("Run both + diff", variant="primary")
    plot = gr.Plot(label="Landing map")
    with gr.Row():
        sum_a = gr.Markdown()
        sum_b = gr.Markdown()
    diff_out = gr.Markdown()

    run_btn.click(run_both, inputs=inputs_a + inputs_b,
                  outputs=[plot, sum_a, sum_b, diff_out])

if __name__ == "__main__":
    demo.launch()
