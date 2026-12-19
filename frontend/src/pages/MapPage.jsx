import { useState } from "react";
import { api, auth } from "../api";
import { Err, FloorMap, useLoad } from "../components";

const camBody = ({ name, rtsp_url, map_x, map_y, location_id, status }) => ({ name, rtsp_url, map_x, map_y, location_id, status });

// Admin places cameras on the floor plan and links neighbours with travel times
export default function MapPage() {
  const admin = auth.get()?.role === "admin";
  const cams = useLoad(() => api("/api/cameras"));
  const links = useLoad(() => api("/api/camera-links"));
  const [l, setL] = useState({ cam_a: "", cam_b: "", avg_travel_sec: 10, max_travel_sec: 60 });
  const [err, setErr] = useState(null);
  const [v, setV] = useState(0); // bump to reload the floor plan image
  const run = async (fn) => { setErr(null); try { await fn(); } catch (e) { setErr(e.message); } };
  const move = (id, [x, y]) => run(async () => {
    const c = cams.data.find((c) => c.camera_id === id);
    await api(`/api/cameras/${id}`, { method: "PUT", json: camBody({ ...c, map_x: x, map_y: y }) });
    cams.reload();
  });
  return (
    <>
      <h2>Floor map</h2>
      {admin && <p className="muted small">Drag cameras to place them. Dashed lines are links with average travel time.</p>}
      <Err msg={cams.error || links.error || err} />
      <FloorMap key={v} cameras={cams.data || []} links={links.data || []} onMove={admin ? move : null} />
      {admin && (
        <>
          <div className="row">
            <label>Floor plan image <input type="file" accept="image/*" onChange={(e) => run(async () => {
              const form = new FormData(); form.append("image", e.target.files[0]);
              await api("/api/floorplan", { method: "POST", form }); setV(v + 1);
            })} /></label>
          </div>
          <h3>Camera links</h3>
          <table>
            <thead><tr><th>Camera A</th><th>Camera B</th><th>Avg travel (s)</th><th>Max travel (s)</th><th></th></tr></thead>
            <tbody>
              {(links.data || []).map((k) => (
                <tr key={k.link_id}>
                  <td>{k.cam_a}</td><td>{k.cam_b}</td><td>{k.avg_travel_sec}</td><td>{k.max_travel_sec}</td>
                  <td><button className="danger" onClick={() => run(async () => { await api(`/api/camera-links/${k.link_id}`, { method: "DELETE" }); links.reload(); })}>Delete</button></td>
                </tr>
              ))}
              <tr>
                {["cam_a", "cam_b"].map((k) => (
                  <td key={k}><select value={l[k]} onChange={(e) => setL({ ...l, [k]: +e.target.value })}>
                    <option value="">–</option>
                    {(cams.data || []).map((c) => <option key={c.camera_id} value={c.camera_id}>{c.camera_id} · {c.name}</option>)}
                  </select></td>
                ))}
                {["avg_travel_sec", "max_travel_sec"].map((k) => (
                  <td key={k}><input type="number" min="0" value={l[k]} style={{ width: 80 }} onChange={(e) => setL({ ...l, [k]: +e.target.value })} /></td>
                ))}
                <td><button className="primary" onClick={() => run(async () => { await api("/api/camera-links", { method: "POST", json: l }); links.reload(); })}>Add / update</button></td>
              </tr>
            </tbody>
          </table>
        </>
      )}
    </>
  );
}
