#!/usr/bin/env python3
"""Write bioage.html and bioage.json: biological age and predicted longevity
from each blood draw, by model.  The models and the method are in bioage.py."""
import json
import math
from datetime import date
from html import escape
from pathlib import Path

import yaml

import bioage
import shell
from fitness_sources import OTHER_FILE

HERE = Path(__file__).parent
NAMES = {"gam": "GAM Cox (NHANES III)", "linear": "Linear Cox (NHANES III)",
         "phenoage": "PhenoAge (Levine 2018)", "bortz": "Bortz Blood Age (partial)"}
COLORS = {"gam": "var(--blue)", "linear": "var(--teal)", "phenoage": "var(--orange)", "bortz": "var(--pink)"}
UNITS = {"albumin_gL": ("Albumin", "g/dL", 0.1), "creat_umol": ("Creatinine", "mg/dL", 1 / 88.4),
         "glucose_mmol": ("Glucose", "mg/dL", 1 / 0.0555), "lncrp": ("hsCRP", "mg/L", None),
         "lymph": ("Lymphocytes", "%", 1), "mcv": ("MCV", "fL", 1), "rdw": ("RDW", "%", 1),
         "alp": ("Alkaline phosphatase", "U/L", 1), "wbc": ("WBC", "K/uL", 1)}


def shown(k: str, v: float) -> float:
    return math.exp(v) * 10 if k == "lncrp" else v * UNITS[k][2]


def rng(m: dict, k: str, nd: int = 1, pct: bool = False) -> str:
    f = (lambda v: f"{v:.{nd}%}") if pct else (lambda v: f"{v:.{nd}f}")
    ci = m.get("ci", {}).get(k)
    return f(m[k]) + (f' <span class="dim">({f(ci[0])} to {f(ci[1])})</span>' if ci else "")


def survival(age: float, hr: float, ages: range) -> list[float]:
    s, out = 1.0, []
    for x in ages:
        out.append(round(s, 4))
        s *= (1 - bioage.qx(x)) ** hr
    return out


def build() -> tuple[str, dict]:
    res = bioage.score_all()
    rows = res["rows"]
    full = [r for r in rows if "gam" in r["models"]]
    last, prev = full[-1], full[-2]
    gam = res["models"]["gam"]
    age = last["age"]
    avg = res["average"]

    # Latest draw, every model
    table = "".join(
        f'<tr><td>{escape(NAMES[k])}</td><td>{rng(m, "bio_age")}</td><td>{rng(m, "hr", 2)}</td>'
        f'<td>{rng(m, "death_age")}</td><td>{rng(m, "p90", 0, True)}</td><td>{rng(m, "p100", 1, True)}</td></tr>'
        for k, m in last["models"].items())
    table += (f'<tr><td>Average US man, same age</td><td>{age:.1f}</td><td>1.00</td><td>{avg["death_age"]:.1f}</td>'
              f'<td>{avg["p90"]:.0%}</td><td>{avg["p100"]:.1%}</td></tr>')

    # Fitness on top of the GAM (Mandsager 2018)
    vo2 = sorted(yaml.safe_load(Path(OTHER_FILE).read_text())["vo2max"], key=lambda e: e["date"])[-1]
    vo2_val = vo2.get("value_15s", vo2["value"])
    group = bioage.fitness_group(vo2_val, age)
    cuts = [c for a, c in bioage.MANDSAGER_MEN if a <= age][-1]
    fit = {g: bioage.score_fitness(last["features"], gam, g) for g in dict.fromkeys([group, "high", "above average"])}
    fit_table = (f'<tr><td>GAM, blood only</td><td>1.00</td><td>{rng(last["models"]["gam"], "hr", 2)}</td>'
                 f'<td>{rng(last["models"]["gam"], "bio_age")}</td><td>{rng(last["models"]["gam"], "death_age")}</td>'
                 f'<td>{rng(last["models"]["gam"], "p90", 0, True)}</td><td>{rng(last["models"]["gam"], "p100", 1, True)}</td></tr>')
    fit_table += "".join(
        f'<tr><td>GAM with fitness: {g}{" (mine)" if g == group else ""}</td><td>{bioage.fitness_hr(g):.2f}</td>'
        f'<td>{rng(m, "hr", 2)}</td><td>{rng(m, "bio_age")}</td><td>{rng(m, "death_age")}</td>'
        f'<td>{rng(m, "p90", 0, True)}</td><td>{rng(m, "p100", 1, True)}</td></tr>' for g, m in fit.items())
    low_vs = bioage.MANDSAGER_LOW_VS

    # What each input does in the GAM, against the median man in the training data
    slope = gam["peer"][1] + 2 * gam["peer"][2] * age        # log hazard per year of age
    med = res["models"]["median_men"]

    def effect(k: str, v: float) -> float:
        t = gam["terms"][k]
        return bioage.interp(t["x"], t["fit"], v) - bioage.interp(t["x"], t["fit"], med[k])

    marker_rows = ""
    for k, (label, unit, _) in UNITS.items():
        e, e0 = effect(k, last["features"][k]), effect(k, prev["features"][k])
        marker_rows += (
            f'<tr><td>{label}</td><td>{shown(k, last["features"][k]):.3g} {unit}</td>'
            f'<td>{shown(k, med[k]):.3g}</td><td>{math.exp(e):.2f}</td><td>{e / slope:+.1f}</td>'
            f'<td>{shown(k, prev["features"][k]):.3g}</td><td>{e0 / slope:+.1f}</td></tr>')

    # The latest draw with the inflammation inputs put back to the draw before
    what_if = dict(last["features"])
    for k in ("lncrp", "wbc", "lymph"):
        what_if[k] = prev["features"][k]
    wi = bioage.score_gam(what_if, gam)

    # History
    dates = [r["date"] for r in rows]
    series = [{"name": NAMES[k], "color": COLORS[k], "dots": True,
               "values": [round(r["models"][k]["bio_age"], 2) if k in r["models"] else None for r in rows]}
              for k in NAMES if any(k in r["models"] for r in rows)]
    series.append({"name": "Age", "color": "var(--gray)", "dashed": True,
                   "values": [round(r["age"], 2) for r in rows]})
    hist = "".join(
        f'<tr><td>{r["date"]}</td><td>{escape(r["source"])}</td><td>{r["age"]:.1f}</td>'
        + "".join(f'<td>{rng(r["models"][k], "bio_age") if k in r["models"] else ""}</td>' for k in NAMES)
        + f'<td>{rng(r["models"]["gam"], "death_age") if "gam" in r["models"] else ""}</td></tr>'
        for r in reversed(rows))

    g = last["models"]["gam"]
    ages = range(int(age), 106)
    surv = {"x": [str(a) for a in ages], "series": [
        {"name": "Average US man", "color": "var(--gray)", "values": survival(age, 1, ages)},
        {"name": "GAM", "color": COLORS["gam"], "values": survival(age, g["hr"], ages)},
        {"name": "GAM, 95% interval", "color": COLORS["gam"], "dashed": True, "values": survival(age, g["ci"]["hr"][0], ages)},
        {"name": "GAM, 95% interval", "color": COLORS["gam"], "dashed": True, "values": survival(age, g["ci"]["hr"][1], ages)},
        {"name": "PhenoAge", "color": COLORS["phenoage"], "values": survival(age, last["models"]["phenoage"]["hr"], ages)},
    ]}

    kpis = "".join(
        f'<div class="kpi-card"><div class="kpi-label">{escape(NAMES[k])}</div>'
        f'<div class="kpi-value">{m["bio_age"]:.1f}</div>'
        f'<div class="kpi-sub">{m["bio_age"] - age:+.1f} years vs age {age:.1f}; death at {m["death_age"]:.0f}</div></div>'
        for k, m in last["models"].items())
    bortz_rows = [r for r in rows if "bortz" in r["models"]]
    bortz_note = (f'Bortz Blood Age needs cystatin C, which no draw has. It is scored for {bortz_rows[-1]["date"]} with '
                  f'cystatin C and any other missing input at the population mean.'
                  if bortz_rows else "Bortz Blood Age needs cystatin C and GGT, which no draw has.")
    generated = date.today().isoformat()
    payload = json.dumps({"dates": dates, "series": series, "surv": surv})
    edf = ", ".join(f"{UNITS[k][0]} {v:g}" for k, v in gam["edf"].items() if k in UNITS and v > 2)
    html = shell.head("Andy — Biological age", generated, PAGE_CSS) + f"""<body>

{shell.sidebar("bioage.html")}
<div class="main">
  <div class="topbar"><div>
    <h1>Biological age</h1>
    <div class="subtitle">From the {last["date"]} draw ({escape(last["source"])}), age {age:.1f}. Generated {generated}.</div>
  </div></div>
  <div class="content">
    <div class="kpi-strip">{kpis}</div>

    <h2 class="section-heading">Latest draw, by model</h2>
    <div class="table-wrap"><table><thead><tr><th>Model</th><th>Biological age</th><th>Hazard ratio vs same-age men</th>
      <th>Expected age at death</th><th>Reach 90</th><th>Reach 100</th></tr></thead><tbody>{table}</tbody></table></div>
    <div class="note">Ranges in brackets are 95% intervals from the model's own parameter uncertainty. They leave out
      how much the blood values move from draw to draw, which the history below shows is larger. {bortz_note}</div>

    <h2 class="section-heading">With fitness</h2>
    <div class="table-wrap"><table><thead><tr><th></th><th>Fitness hazard ratio vs average</th><th>Combined hazard ratio</th>
      <th>Biological age</th><th>Expected age at death</th><th>Reach 90</th><th>Reach 100</th></tr></thead>
      <tbody>{fit_table}</tbody></table></div>
    <div class="note">None of the models above has a fitness input. This multiplies the GAM's hazard ratio by one for
      treadmill fitness from <a href="https://doi.org/10.1001/jamanetworkopen.2018.3605">Mandsager et al. 2018</a>
      (122,007 patients, 13,637 deaths). My last lab VO2max was {vo2_val} ml/kg/min ({vo2["date"][:4]}), which is
      {vo2_val / bioage.MET:.1f} METs. For men aged {int(age // 10 * 10)} to {int(age // 10 * 10 + 9)} the paper's groups
      start at {cuts[0]} (below average), {cuts[1]} (above average), {cuts[2]} (high) and {cuts[3]} METs (elite), so
      that is "{group}". Against the low group the paper's adjusted hazard ratios are {1 / low_vs["below average"][0]:.2f},
      {1 / low_vs["above average"][0]:.2f}, {1 / low_vs["high"][0]:.2f} and {1 / low_vs["elite"][0]:.2f}; the column here
      is against the average patient instead.
      <br>Reasons to read these as an upper bound: (1) the two hazard ratios are multiplied as if fitness and blood
      markers were independent, and the paper did not adjust for any blood marker, so some of the fitness effect is
      already in the blood score; (2) under age 50 the paper found no difference between elite and high (hazard ratio
      0.88, 0.44 to 1.73), which is why the high row is shown; (3) the paper's METs are estimated from treadmill speed
      and grade, which reads higher than measured oxygen uptake; (4) the patients were referred for a stress test, so
      the average patient is not the average man; (5) the test is from {vo2["date"][:4]}.</div>

    <h2 class="section-heading">Survival from age {age:.0f}</h2>
    <div class="chart-area" id="surv"></div><div id="surv-legend"></div>
    <div class="note">US male life table (CDC, 2019) with every year's death rate multiplied by the model's hazard ratio,
      held constant for life.</div>

    <h2 class="section-heading">Every draw</h2>
    <div class="chart-area" id="hist"></div><div id="hist-legend"></div>
    <div class="table-wrap"><table><thead><tr><th>Draw</th><th>Source</th><th>Age</th>
      {"".join(f"<th>{escape(NAMES[k])}</th>" for k in NAMES)}<th>GAM: age at death</th></tr></thead><tbody>{hist}</tbody></table></div>
    <div class="note">Only draws with all nine inputs are scored: albumin, creatinine, glucose, hsCRP, lymphocyte %, MCV,
      RDW, alkaline phosphatase and WBC.</div>

    <h2 class="section-heading">What moves it (GAM)</h2>
    <div class="table-wrap"><table><thead><tr><th>Input</th><th>{last["date"]}</th><th>Median man</th>
      <th>Hazard ratio vs median</th><th>Years</th><th>{prev["date"]}</th><th>Years</th></tr></thead>
      <tbody>{marker_rows}</tbody></table></div>
    <div class="note">Years is the input's effect on the hazard, expressed as years of age at {age:.0f}. Negative is younger.
      The median man is the median of men aged 20 to 84 in NHANES III, not of men my age.
      With hsCRP, WBC and lymphocyte % from {prev["date"]} and everything else from {last["date"]}, the GAM gives
      {wi["bio_age"]:.1f} ({wi["ci"]["bio_age"][0]:.1f} to {wi["ci"]["bio_age"][1]:.1f}) and death at {wi["death_age"]:.1f}.
      The notes on the {last["date"]} draw flag those three as likely transient.</div>

    <h2 class="section-heading">How this is worked out</h2>
    <div class="note methods">
      <p><b>GAM Cox</b>: a Cox proportional hazards model with a smooth curve for each of the nine blood markers and
      age, plus sex, fit on {res["models"]["n"]:,} NHANES III adults ({res["models"]["deaths"]:,} deaths). C-index
      {gam["c_index"]:.3f}. Clearly non-linear inputs: {edf}.</p>
      <p><b>Linear Cox</b>: the same data and inputs with one coefficient each. This is the PhenoAge form, refit so that
      it has an interval. C-index {res["models"]["linear"]["c_index"]:.3f}.</p>
      <p><b>PhenoAge</b>: Levine et al. 2018 with the published coefficients. No interval, because the paper does not
      give the coefficient covariance.</p>
      <p><b>Biological age</b> for the two refit models is the age at which the average man in the training data has
      the same hazard. <b>Hazard ratio</b> is against men of the same age in the training data, who were measured in
      1988-94. For PhenoAge and Bortz it is the model's own conversion from years to hazard.</p>
      <p><b>Expected age at death</b> applies the hazard ratio to the 2019 US male period life table for every
      remaining year. That assumes the ratio measured today lasts for life, and that death rates stay at 2019 levels.</p>
      <p>The code is <a href="https://github.com/andyreagan/bloodwork/blob/main/bioage.py">bioage.py</a> and
      <a href="https://github.com/andyreagan/bloodwork/blob/main/bioage/fit_models.R">bioage/fit_models.R</a>.</p>
    </div>
  </div>
</div>
<script>
const D = {payload};
AR.lineChart('#hist', {{x: D.dates, series: D.series, height: 280}});
AR.legend('#hist-legend', D.series);
AR.lineChart('#surv', {{x: D.surv.x, series: D.surv.series, height: 280, yFmt: v => Math.round(v * 100) + '%'}});
AR.legend('#surv-legend', D.surv.series.filter((s, i) => i !== 3));
</script>
</body>
</html>
"""
    summary = {"date": last["date"], "source": last["source"], "age": round(age, 2),
               "average": {k: round(v, 4) for k, v in avg.items()},
               "models": {k: {kk: (round(v, 4) if isinstance(v, float) else v) for kk, v in m.items()
                              if kk in ("bio_age", "hr", "death_age", "p90", "p100", "ci")}
                          for k, m in last["models"].items()},
               "fitness": {"group": group, "vo2max": vo2_val, "vo2max_date": vo2["date"],
                           **{k: (round(v, 4) if isinstance(v, float) else v) for k, v in fit[group].items()
                              if k in ("bio_age", "hr", "death_age", "p90", "p100", "ci")}},
               "history": [{"date": r["date"], **{k: round(m["bio_age"], 2) for k, m in r["models"].items()}} for r in rows]}
    return html, summary


PAGE_CSS = """<style>
  .section-heading { margin-top: 28px; border-bottom: 1px solid var(--border); padding-bottom: 6px; }
  .dim { color: var(--muted); font-size: .85em; }
  .methods p { margin: 0 0 8px; max-width: 780px; }
  .note { margin-top: 8px; max-width: 900px; }
  table { max-width: 1100px; }
</style>"""

if __name__ == "__main__":
    html, summary = build()
    (HERE / "bioage.html").write_text(html)
    (HERE / "bioage.json").write_text(json.dumps(summary, indent=1) + "\n")
    print(f"wrote bioage.html ({len(html):,} bytes), bioage.json")
