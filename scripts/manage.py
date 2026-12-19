"""Operator commands for the tracking module.

  timeline [--gid N]                    person timeline(s) (FR-19)
  search --image photo.jpg [--top 10]   search by photo (FR-17)
  search --sighting ID                  search from a person picked in a feed/clip (FR-18)
  review                                list uncertain matches with candidates (FR-22)
  confirm|reject ID                     accept / split an uncertain match
  reassign ID --to GID                  move a sighting to another person
  merge SRC DST                         merge two Global IDs (SRC -> DST)
  export GID [--out file.csv]           movement report (FR-23)
  label-sheet [--out tracks.csv]        CSV of all sightings to fill in ground truth for evaluate.py
  retention [--days 30]                 delete old sightings, embeddings and media
  create-user NAME [--role admin]       add a dashboard/API user (asks for the password)
  calibrate                             learn feature mean + thresholds from a first run (writes config)
"""
import argparse
import csv
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import cv2  # noqa: E402
from sqlalchemy import select  # noqa: E402

from smarteye.config import ROOT, load_config  # noqa: E402
from smarteye.db.models import Person, Sighting  # noqa: E402
from smarteye.db.session import make_session_factory  # noqa: E402
from smarteye.tracking import service as svc  # noqa: E402


def fmt(dt):
    return f"{dt:%Y-%m-%d %H:%M:%S}"


def print_timeline(db, gid):
    p = db.get(Person, gid)
    print(f"\nPerson G{gid}{' (' + p.label + ')' if p and p.label else ''}"
          f"{' [merged]' if p and p.status == 'merged' else ''}")
    for r in svc.timeline(db, gid):
        print(f"  #{r['sighting_id']:<5} {fmt(r['start'])} -> {r['end']:%H:%M:%S}  {r['camera']:<15} "
              f"{r['status']:<9} {r['score'] or 0:.2f}  {r['clip'] or ''}")


def calibrate(db, cfg):
    """Self-supervised calibration: people visible in the same camera at the same time are certainly
    different; segments of one local track are certainly the same. No manual labels needed."""
    import re

    import numpy as np

    from smarteye.db.models import Embedding
    from smarteye.tracking.reid import build_extractor, l2n, mean_path
    base = build_extractor(cfg.reid, str(cfg.detector.get("device", "cpu")), centered=False)
    rows = db.execute(select(Sighting, Embedding.vector).join(Embedding, Embedding.sighting_id == Sighting.sighting_id)
                      .where(Embedding.model == base.name)).all()
    if len(rows) < 50:
        sys.exit(f"need >= 50 sightings embedded with {base.name} (run run_tracking.py first); found {len(rows)}")
    E = np.stack([np.frombuffer(v, np.float32) for _, v in rows])
    mean = E.mean(0)
    C = l2n(E - mean)
    ss = [s_ for s_, _ in rows]
    neg, pos = [], []
    for i in range(len(ss)):
        for j in range(i + 1, len(ss)):
            x, y = ss[i], ss[j]
            if x.camera_id != y.camera_id:
                continue
            if x.local_track_id == y.local_track_id:
                pos.append(C[i] @ C[j])
            elif x.start_ts < y.end_ts and y.start_ts < x.end_ts:
                neg.append(C[i] @ C[j])
    if len(neg) < 20:
        sys.exit("too few simultaneous people in one camera to calibrate")
    match_t = float(np.clip(np.percentile(neg, 99), 0.4, 0.8))
    unc_t = float(np.clip(np.percentile(neg, 95), 0.25, match_t - 0.05))
    mean_path(base.name).parent.mkdir(exist_ok=True)
    np.save(mean_path(base.name), mean)
    cfg_path = ROOT / "config" / "config.yaml"
    text = cfg_path.read_text(encoding="utf-8")
    text = re.sub(r"(\n  match_threshold: )[0-9.]+", rf"\g<1>{match_t:.2f}", text)
    text = re.sub(r"(\n  uncertain_threshold: )[0-9.]+", rf"\g<1>{unc_t:.2f}", text)
    cfg_path.write_text(text, encoding="utf-8")
    q = lambda x: " / ".join(f"{v:.2f}" for v in np.percentile(x, [50, 95, 99])) if len(x) else "-"
    print(f"centered similarity (median / p95 / p99): different people {q(neg)} (n={len(neg)}), "
          f"same track {q(pos)} (n={len(pos)})")
    print(f"saved {mean_path(base.name)}; config: match_threshold={match_t:.2f}, uncertain_threshold={unc_t:.2f}")
    print("now re-run: run_tracking.py --reset")


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    t = sub.add_parser("timeline"); t.add_argument("--gid", type=int)
    s = sub.add_parser("search"); s.add_argument("--image"); s.add_argument("--sighting", type=int)
    s.add_argument("--top", type=int, default=10)
    sub.add_parser("review")
    for name in ("confirm", "reject"):
        sub.add_parser(name).add_argument("sighting_id", type=int)
    r = sub.add_parser("reassign"); r.add_argument("sighting_id", type=int); r.add_argument("--to", type=int, required=True)
    m = sub.add_parser("merge"); m.add_argument("src", type=int); m.add_argument("dst", type=int)
    e = sub.add_parser("export"); e.add_argument("gid", type=int); e.add_argument("--out")
    lsht = sub.add_parser("label-sheet"); lsht.add_argument("--out", default=str(ROOT / "data" / "tracks.csv"))
    lsht.add_argument("--blank", action="store_true", help="leave true_person empty instead of pre-filling")
    lsht.add_argument("--force", action="store_true", help="overwrite a sheet that already has labels")
    rt = sub.add_parser("retention"); rt.add_argument("--days", type=int, default=30)
    sub.add_parser("calibrate")
    cu = sub.add_parser("create-user"); cu.add_argument("username")
    cu.add_argument("--role", default="operator", choices=["admin", "manager", "operator"])
    a = ap.parse_args()

    cfg = load_config()
    Session = make_session_factory(cfg.database_url)
    with Session() as db:
        if a.cmd == "timeline":
            gids = [a.gid] if a.gid else db.scalars(select(Person.global_id).where(Person.status == "active")
                                                    .order_by(Person.global_id))
            for gid in gids:
                print_timeline(db, gid)

        elif a.cmd == "search":
            from smarteye.tracking.reid import build_extractor
            extractor = build_extractor(cfg.reid, str(cfg.detector.get("device", "cpu")))
            gallery, _ = svc.load_gallery(db, extractor.name)
            if a.sighting:
                emb, qtype, path = svc.sighting_embedding(db, a.sighting), "feed_select", None
            elif a.image:
                from smarteye.tracking.detect_track import PersonDetector
                img = cv2.imread(a.image)
                if img is None:
                    sys.exit(f"cannot read {a.image}")
                d = cfg.detector
                det = PersonDetector(d.get("model", "yolov8n.pt"), d.get("conf", 0.35), d.get("imgsz", 640),
                                     str(d.get("device", "cpu")))
                emb, qtype, path = svc.embed_query_image(img, det, extractor), "image", a.image
            else:
                sys.exit("give --image or --sighting")
            results = svc.search(db, gallery, emb, a.top, query_type=qtype, image_path=path)
            for r in results:
                print(f"G{r['global_id']:<5} score={r['score']:.3f}  sightings={r['sightings']}  "
                      f"{fmt(r['first_seen'])} -> {r['last_seen']:%H:%M:%S}")
            if results:
                print_timeline(db, results[0]["global_id"])

        elif a.cmd == "review":
            for s_ in svc.uncertain_matches(db):
                cands = ", ".join(f"G{c['global_id']}:{c['score']:.2f}" for c in (s_.candidates or []))
                print(f"#{s_.sighting_id:<5} cam {s_.camera_id} {fmt(s_.start_ts)} -> G{s_.global_id} "
                      f"({s_.confidence:.2f})  candidates: {cands}  {s_.snapshot_path or ''}")

        elif a.cmd in ("confirm", "reject", "reassign"):
            s_ = svc.resolve_match(db, a.sighting_id, a.cmd, getattr(a, "to", None))
            print(f"sighting #{s_.sighting_id} -> G{s_.global_id} ({s_.match_status})")

        elif a.cmd == "merge":
            print(f"moved {svc.merge_persons(db, a.src, a.dst)} sightings G{a.src} -> G{a.dst}")

        elif a.cmd == "export":
            out = a.out or ROOT / "data" / "reports" / f"G{a.gid}.csv"
            print("written", svc.export_csv(db, a.gid, out))

        elif a.cmd == "label-sheet":
            out = Path(a.out)
            if out.exists() and not a.force:
                with out.open(encoding="utf-8") as f:
                    if any((r.get("true_person") or "").strip() for r in csv.DictReader(f)):
                        sys.exit(f"{out} already has labels - use --out for a new file or --force to overwrite")
            # grouped by Global ID and pre-filled with it: the labeller only corrects wrong rows
            rows = db.scalars(select(Sighting).order_by(Sighting.global_id, Sighting.start_ts))
            with out.open("w", newline="", encoding="utf-8") as f:
                w = csv.writer(f)
                w.writerow(["sighting_id", "camera_id", "local_track_id", "start", "end", "global_id",
                            "snapshot", "true_person"])
                for s_ in rows:
                    w.writerow([s_.sighting_id, s_.camera_id, s_.local_track_id, fmt(s_.start_ts), fmt(s_.end_ts),
                                s_.global_id, s_.snapshot_path, "" if a.blank else f"G{s_.global_id}"])
            print("written", out, "- correct 'true_person' where the person differs, 'x' for non-persons, "
                  "then run evaluate.py")

        elif a.cmd == "calibrate":
            calibrate(db, cfg)

        elif a.cmd == "create-user":
            import getpass
            from smarteye.api.auth import hash_password
            from smarteye.db.models import User
            if db.scalar(select(User).where(User.username == a.username)):
                sys.exit("username taken")
            pw = getpass.getpass("password (min 8 chars): ")
            if len(pw) < 8 or pw != getpass.getpass("repeat: "):
                sys.exit("passwords too short or do not match")
            db.add(User(username=a.username, password_hash=hash_password(pw), role=a.role))
            svc.audit(db, "create_user", None, username=a.username, role=a.role)
            db.commit()
            print(f"created {a.role} '{a.username}'")

        elif a.cmd == "retention":
            print("deleted", svc.apply_retention(db, a.days), "sightings")


if __name__ == "__main__":
    main()
