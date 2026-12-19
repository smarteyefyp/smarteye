import { useEffect, useRef, useState } from "react";
import { api } from "../api";
import { ClipModal, Err, Sightings, useLoad } from "../components";

// Stats + live feed of new sightings (polled every 2 s: SRS asks for < 5 s)
export default function Home() {
  const stats = useLoad(() => api("/api/stats"));
  const [rows, setRows] = useState([]);
  const [play, setPlay] = useState(null);
  const [err, setErr] = useState(null);
  const last = useRef(0);
  useEffect(() => {
    let stop = false;
    const tick = async () => {
      try {
        const fresh = await api(`/api/sightings?after_id=${last.current}&limit=50`);
        if (fresh.length) {
          last.current = fresh[0].sighting_id;
          setRows((r) => [...fresh, ...r].slice(0, 50));
          stats.reload();
        }
        setErr(null);
      } catch (e) { setErr(e.message); }
      if (!stop) setTimeout(tick, 2000);
    };
    tick();
    return () => { stop = true; };
  }, []); // eslint-disable-line
  const s = stats.data || {};
  return (
    <>
      <h2>Dashboard</h2>
      <div className="cards">
        <div className="card"><b>{s.persons ?? "–"}</b><span>persons</span></div>
        <div className="card"><b>{s.sightings ?? "–"}</b><span>sightings</span></div>
        <div className="card"><b>{s.uncertain ?? "–"}</b><span>uncertain matches</span></div>
        <div className="card"><b>{s.cameras_online ?? "–"}/{s.cameras ?? "–"}</b><span>cameras online</span></div>
      </div>
      <h3>Latest sightings <span className="muted small">(updates live)</span></h3>
      <Err msg={err || stats.error} />
      <Sightings rows={rows} onPlay={setPlay} showPerson />
      <ClipModal sighting={play} onClose={() => setPlay(null)} />
    </>
  );
}
