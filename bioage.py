"""Biological age and predicted longevity from a blood draw.

Four models, scored for every draw that has the inputs:

  phenoage   Levine 2018 PhenoAge, published coefficients (Gompertz, NHANES
             III).  No interval: the paper gives no covariance.
  linear     Cox PH, one coefficient per input, refit on NHANES III.  The
             PhenoAge form with a parameter uncertainty attached.
  gam        Cox PH with a smooth term per input, refit on NHANES III.
  bortz      Bortz 2023 Blood Age (UK Biobank), published coefficients.
             Needs cystatin C, which no draw has; scored as "partial" with
             missing inputs at the population mean, as the model allows for
             its optional inputs.

linear and gam come from bioage/models.json (bioage/fit_models.R).

None of the four has a fitness input.  fitness_group() and score_fitness()
put one on top of the GAM: the hazard ratio for a treadmill fitness group
from Mandsager 2018 multiplies the GAM's hazard ratio, as if fitness and the
blood markers were independent.  They are not, so this overstates the gain.

For each model and draw:
  bio_age      the age at which an average man has this risk
  hr           hazard ratio against men of the same age
  death_age    expected age at death: the US male period life table from the
               draw age on, with every year's hazard multiplied by hr
  p90, p100    chance of reaching 90 and 100 on the same basis

Intervals are 95% over draws from the coefficient posterior.  They are the
model's uncertainty about its own parameters.  They do not include day to day
variation in the blood values, or the assumption that the hazard ratio holds
for life.

    python3 bioage.py            # print the table
"""
import json
import math
import random
from datetime import date
from pathlib import Path

import yaml

HERE = Path(__file__).parent
DATA = HERE / "bloodwork_data.yaml"
MODELS = HERE / "bioage/models.json"
BIRTH_YEAR = 1989   # only the year is public; age is taken from 1 July

FEATURES = ["albumin_gL", "creat_umol", "glucose_mmol", "lncrp", "lymph", "mcv", "rdw", "alp", "wbc", "age"]
LABELS = {"albumin_gL": "Albumin", "creat_umol": "Creatinine", "glucose_mmol": "Glucose", "lncrp": "hsCRP",
          "lymph": "Lymphocytes (%)", "mcv": "MCV", "rdw": "RDW", "alp": "Alkaline Phosphatase", "wbc": "WBC"}

# Levine 2018, Table 1 and Supplement 1 (as used in ~/websites/tools/biological-age).
PHENO = {"age": 0.0804, "albumin_gL": -0.0336, "creat_umol": 0.0095, "glucose_mmol": 0.1953, "lncrp": 0.0954,
         "wbc": 0.0554, "lymph": -0.012, "mcv": 0.0268, "rdw": 0.3306, "alp": 0.0019}
PHENO_B0, PHENO_GAMMA = -19.9067, 0.0076927
PHENO_A, PHENO_B, PHENO_C = -0.00553, 0.090165, 141.50225

# Bortz 2023, coefficients as in ~/websites/tools/bortz-blood-age.html:
# name in the yaml -> (BAA coefficient, population mean, log?, factor to model units)
BORTZ = {
    "Creatinine": (-0.01095746, 71.565605, False, 88.4),
    "Cystatin C": (1.859556436, 0.900946, False, 1),
    "GGT": (0.265550311, 3.3795613, True, 1),
    "RDW": (0.202009895, 13.4342296, False, 1),
    "ALT": (-0.312442261, 3.077868, True, 1),
    "Vitamin D": (-0.265467867, 3.6052878, True, 2.496),
    "Albumin": (-0.011331946, 45.1238763, False, 10),
    "Alkaline Phosphatase": (0.00164946, 82.6847975, False, 1),
    "BUN": (-0.029554872, 5.3547152, False, 0.357),
    "Cholesterol": (-0.0805656, 5.6177437, False, 0.02586),
    "HbA1c": (0.018116675, 35.4785711, False, None),     # % -> mmol/mol (IFCC)
    "hsCRP": (0.079109916, 0.3003624, True, 1),
    "RBC": (-0.204442153, 4.4994648, False, 1),
    "MCV": (0.017165356, 91.9251099, False, 1),
    "Monocytes (Absolute)": (0.36937314, 0.4746987, False, 1),
    "Neutrophils (Absolute)": (0.06679092, 4.1849454, False, 1),
    "Lymphocytes (%)": (-0.0108158, 28.5817604, False, 1),
    "SHBG": (0.292323186, 3.8202787, True, 1),
    "Glucose": (0.032171478, 4.9563054, False, 0.0555),
    "MCH": (0.02746487, 31.8396206, False, 1),
    "Apolipoprotein A1": (-0.185139395, 1.5238771, False, 0.01),
}
BORTZ_REQUIRED = ["Creatinine", "Cystatin C", "GGT", "RDW", "ALT", "Vitamin D"]

# US male period life table, deaths per 1,000 at ages 0-99: CDC/NCHS, United
# States Life Tables 2019 (NVSR 70-19, Table 2).  2019 is the last year before
# COVID.  Past 99 the table stops; the rate keeps growing 8% a year.
QX_MALE_2019 = [
    6.080, 0.415, 0.257, 0.193, 0.153, 0.149, 0.137, 0.126, 0.113, 0.101, 0.095, 0.106, 0.145,
    0.221, 0.324, 0.438, 0.554, 0.679, 0.809, 0.940, 1.077, 1.211, 1.324, 1.407, 1.465, 1.514,
    1.564, 1.614, 1.669, 1.730, 1.794, 1.858, 1.926, 1.998, 2.072, 2.154, 2.241, 2.323, 2.399,
    2.476, 2.569, 2.685, 2.824, 2.983, 3.162, 3.365, 3.596, 3.856, 4.154, 4.497, 4.867, 5.284,
    5.789, 6.385, 7.034, 7.687, 8.338, 9.024, 9.768, 10.575, 11.445, 12.342, 13.242, 14.130, 15.033,
    16.003, 17.154, 18.348, 19.601, 20.915, 22.303, 23.930, 25.553, 28.257, 30.698, 33.891, 37.078,
    41.154, 45.300, 49.951, 54.931, 60.709, 67.466, 74.945, 83.495, 93.585, 103.957, 116.315,
    129.805, 144.448, 160.250, 177.194, 195.239, 214.316, 234.332, 255.162, 276.659, 298.653,
    320.956, 343.371,
]


def qx(age: int) -> float:
    if age < 100:
        return QX_MALE_2019[age] / 1000
    return min(0.7, QX_MALE_2019[99] / 1000 * 1.08 ** (age - 99))


def longevity(age: float, hr: float) -> dict:
    """Expected age at death and survival to 90 and 100, hazards scaled by hr."""
    s, total, out = 1.0, 0.0, {}
    a = int(age)
    first = 1 - (age - a)                      # part of the current year of age left
    for x in range(a, 121):
        frac = first if x == a else 1.0
        p = (1 - qx(x)) ** (hr * frac)
        total += s * frac * (1 + p) / 2        # person-years, trapezoid
        s *= p
        if x + 1 in (90, 100):
            out[f"p{x + 1}"] = s
    return {"death_age": age + total, **out}


def interp(xs: list, ys: list, x: float) -> float:
    """Linear interpolation, clamped to the ends of the grid."""
    if x <= xs[0]:
        return ys[0]
    if x >= xs[-1]:
        return ys[-1]
    lo, hi = 0, len(xs) - 1
    while hi - lo > 1:
        mid = (lo + hi) // 2
        lo, hi = (mid, hi) if xs[mid] <= x else (lo, mid)
    return ys[lo] + (ys[hi] - ys[lo]) * (x - xs[lo]) / (xs[hi] - xs[lo])


def peer(c: list, age: float) -> float:
    return c[0] + c[1] * age + c[2] * age * age


def peer_inverse(c: list, lp: float) -> float:
    """Age at which the peer curve equals lp (the increasing branch)."""
    a, b, q = c[0] - lp, c[1], c[2]
    if abs(q) < 1e-12:
        return -a / b
    disc = b * b - 4 * q * a
    if disc < 0:                               # below the curve's minimum
        return -b / (2 * q)
    r = (-b + math.sqrt(disc)) / (2 * q)
    return r


def quantiles(v: list) -> tuple[float, float]:
    v = sorted(v)
    n = len(v)
    return v[int(0.025 * (n - 1))], v[int(math.ceil(0.975 * (n - 1)))]


def age_on(d: str) -> float:
    return (date.fromisoformat(d) - date(BIRTH_YEAR, 7, 1)).days / 365.25


def features(draw: dict) -> dict | None:
    m = draw["measurements"]
    v = lambda k: m[k]["value"]  # noqa: E731
    try:
        return {"albumin_gL": v("Albumin") * 10, "creat_umol": v("Creatinine") * 88.4,
                "glucose_mmol": v("Glucose") * 0.0555, "lncrp": math.log(v("hsCRP") * 0.1),
                "lymph": v("Lymphocytes (%)"), "mcv": v("MCV"), "rdw": v("RDW"),
                "alp": v("Alkaline Phosphatase"), "wbc": v("WBC"), "age": age_on(draw["date"])}
    except KeyError:
        return None


def _result(age, lp_fn, peer_c, draws) -> dict:
    """draws: iterable of (lp, peer coefficients) per posterior draw"""
    lp = lp_fn
    hr = math.exp(lp - peer(peer_c, age))
    out = {"bio_age": peer_inverse(peer_c, lp), "hr": hr, **longevity(age, hr)}
    sims = {k: [] for k in out}
    for lp_d, pc in draws:
        hr_d = math.exp(lp_d - peer(pc, age))
        r = {"bio_age": peer_inverse(pc, lp_d), "hr": hr_d, **longevity(age, hr_d)}
        for k in sims:
            sims[k].append(r[k])
    out["ci"] = {k: quantiles(v) for k, v in sims.items()}
    return out


def score_gam(f: dict, model: dict) -> dict:
    t = model["terms"]
    lp = sum(interp(t[k]["x"], t[k]["fit"], f[k]) for k in FEATURES)
    n = len(model["peer_draws"])
    draws = ((sum(interp(t[k]["x"], t[k]["draws"][i], f[k]) for k in FEATURES), model["peer_draws"][i])
             for i in range(n))
    out = _result(f["age"], lp, model["peer"], draws)
    out["terms"] = {k: interp(t[k]["x"], t[k]["fit"], f[k]) for k in FEATURES}
    return out


# Mandsager et al. 2018, JAMA Netw Open 1(6):e183605.  Table 2, men: lower
# bound in METs of below average, above average, high and elite, by age.
# Groups are the 25th, 50th, 75th and 97.7th percentiles of the cohort.
MANDSAGER_MEN = [(18, (10.8, 13.0, 14.0, 16.3)), (20, (10.3, 12.0, 13.7, 15.7)), (30, (10.0, 11.2, 13.0, 15.0)),
                 (40, (9.8, 11.0, 12.5, 14.7)), (50, (8.2, 10.0, 11.4, 14.0)), (60, (7.0, 8.5, 10.0, 13.0)),
                 (70, (6.0, 7.0, 8.5, 11.5)), (80, (5.1, 6.3, 7.3, 10.0))]
FITNESS_GROUPS = ["low", "below average", "above average", "high", "elite"]
# Figure 2C: adjusted hazard ratio of the low group against each group, 95% CI
MANDSAGER_LOW_VS = {"low": (1.0, 1.0, 1.0), "below average": (1.95, 1.86, 2.04), "above average": (2.75, 2.61, 2.89),
                    "high": (3.90, 3.67, 4.14), "elite": (5.04, 4.10, 6.20)}
FITNESS_SHARE = {"low": 0.25, "below average": 0.25, "above average": 0.25, "high": 0.226, "elite": 0.024}
# hazard of the average cohort member against the low group
FITNESS_MEAN = sum(FITNESS_SHARE[g] / MANDSAGER_LOW_VS[g][0] for g in FITNESS_GROUPS)
MET = 3.5   # ml/kg/min


def fitness_group(vo2max: float, age: float) -> str:
    cuts = [c for a, c in MANDSAGER_MEN if a <= age][-1]
    return FITNESS_GROUPS[sum(vo2max / MET >= c for c in cuts)]


def fitness_hr(group: str) -> float:
    """Hazard ratio of a fitness group against the average cohort member."""
    return 1 / MANDSAGER_LOW_VS[group][0] / FITNESS_MEAN


def score_fitness(f: dict, model: dict, group: str) -> dict:
    """The GAM with a fitness group's hazard ratio multiplied in.  The interval
    adds the published interval on that ratio to the GAM's own."""
    hr, lo, hi = MANDSAGER_LOW_VS[group]
    mu, sd = -math.log(hr * FITNESS_MEAN), (math.log(hi) - math.log(lo)) / (2 * 1.96)
    r = random.Random(2018)
    t = model["terms"]
    lp = sum(interp(t[k]["x"], t[k]["fit"], f[k]) for k in FEATURES)
    draws = ((sum(interp(t[k]["x"], t[k]["draws"][i], f[k]) for k in FEATURES) + r.gauss(mu, sd), pc)
             for i, pc in enumerate(model["peer_draws"]))
    return _result(f["age"], lp + mu, model["peer"], draws)


def score_linear(f: dict, model: dict) -> dict:
    lp = sum(model["coef"][k] * f[k] for k in FEATURES)
    draws = ((sum(row[j] * f[k] for j, k in enumerate(FEATURES)), pc)
             for row, pc in zip(model["coef_draws"], model["peer_draws"]))
    out = _result(f["age"], lp, model["peer"], draws)
    out["terms"] = {k: model["coef"][k] * f[k] for k in FEATURES}
    return out


def score_phenoage(f: dict) -> dict:
    xb = PHENO_B0 + sum(PHENO[k] * f[k] for k in FEATURES)
    mort10 = 1 - math.exp(-math.exp(xb) * (math.exp(120 * PHENO_GAMMA) - 1) / PHENO_GAMMA)
    pheno = math.log(PHENO_A * math.log(1 - mort10)) / PHENO_B + PHENO_C
    hr = math.exp(PHENO_B * (pheno - f["age"]))     # the model's own Gompertz slope in biological age
    return {"bio_age": pheno, "hr": hr, "mort10": mort10, **longevity(f["age"], hr)}


def score_bortz(draw: dict) -> dict | None:
    m = draw["measurements"]
    have = [k for k in BORTZ if k in m]
    if not all(k in m for k in BORTZ_REQUIRED if k != "Cystatin C"):
        return None
    total = 0.0
    for k in have:
        coef, mean, log, conv = BORTZ[k]
        x = m[k]["value"]
        x = (x - 2.15) * 10.929 if conv is None else x * conv
        total += coef * ((math.log(x) if log else x) - mean)
    age = age_on(draw["date"])
    baa = 10 * total
    hr = math.exp(total)                             # BAA is 10 years per unit of log hazard
    return {"bio_age": age + baa, "hr": hr, **longevity(age, hr),
            "missing": [k for k in BORTZ if k not in m]}


def score_all() -> dict:
    models = json.loads(MODELS.read_text())
    draws = yaml.safe_load(DATA.read_text())["draws"]
    rows = []
    for d in draws:
        f = features(d)
        row = {"date": d["date"], "source": d["source"], "age": age_on(d["date"]), "features": f, "models": {}}
        if f:
            row["models"]["gam"] = score_gam(f, models["gam"])
            row["models"]["linear"] = score_linear(f, models["linear"])
            row["models"]["phenoage"] = score_phenoage(f)
        b = score_bortz(d)
        if b:
            row["models"]["bortz"] = b
        if row["models"]:
            rows.append(row)
    age_now = age_on(date.today().isoformat())
    return {"rows": rows, "models": models, "average": longevity(rows[-1]["age"], 1.0), "age_now": age_now}


if __name__ == "__main__":
    res = score_all()
    print(f'average man from {res["rows"][-1]["age"]:.1f}: death at {res["average"]["death_age"]:.1f}, '
          f'P(90) {res["average"]["p90"]:.0%}, P(100) {res["average"]["p100"]:.1%}')
    for r in res["rows"]:
        print(f'\n{r["date"]}  age {r["age"]:.1f}  {r["source"]}')
        for name, m in r["models"].items():
            ci = m.get("ci")
            c = lambda k, fmt: f' [{ci[k][0]:{fmt}}, {ci[k][1]:{fmt}}]' if ci else ""  # noqa: E731
            print(f'  {name:<9} bio age {m["bio_age"]:5.1f}{c("bio_age", ".1f")}  HR {m["hr"]:.2f}{c("hr", ".2f")}'
                  f'  death at {m["death_age"]:.1f}{c("death_age", ".1f")}  P(100) {m["p100"]:.1%}')
