"""Evaluate cross-camera identity assignment against a hand-labelled sheet.

1. python scripts/manage.py label-sheet          -> data/tracks.csv
2. Open the snapshots and fill `true_person` (any name; same name = same real person;
   leave blank or write 'x' for false detections, which are skipped).
3. python scripts/evaluate.py data/tracks.csv

Metrics (weighted by sighting duration where noted):
  IDF1 / IDP / IDR  - identity F1 after optimal one-to-one ID mapping (duration-weighted)
  pairwise P/R/F1   - over all sighting pairs: "same Global ID" vs "same true person"
  cross-camera P/R  - the same, restricted to pairs from different cameras (the Re-ID part)
  ID switches       - true persons split over several Global IDs / Global IDs covering several persons
"""
import csv
import sys
from collections import Counter, defaultdict
from itertools import combinations

import numpy as np
from scipy.optimize import linear_sum_assignment


def prf(tp, fp, fn):
    p = tp / (tp + fp) if tp + fp else 0.0
    r = tp / (tp + fn) if tp + fn else 0.0
    return p, r, (2 * p * r / (p + r) if p + r else 0.0)


def durations():
    """Sighting durations from the DB (Excel mangles the CSV timestamps)."""
    from smarteye.config import load_config
    from smarteye.db.models import Sighting
    from smarteye.db.session import make_session_factory
    with make_session_factory(load_config().database_url)() as db:
        return {s.sighting_id: max((s.end_ts - s.start_ts).total_seconds(), 1.0) for s in db.query(Sighting)}


def main(path):
    rows = []
    dmap = durations()
    with open(path, encoding="utf-8-sig") as f:
        for r in csv.DictReader(f):
            truth = (r.get("true_person") or "").strip()
            if not truth or truth.lower() == "x":
                continue
            dur = dmap.get(int(r["sighting_id"]), 1.0)
            rows.append((int(r["global_id"]), truth, int(r["camera_id"]), dur))
    if not rows:
        sys.exit("no labelled rows - fill the true_person column first")

    # IDF1: bipartite match predicted IDs <-> true persons, weight = overlapping duration
    preds = sorted({r[0] for r in rows})
    truths = sorted({r[1] for r in rows})
    w = np.zeros((len(preds), len(truths)))
    for g, t, _, d in rows:
        w[preds.index(g), truths.index(t)] += d
    ri, ci = linear_sum_assignment(-w)
    idtp, total = w[ri, ci].sum(), w.sum()
    idp = idr = idtp / total  # each sighting has exactly one pred and one truth
    idf1 = 2 * idtp / (2 * total)

    tp = fp = fn = xtp = xfp = xfn = 0
    for (g1, t1, c1, _), (g2, t2, c2, _) in combinations(rows, 2):
        same_pred, same_true = g1 == g2, t1 == t2
        tp += same_pred and same_true
        fp += same_pred and not same_true
        fn += same_true and not same_pred
        if c1 != c2:
            xtp += same_pred and same_true
            xfp += same_pred and not same_true
            xfn += same_true and not same_pred
    p, r, f = prf(tp, fp, fn)
    xp, xr, xf = prf(xtp, xfp, xfn)

    ids_per_person = defaultdict(set)
    persons_per_id = defaultdict(set)
    for g, t, _, _ in rows:
        ids_per_person[t].add(g)
        persons_per_id[g].add(t)
    splits = sum(len(v) - 1 for v in ids_per_person.values())
    merges = sum(len(v) - 1 for v in persons_per_id.values())
    cams = Counter(r[2] for r in rows)

    print(f"labelled sightings: {len(rows)}  true persons: {len(truths)}  predicted IDs: {len(preds)}  "
          f"per camera: {dict(sorted(cams.items()))}")
    print(f"IDF1 {idf1:.3f}   (IDP {idp:.3f}, IDR {idr:.3f})")
    print(f"pairwise      P {p:.3f}  R {r:.3f}  F1 {f:.3f}")
    print(f"cross-camera  P {xp:.3f}  R {xr:.3f}  F1 {xf:.3f}")
    print(f"identity splits (one person -> extra IDs): {splits}   merges (one ID -> extra persons): {merges}")


if __name__ == "__main__":
    main(sys.argv[1] if len(sys.argv) > 1 else "data/tracks.csv")
