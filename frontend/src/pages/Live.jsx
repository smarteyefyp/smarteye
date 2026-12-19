import { useState } from "react";
import { api, media } from "../api";
import { Err, useLoad } from "../components";

export default function Live() {
  const cams = useLoad(() => api("/api/cameras"));
  const [big, setBig] = useState(null);
  return (
    <>
      <h2>Live view</h2>
      <p className="muted small">Boxes and Global IDs appear while the tracking pipeline is running; otherwise the raw feed is shown.</p>
      <Err msg={cams.error} />
      <div className={big ? "live one" : "live"}>
        {(cams.data || []).filter((c) => !big || c.camera_id === big).map((c) => (
          <figure key={c.camera_id} onClick={() => setBig(big ? null : c.camera_id)}>
            <img src={media(`/api/cameras/${c.camera_id}/stream`)} alt={c.name} />
            <figcaption>{c.name} <span className={`tag st-${c.status}`}>{c.status}</span></figcaption>
          </figure>
        ))}
      </div>
    </>
  );
}
