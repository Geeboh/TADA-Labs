"""Interactive comparisons drawn entirely from a discovery's recorded measurements."""
from html import escape
import json

from . import methods, science


def _cost(name, left, right):
    if type(left) is not int or type(right) is not int or min(left, right) < 0:
        raise ValueError("expected measured byte counts")
    change = right - left
    delta = "Same size" if not change else f"{abs(change):,} B " + ("more" if change > 0 else "less")
    return dict(name=name, left=f"{left:,} B", right=f"{right:,} B", delta=delta, values=[left, right])


def _case(label, left, right, note, *costs):
    return dict(label=label, left=left, right=right, note=note, costs=list(costs))


def _edits(lab, rows):
    indexed = {r["outliers"]: r for r in rows}
    original = indexed[0]
    if len(rows) == 2:
        cases = []
        for k in (0, 1):
            r = indexed[k]
            label = "Flip the last high bit" if k else "Leave the input unchanged"
            bits = r["bits_per_strip"][-1]
            unit = "bit" if bits == 1 else "bits"
            note = (f"The last strip needs {bits} {unit} per residual. One high-bit edit "
                    f"changes the predicted frame from {original['bytes']} B to {indexed[1]['bytes']} B.")
            cases.append(_case(label, "Raw frame", "Predicted frame", note,
                               _cost("Complete frame", r["raw"], r["bytes"])))
        return "Change one bit", cases, 1, False
    n = original["width"]
    aligned = lab.startswith("INV-")
    cases = []
    points = sorted((k, r["bytes"]) for k, r in indexed.items())
    if any(type(k) is not int or k < 0 for k, _ in points):
        raise ValueError("expected measured edit counts")
    baseline = original["bytes"]
    for k, current in points:
        left = 0 if aligned or k-1 not in indexed else k-1
        prior = indexed[left]["bytes"]
        note = f"Edit {k} completes a row." if k % n == 0 else f"Edit {k} leaves a partial row."
        if not k:
            note = "This is the unedited frame. Use it as the reference size."
        elif aligned or left != k-1:
            note += (" The frame returns to its original size." if current == baseline
                     else f" The original frame used {baseline} B.")
        elif current < prior:
            note += " Changing one more sample reduces the packet size."
        else:
            note += " This extra edit leaves the packet unchanged." if prior == current else " The packet grows."
        prior_label = "Unedited" if not left else f"{left} edit" + ("" if left == 1 else "s")
        next_label = f"{k} edit" + ("" if k == 1 else "s")
        cases.append(_case(f"{next_label} · {current} B", prior_label, next_label, note,
                           _cost("Complete frame", prior, current)))
    if aligned:
        start = max((i for i, (k, _) in enumerate(points) if k and not k % n),
                    key=lambda i: points[i][1] - baseline)
    else:
        start = max((i for i, (k, _) in enumerate(points) if k-1 in indexed),
                    key=lambda i: points[i-1][1] - points[i][1])
    return "Complete a row" if aligned else "Change one more sample", cases, start, points


def _chart(points, start, aligned):
    """Use actual edit counts for spacing. Leave gaps between untested counts."""
    low, high = min(v for _, v in points), max(v for _, v in points)
    flat = high == low
    if flat:
        low, high = low - 1, high + 1
    limit = points[-1][0]
    lines, dots = [], []
    for i, (k, size) in enumerate(points):
        x = 100 * k / limit
        y = 100 * (high - size) / max(1, high - low)
        join = i and points[i-1][0] == k-1
        lines.append(f'{"L" if join else "M"}{x:.3f},{y:.3f}')
        dots.append(f'<span class="pg-point{" pg-best" if i == start else ""}" '
                    f'style="left:{x:.3f}%;top:{y:.3f}%"></span>')
    if flat:
        legend = f"Unchanged · {points[0][1]:,} B"
    elif aligned:
        legend = "Row boundary" if points[start][1] <= points[0][1] else "Largest row penalty"
    else:
        legend = "Largest drop" if start and points[start][1] < points[start-1][1] else "Selected step"
    ticks = "".join(f'<span style="left:{100*k/limit:.3f}%">{k}</span>'
                    for k in range(0, limit+1, max(1, limit//4)))
    gaps = " Gaps mark untested counts." if len(points) < limit + 1 else ""
    return f"""<div class="pg-chart">
<div class="pg-label"><small>Frame size (bytes)</small><small class="pg-key">◆ {legend}</small></div>
<div class="pg-plot" aria-hidden="true">
<span class="pg-top">{high}</span><span class="pg-bottom">{low}</span>
<svg viewBox="0 0 100 100" preserveAspectRatio="none">
<path d="{' '.join(lines)}" stroke="#85ebc4" fill="none" stroke-width="2" vector-effect="non-scaling-stroke"/>
</svg>{"".join(dots)}<span class="pg-tip"></span>
<div class="pg-axis">{ticks}</div>
</div><small>Edited samples · Tap, hover or use arrow keys.{gaps}</small></div>"""


def _comparisons(result):
    lab, rows = result["lab"], result.get("measurements")
    if lab == methods.LAB and rows:
        cases = []
        for candidate in rows:
            check = candidate["validation"]
            label = " ".join(candidate["program"])
            for r in check["measurements"]:
                cases.append(_case(label + " · " + r["label"], "Identity", "Candidate", check["reason"],
                                   _cost("Validation frame", r["raw"], r["bytes"])))
        if cases:
            return "Check each predictor", cases, 0, False
    if rows and lab.removeprefix("INV-") in science.LABS:
        if result["case"] <= methods.OFFSET:
            return _edits(lab, rows)
        cases = []
        for r in rows:
            size, control = min((r["raw"], "Identity"), (r["left"], "Left"), (r["up"], "Above"))
            cases.append(_case(r["label"], control, "New predictor",
                               f"The smallest control is {control.lower()}. Identity used {r['raw']} B, "
                               f"left used {r['left']} B and above used {r['up']} B.",
                               _cost("Complete frame", size, r["bytes"])))
        if result.get("stress"):
            for case, row in zip(cases, result["stress"], strict=True):
                cost = _cost("Edit the same number of sites", row["control"], row["intervention"])
                cost.update(labels=["Suffix", "Ranked"])
                case["costs"].append(cost)
        return "Test the predictor", cases, 0, False
    # Older reviewed editions retain measured examples, without full vectors.
    return "Compare the evidence", [
        _case(c["label"], "Reference", "Comparison", c["interpretation"],
              dict(name="Recorded result", left=c["before"], right=c["after"], delta="", values=[]))
        for c in result["cases"]], 0, False


def _cost_html(cost, case, maximum):
    rows = []
    for index, key in enumerate(("left", "right")):
        values = cost["values"]
        meter = (f'<meter aria-hidden="true" min="0" max="{maximum}" value="{values[index]}"></meter>'
                 if values else "<span></span>")
        rows.append(f'<div class="pg-value"><span>{escape(cost["labels"][index] if "labels" in cost else case[key])}</span>{meter}'
                    f'<strong>{escape(cost[key])}</strong></div>')
    return (f'<div class="pg-cost"><div class="pg-label"><b>{escape(cost["name"])}</b>'
            f'<output>{escape(cost["delta"])}</output></div>{"".join(rows)}</div>')


def panel(record):
    """The initial comparison remains readable without JavaScript."""
    result = {"lab": record.get("lab", ""), "case": record.get("case"), **record["result"]}
    title, cases, start, sweep = _comparisons(result)
    if not cases:
        raise ValueError("no recorded comparisons")
    current = cases[start]
    chart = controls = ""
    if len(cases) > 1:
        if sweep:
            chart = _chart(sweep, start, result["lab"].startswith("INV-"))
            picker = (f'<input type="range" min="0" max="{len(cases)-1}" step="1" value="{start}" '
                      f'aria-label="Step through measured edits" aria-valuetext="{escape(current["label"])}">'
                      '<button type="button" data-next>Try another case</button>'
                      '<button type="button" data-home>Reset</button>')
        else:
            picker = "".join(f'<button type="button" aria-pressed="{str(i == start).lower()}">'
                             f'{escape(c["label"])}</button>' for i, c in enumerate(cases))
        encoded = escape(json.dumps(cases, ensure_ascii=False, allow_nan=False))
        controls = (f'<div class="pg-controls" hidden role="group" aria-label="Try another case" '
                    f'data-cases="{encoded}">{picker}</div>')
    # Keep the same zero baseline and range while switching cases.
    maximum = max([1] + [v for c in cases for cost in c["costs"] for v in cost["values"]])
    bars = "".join(_cost_html(cost, current, maximum) for cost in current["costs"])
    return f"""<section class="play pg" data-comparison="{start}">
<div class="tag">Try it · {escape(title)}</div>{chart}{controls}
<div aria-live="polite" aria-atomic="true">
<span class="pg-current">{escape(current["label"])}</span>
<div class="pg-bars">{bars}</div><p class="pg-note">{escape(current["note"])}</p>
</div></section>"""


CSS = """
.pg{margin:20px 0;overflow-wrap:anywhere}
.pg-controls,.pg-label{display:flex;flex-wrap:wrap;gap:10px;align-items:flex-end}
.pg-controls label{flex:1 1 205px;min-width:0}
.pg-controls button{margin:0;color:inherit}
.pg-controls button:hover,.pg-controls button[aria-pressed=true]{color:var(--ink)}
.pg-controls input[type=range]{width:100%;margin:6px 0 0}
.pg-plot{position:relative;height:154px;margin:20px 14px 35px 52px;cursor:crosshair;touch-action:pan-y;border-block:1px dashed #638982}
.pg-plot svg{width:100%;height:100%;display:block}
.pg-plot span{white-space:nowrap;font:13px var(--mono);color:#c1d9d1}
.pg-top,.pg-bottom{position:absolute;right:calc(100% + 12px);transform:translateY(-50%);top:0}
.pg-bottom{top:100%}
.pg-axis{position:absolute;top:calc(100% + 12px);width:100%}
.pg-axis span{position:absolute;transform:translateX(-50%)}
.pg-chart small{font:12px/1.5 var(--mono);letter-spacing:normal;text-transform:none}
.pg-chart .pg-key{color:#ffd38d}
.pg-point{position:absolute;background:#85ebc4;border-radius:50%;width:6px;height:6px;transform:translate(-50%,-50%)}
.pg-best{background:#ffd38d;width:10px;height:10px;border-radius:0;transform:translate(-50%,-50%) rotate(45deg)}
.pg-point.active{outline:2px solid white;outline-offset:4px;z-index:1}
.pg-plot .pg-tip{position:absolute;z-index:2;padding:4px 8px;background:#fffefa;color:#123b3c;border-radius:6px;pointer-events:none;white-space:nowrap;transform:translate(-50%,15px)}
.pg-tip:empty{display:none}
.pg-plot .pg-tip.above{transform:translate(-50%,calc(-100% - 15px))}
.pg-controls[hidden],.pg-current[hidden]{display:none}
.pg-current{display:block;margin-top:12px;font:600 14px var(--mono);color:#bde9d8}
.pg-bars{display:grid;grid-template-columns:repeat(auto-fit,minmax(min(100%,305px),1fr));gap:18px;margin:16px 0 0}
.pg-cost{padding:12px 0 0;border-top:1px solid #557876}
.pg-label{align-items:center;justify-content:space-between;margin-bottom:9px}
.pg-label output,.pg-value strong{font:600 15px var(--mono)}
.pg-value{display:grid;grid-template-columns:minmax(75px,30%) 1fr minmax(55px,auto);align-items:center;gap:9px;font-size:14px;margin-top:6px}
.pg-value strong{text-align:right}
.pg-value meter{appearance:none;width:100%;height:12px;background:#345f5e;border:0;border-radius:3px;overflow:hidden;min-width:0}
.pg-value meter::-webkit-meter-bar{background:#345f5e;border:0;height:100%}
.pg-value meter::-webkit-meter-optimum-value{background:#bbd0cd}
.pg-value:last-child meter::-webkit-meter-optimum-value{background:#85ebc4}
.pg-value meter::-moz-meter-bar{background:#bbd0cd}
.pg-value:last-child meter::-moz-meter-bar{background:#85ebc4}
.pg .pg-note{margin:15px 0 0}
@media(max-width:620px){.pg-controls label{flex-basis:100%}.pg-controls button{font-size:13px}}
"""

SCRIPT = """
for (const panel of document.querySelectorAll("[data-comparison]")) {
  const controls = panel.querySelector(".pg-controls");
  if (!controls) continue;
  const picker = controls.querySelector("input[type=range]");
  const buttons = controls.querySelectorAll("button[aria-pressed]");
  const plot = panel.querySelector(".pg-plot");
  const current = panel.querySelector(".pg-current");
  const cases = JSON.parse(controls.dataset.cases);
  const dots = panel.querySelectorAll(".pg-point");
  let position;
  function choose(index) {
    if (index === position) return;
    position = index;
    const selected = cases[index];
    if (plot) {
      dots.forEach((dot,i) => dot.classList.toggle("active", i === index));
      const tip = plot.querySelector(".pg-tip"), dot = dots[index];
      tip.textContent = selected.label;
      tip.style.left = "clamp(72px," + dot.style.left + ",100% - 72px)";
      tip.style.top = dot.style.top;
      tip.classList.toggle("above", parseFloat(dot.style.top) > 50);
      picker.value = index;
      picker.setAttribute("aria-valuetext",selected.label);
    } else {
      buttons.forEach((button,i) => button.setAttribute("aria-pressed", i === index));
    }
    panel.querySelector(".pg-note").textContent = selected.note;
    panel.querySelectorAll(".pg-cost").forEach((block,i)=>{
      const cost = selected.costs[i];
      block.querySelector("output").textContent = cost.delta;
      block.querySelectorAll(".pg-value").forEach((row,j)=>{
        const key = j === 0 ? "left" : "right";
        row.querySelector("span").textContent = cost.labels ? cost.labels[j] : selected[key];
        row.querySelector("strong").textContent = cost[key];
        const bar = row.querySelector("meter");
        if (bar) {
          bar.value = cost.values[j];
        }
      });
    });
  }
  if (picker) picker.oninput = () => choose(picker.valueAsNumber);
  buttons.forEach((button,i) => button.onclick = () => choose(i));
  if (plot) {
    const positions = Array.from(dots, dot => parseFloat(dot.style.left));
    plot.onpointermove = plot.onpointerdown = event => {
      const rect = plot.getBoundingClientRect();
      const x = 100 * (event.clientX - rect.left) / rect.width;
      const nearest = positions.reduce((best, v, i) =>
        Math.abs(v-x) < Math.abs(positions[best]-x) ? i : best, 0);
      choose(nearest);
      if (event.type === "pointerdown") picker.focus({preventScroll:true});
    };
    controls.querySelector("[data-next]").onclick = () => choose((position+1)%cases.length);
    controls.querySelector("[data-home]").onclick = () => choose(Number(panel.dataset.comparison));
  }
  current.hidden = true;
  controls.hidden = false;
  choose(Number(panel.dataset.comparison));
}
"""
