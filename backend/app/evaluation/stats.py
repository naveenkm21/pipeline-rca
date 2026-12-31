"""Statistics for the final comparison. The rules were written down before the final run (docs/EVALUATION.md, section 4.1).

    python -m app.evaluation.stats data/experiments/final/*.json --reference full

  * The unit is the problem, not the run. A method that was repeated scores, per problem, the share of its repeats that were right.
  * Interval of one method: Wilson for one run per problem, otherwise a bootstrap over problems (95%).
  * Difference to the reference: paired on the same problems, with a bootstrap interval and an exact two-sided sign-flip test.
    For methods without repeats this test is the exact McNemar test.
  * Holm correction over all methods compared with the reference in one table.
  * A run that ended in an error counts as wrong. A missing run stops the analysis.
"""
from __future__ import annotations

import argparse
import glob
import json
import math
from collections import defaultdict
from fractions import Fraction

import numpy as np

HIDDEN, OPEN = "C-hidden", "C"
MEASURES = {"right": "right table and kind of fault", "table": "right table", "alarm": "names a fault on a healthy pipeline"}


def outcome(r: dict, measure: str) -> bool | None:
    """None when the measure does not apply to this problem."""
    fault = r["expected_asset"] is not None
    if fault == (measure == "alarm"):
        return None
    dq = r["mode"] == "dq_rca"
    if r.get("error"):
        return measure == "alarm"  # an error is never counted in favour of a method
    if measure == "right":
        return bool(r["correct"] if dq else r["metrics"]["correct"])
    named = r.get("origin") if dq else r.get("pred_asset")
    return named is not None if measure == "alarm" else named == r["expected_asset"]


def scores(runs: list[dict], measure: str, suites: tuple[str, ...]) -> dict[str, dict[str, Fraction]]:
    """method -> problem -> share of repeats with a positive outcome"""
    raw: dict[str, dict[str, dict]] = defaultdict(lambda: defaultdict(dict))
    for r in runs:
        o = outcome(r, measure) if r["suite"] in suites else None
        if o is None:
            continue
        name = r["mode"] + (f"@{r['model']}" if r.get("model") else "")
        if r.get("seed") in raw[name][r["scenario_id"]]:
            raise ValueError(f"{name} has two results for {r['scenario_id']}, seed {r.get('seed')}")
        raw[name][r["scenario_id"]][r.get("seed")] = o
    problems = {p for v in raw.values() for p in v}
    for name, v in raw.items():
        repeats = {frozenset(x) for x in v.values()}
        if set(v) != problems or len(repeats) != 1:
            raise ValueError(f"{name} is incomplete: {len(v)} of {len(problems)} problems, repeats per problem {sorted(map(len, repeats))}")
    return {name: {p: Fraction(sum(x.values()), len(x)) for p, x in v.items()} for name, v in raw.items()}


def wilson(k: int, n: int, z: float = 1.959964) -> tuple[float, float]:
    if not n:
        return 0.0, 1.0
    p, d = k / n, 1 + z * z / n
    mid, half = (p + z * z / (2 * n)) / d, z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / d
    return max(0.0, mid - half), min(1.0, mid + half)


def bootstrap(values: list[float], rounds: int = 20000, seed: int = 0) -> tuple[float, float]:
    x = np.asarray(values, dtype=float)
    means = x[np.random.default_rng(seed).integers(0, len(x), (rounds, len(x)))].mean(axis=1)
    return float(np.quantile(means, 0.025)), float(np.quantile(means, 0.975))


def sign_flip(differences: list[Fraction]) -> float:
    """Exact two-sided p: how often random signs give a total at least as far from zero as the observed one."""
    unit = math.lcm(*(d.denominator for d in differences)) if differences else 1
    steps = [abs(int(d * unit)) for d in differences if d]
    ways = {0: 1}
    for s in steps:
        new: dict[int, int] = defaultdict(int)
        for total, n in ways.items():
            new[total + s] += n
            new[total - s] += n
        ways = new
    seen = abs(sum(int(d * unit) for d in differences))
    return float(Fraction(sum(n for total, n in ways.items() if abs(total) >= seen), 2 ** len(steps)))


def holm(p: dict[str, float]) -> dict[str, float]:
    out, worst = {}, 0.0
    for i, (k, v) in enumerate(sorted(p.items(), key=lambda x: x[1])):
        worst = max(worst, min(1.0, v * (len(p) - i)))
        out[k] = worst
    return out


def compare(runs: list[dict], measure: str, suites: tuple[str, ...], reference: str = "full") -> list[dict]:
    s = scores(runs, measure, suites)
    if reference not in s:
        raise ValueError(f"no runs of the reference method {reference}")
    problems, ref, rows, p = sorted(s[reference]), s[reference], [], {}
    seeds = {name: len({r.get("seed") for r in runs if r["mode"] + (f"@{r['model']}" if r.get("model") else "") == name}) for name in s}
    for name, v in s.items():
        values = [v[x] for x in problems]
        diff = [ref[x] - v[x] for x in problems]
        row = {"method": name, "n": len(problems), "repeats": seeds[name], "mean_count": float(sum(values)), "rate": float(sum(values) / len(values)),
               "interval": wilson(int(sum(values)), len(values)) if seeds[name] == 1 else bootstrap(list(map(float, values)))}
        if seeds[name] > 1:
            each = defaultdict(int)
            for r in runs:
                if r["suite"] in suites and r["mode"] + (f"@{r['model']}" if r.get("model") else "") == name and outcome(r, measure):
                    each[r["seed"]] += 1
            row["count_per_repeat"] = [each[x] for x in sorted({r["seed"] for r in runs if r.get("seed") is not None and r["mode"] + (f"@{r['model']}" if r.get("model") else "") == name})]
            row["same_in_all_repeats"] = sum(x in (0, 1) for x in values)
        if name != reference:
            row.update(difference=float(sum(diff) / len(diff)), difference_interval=bootstrap(list(map(float, diff))), p=sign_flip(diff))
            p[name] = row["p"]
        rows.append(row)
    corrected = holm(p)
    for r in rows:
        if r["method"] in corrected:
            r["p_holm"] = corrected[r["method"]]
    return sorted(rows, key=lambda r: (r["method"] != reference, -r["rate"] if measure != "alarm" else r["rate"], r["method"]))


def table(rows: list[dict], reference: str) -> str:
    out = [f"| Method | Count (mean of repeats) | Rate, 95% interval | {reference} minus method, 95% interval | p (Holm) |", "|---|---|---|---|---|"]
    for r in rows:
        each = f" ({', '.join(map(str, r['count_per_repeat']))})" if "count_per_repeat" in r else ""
        d = f"{r['difference'] * 100:+.0f} [{r['difference_interval'][0] * 100:+.0f}, {r['difference_interval'][1] * 100:+.0f}]" if "difference" in r else "–"
        pv = "–" if "p_holm" not in r else "<0.001" if r["p_holm"] < 0.001 else f"{r['p_holm']:.3f}"
        out.append(f"| {r['method']} | {r['mean_count']:.1f} of {r['n']}{each} | {r['rate']:.0%} [{r['interval'][0]:.0%}, {r['interval'][1]:.0%}] | {d} | {pv} |")
    return "\n".join(out)


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("files", nargs="+")
    ap.add_argument("--reference", default="full")
    ap.add_argument("--out")
    a = ap.parse_args()
    runs = [r for pattern in a.files for f in sorted(glob.glob(pattern)) for r in json.load(open(f, encoding="utf-8"))["runs"]]
    result = {}
    for title, suites in (("hidden half (main result)", (HIDDEN,)), ("all problems (the open half was used for improving the agents)", (HIDDEN, OPEN))):
        for m, label in MEASURES.items():
            rows = result[f"{suites[0] if len(suites) == 1 else 'all'}:{m}"] = compare(runs, m, suites, a.reference)
            print(f"\n### {label}, {title}\n\n{table(rows, a.reference)}")
    if a.out:
        with open(a.out, "w", encoding="utf-8") as f:
            json.dump(result, f, indent=1)


if __name__ == "__main__":
    main()
