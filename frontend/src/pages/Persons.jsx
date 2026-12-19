import { useState } from "react";
import { Link } from "react-router-dom";
import { api, fmt } from "../api";
import { Err, Snap, useLoad } from "../components";

const PAGE = 60;

export default function Persons() {
  const [minS, setMinS] = useState(1);
  const [page, setPage] = useState(0);
  const list = useLoad(() => api(`/api/persons?limit=${PAGE}&offset=${page * PAGE}&min_sightings=${minS}`), [minS, page]);
  const [snaps, setSnaps] = useState({});
  // the list endpoint has no snapshot: fetch each person's best one lazily
  const snap = (gid) => {
    if (!(gid in snaps)) {
      setSnaps((s) => ({ ...s, [gid]: null }));
      api(`/api/persons/${gid}`).then((p) => setSnaps((s) => ({ ...s, [gid]: p.snapshot }))).catch(() => {});
    }
    return snaps[gid];
  };
  return (
    <>
      <h2>Persons</h2>
      <div className="row">
        <label>Min. sightings <input type="number" min="1" value={minS} style={{ width: 60 }}
          onChange={(e) => { setPage(0); setMinS(+e.target.value || 1); }} /></label>
        <button disabled={page === 0} onClick={() => setPage(page - 1)}>‹ Prev</button>
        <span>Page {page + 1}</span>
        <button disabled={(list.data || []).length < PAGE} onClick={() => setPage(page + 1)}>Next ›</button>
      </div>
      <Err msg={list.error} />
      <div className="grid">
        {(list.data || []).map((p) => (
          <Link key={p.global_id} to={`/persons/${p.global_id}`} className="pcard">
            <Snap src={snap(p.global_id)} size={70} />
            <b>G{p.global_id}{p.label ? ` · ${p.label}` : ""}</b>
            <span className="small">{p.sightings} sightings</span>
            <span className="small muted">{fmt(p.last_seen)}</span>
          </Link>
        ))}
      </div>
    </>
  );
}
