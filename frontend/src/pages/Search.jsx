import { useEffect, useState } from "react";
import { Link, useSearchParams } from "react-router-dom";
import { api, fmt } from "../api";
import { Err, Snap } from "../components";

// FR-17 search by photo, FR-18 search from a sighting picked in a feed/timeline
export default function Search() {
  const [params] = useSearchParams();
  const [file, setFile] = useState(null);
  const [preview, setPreview] = useState(null);
  const [sid, setSid] = useState(params.get("sighting") || "");
  const [res, setRes] = useState(null);
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState(null);
  const go = async (bySighting) => {
    const form = new FormData();
    if (bySighting) form.append("sighting_id", sid); else form.append("image", file);
    form.append("top_k", 12);
    setBusy(true); setErr(null);
    try { setRes(await api("/api/search", { method: "POST", form })); } catch (e) { setErr(e.message); }
    setBusy(false);
  };
  useEffect(() => { if (params.get("sighting")) go(true); }, []); // eslint-disable-line
  return (
    <>
      <h2>Search</h2>
      <div className="row top">
        <div className="box">
          <h3>By photo</h3>
          <input type="file" accept="image/*" onChange={(e) => {
            const f = e.target.files[0]; setFile(f); setPreview(f && URL.createObjectURL(f));
          }} />
          {preview && <img src={preview} className="preview" />}
          <button className="primary" disabled={!file || busy} onClick={() => go(false)}>Search photo</button>
        </div>
        <div className="box">
          <h3>By sighting ID</h3>
          <input value={sid} onChange={(e) => setSid(e.target.value.replace(/\D/g, ""))} placeholder="Sighting ID" />
          <button className="primary" disabled={!sid || busy} onClick={() => go(true)}>Search sighting</button>
        </div>
      </div>
      {busy && <p className="muted">Searching… (first search loads the models, ~10 s)</p>}
      <Err msg={err} />
      {res && (res.length ? (
        <div className="grid">
          {res.map((r, i) => (
            <Link key={r.global_id} to={`/persons/${r.global_id}`} className="pcard">
              <Snap src={r.snapshot} size={70} />
              <b>#{i + 1} G{r.global_id}{r.label ? ` · ${r.label}` : ""}</b>
              <span className="small">similarity {r.score.toFixed(2)}</span>
              <span className="small muted">{r.sightings} sightings · {fmt(r.last_seen)}</span>
            </Link>
          ))}
        </div>
      ) : <p>No persons in the gallery yet.</p>)}
    </>
  );
}
