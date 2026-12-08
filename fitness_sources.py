"""Fitness series the bloodwork pages use as covariates and top cards.

They are not kept in this repo.  ``load_fitness()`` gathers them into the one
dict the generators expect:

    vo2max, weight_lbs, ftp_watts
        from ~/projects/2026/12-health-other/other_data.yaml
    marathon_times, 5k_times
        from the races list in the same file: runs with category marathon or
        ultra, and runs with category 5k
    squat_1rm_lbs, deadlift_1rm_lbs, bench_1rm_lbs, overhead_press_1rm_lbs,
    barbell_row_1rm_lbs
        monthly best Epley e1RM from ~/projects/2026/12-strength-database/strength.db
"""
import os
import sqlite3

import yaml

OTHER_FILE = os.path.expanduser("~/projects/2026/12-health-other/other_data.yaml")
STRENGTH_DB = os.path.expanduser("~/projects/2026/12-strength-database/strength.db")

LIFT_KEYS = {
    "Squat": "squat_1rm_lbs",
    "Deadlift": "deadlift_1rm_lbs",
    "Bench Press": "bench_1rm_lbs",
    "Overhead Press": "overhead_press_1rm_lbs",
    "Barbell Row": "barbell_row_1rm_lbs",
}


def load_fitness() -> dict:
    with open(OTHER_FILE, encoding="utf-8") as f:
        data = yaml.safe_load(f)
    runs = [dict(r, race=r["name"]) for r in data["races"] if r["sport"] == "run"]
    data["marathon_times"] = [r for r in runs if r["category"] in ("marathon", "ultra")]
    data["5k_times"] = [r for r in runs if r["category"] == "5k"]
    con = sqlite3.connect(f"file:{STRENGTH_DB}?mode=ro", uri=True)
    for key in LIFT_KEYS.values():
        data[key] = []
    for exercise, month, source, e1rm in con.execute(
        "SELECT l.exercise, substr(w.date, 1, 7), w.source, max(l.e1rm_lb) "
        "FROM lifts l JOIN workouts w ON w.id = l.workout_id "
        "WHERE l.e1rm_lb IS NOT NULL GROUP BY 1, 2 ORDER BY 1, 2"
    ):
        if exercise in LIFT_KEYS:
            data[LIFT_KEYS[exercise]].append(
                {"date": f"{month}-01", "value": e1rm, "source": f"{source} e1RM (Epley)"}
            )
    return data
