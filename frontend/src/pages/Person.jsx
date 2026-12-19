import { useState } from "react";
import { useNavigate, useParams } from "react-router-dom";
import { api, auth, download, fmt } from "../api";
import { ClipModal, Err, FloorMap, Sightings, Snap, useLoad } from "../components";

export default function Person() {
  const { gid } = useParams();
  const nav = useNavigate();
  const staff = ["admin", "operator"].includes(auth.get()?.role);
  const person = useLoad(() => api(`/api/persons/${gid}`), [gid]);
  const rows = useLoad(() => api(`/api/persons/${gid}/sightings`), [gid]);
  const cams = useLoad(() => api("/api/cameras"));
  const [play, setPlay] = useState(null);
  const [label, setLabel] = useState("");
  const [into, setInto] = useState("");
  const [range, setRange] = useState({ start: "", end: "" });
  const [msg, setMsg] = useState(null);
  const [err, setErr] = useState(null);
  const run = async (fn) => { setErr(null); setMsg(null); try { await fn(); } catch (e) { setErr(e.message); } };

  const p = person.data;
  const tl = rows.data || [];
  const path = tl.map((s) => s.camera_id).filter((c, i, a) => i === 0 || a[i - 1] !== c);
  const q = new URLSearchParams(Object.entries(range).filter(([, v]) => v).map(([k, v]) => [k, new Date(v).toISOString()]));

  return (
    <>
      <Err msg={person.error || rows.error || err} />
      {msg && <div className="ok">{msg}</div>}
      {p && (
        <div className="row top">
          <Snap src={p.snapshot} size={90} />
          <div>
            <h2>G{p.global_id}{p.label ? ` · ${p.label}` : ""} {p.status !== "active" && <span className="tag">{p.status}</span>}</h2>
            <p>{p.sightings} sightings · first seen {fmt(p.first_seen)} · last seen {fmt(p.last_seen)}</p>
            {staff && (
              <div className="row">
                <input placeholder="Label (e.g. visitor in red)" value={label} onChange={(e) => setLabel(e.target.value)} />
                <button onClick={() => run(async () => { await api(`/api/persons/${gid}`, { method: "PATCH", json: { label: label || null } }); person.reload(); })}>Save label</button>
                <input placeholder="Merge into G…" value={into} onChange={(e) => setInto(e.target.value.replace(/\D/g, ""))} style={{ width: 120 }} />
                <button onClick={() => into && confirm(`Merge G${gid} into G${into}? All sightings move.`) && run(async () => {
                  await api(`/api/persons/${gid}/merge?into=${into}`, { method: "POST" }); nav(`/persons/${into}`);
                })}>Merge</button>
                {tl[0] && <button onClick={() => nav(`/search?sighting=${tl[0].sighting_id}`)}>Find similar</button>}
              </div>
            )}
            <div className="row">
              <label>From <input type="datetime-local" value={range.start} onChange={(e) => setRange({ ...range, start: e.target.value })} /></label>
              <label>To <input type="datetime-local" value={range.end} onChange={(e) => setRange({ ...range, end: e.target.value })} /></label>
              <button className="primary" onClick={() => run(() => download(`/api/reports/${gid}?${q}`, `G${gid}_report.csv`))}>Export report (CSV)</button>
            </div>
          </div>
        </div>
      )}
      <h3>Path on floor map</h3>
      <FloorMap cameras={cams.data || []} path={path} height={300} />
      <h3>Timeline</h3>
      <Sightings rows={tl} onPlay={(s) => setPlay({ ...s, global_id: gid })} />
      <ClipModal sighting={play} onClose={() => setPlay(null)} />
    </>
  );
}
