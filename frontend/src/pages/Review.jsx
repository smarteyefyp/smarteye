import { useState } from "react";
import { Link } from "react-router-dom";
import { api, fmt } from "../api";
import { ClipModal, Err, Snap, useLoad } from "../components";

// FR-22: operator confirms, rejects (split to new person) or reassigns uncertain matches
export default function Review() {
  const list = useLoad(() => api("/api/matches/uncertain"));
  const [snaps, setSnaps] = useState({});
  const [play, setPlay] = useState(null);
  const [err, setErr] = useState(null);
  const snapOf = (gid) => {
    if (!(gid in snaps)) {
      setSnaps((s) => ({ ...s, [gid]: null }));
      api(`/api/persons/${gid}`).then((p) => setSnaps((s) => ({ ...s, [gid]: p.snapshot }))).catch(() => {});
    }
    return snaps[gid];
  };
  const act = async (sid, action, to) => {
    setErr(null);
    try {
      await api(`/api/matches/${sid}/${action}${to ? `?to=${to}` : ""}`, { method: "POST" });
      list.reload();
    } catch (e) { setErr(e.message); }
  };
  const rows = list.data || [];
  return (
    <>
      <h2>Review uncertain matches <span className="muted small">({rows.length})</span></h2>
      <Err msg={list.error || err} />
      {rows.map((m) => (
        <div key={m.sighting_id} className="review">
          <div className="col">
            <Snap src={m.snapshot} size={60} onClick={() => setPlay(m)} />
            <span className="small">#{m.sighting_id} · cam {m.camera_id}</span>
            <span className="small muted">{fmt(m.start)}</span>
            <button onClick={() => setPlay(m)}>▶ Clip</button>
          </div>
          <div className="cands">
            {(m.candidates || []).map((c) => (
              <div key={c.global_id} className={`col cand ${c.global_id === m.global_id ? "current" : ""}`}>
                <Snap src={snapOf(c.global_id)} size={50} />
                <Link to={`/persons/${c.global_id}`}>G{c.global_id}</Link>
                <span className="small">{c.score.toFixed(2)}</span>
                {c.global_id === m.global_id
                  ? <button className="primary" onClick={() => act(m.sighting_id, "confirm")}>✓ Same person</button>
                  : <button onClick={() => act(m.sighting_id, "reassign", c.global_id)}>Move here</button>}
              </div>
            ))}
            <div className="col">
              <button className="danger" onClick={() => act(m.sighting_id, "reject")}>✗ New person</button>
            </div>
          </div>
        </div>
      ))}
      {!rows.length && !list.loading && <p>Nothing to review.</p>}
      <ClipModal sighting={play} onClose={() => setPlay(null)} />
    </>
  );
}
