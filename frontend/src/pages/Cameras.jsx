import { useState } from "react";
import { api } from "../api";
import { Err, useLoad } from "../components";

const EMPTY = { name: "", rtsp_url: "", map_x: 500, map_y: 300, location_id: null, status: "offline" };

export default function Cameras() {
  const cams = useLoad(() => api("/api/cameras"));
  const [edit, setEdit] = useState(null); // null | {camera_id?, ...fields}
  const [err, setErr] = useState(null);
  const run = async (fn) => { setErr(null); try { await fn(); } catch (e) { setErr(e.message); } };
  const save = () => run(async () => {
    const { camera_id, ...body } = edit;
    body.map_x = +body.map_x; body.map_y = +body.map_y;
    await api(camera_id ? `/api/cameras/${camera_id}` : "/api/cameras", { method: camera_id ? "PUT" : "POST", json: body });
    setEdit(null); cams.reload();
  });
  return (
    <>
      <h2>Cameras</h2>
      <p className="muted small">The tracking pipeline reads its camera list from config/config.yaml.</p>
      <Err msg={cams.error || err} />
      <table>
        <thead><tr><th>ID</th><th>Name</th><th>Source</th><th>Map (x, y)</th><th>Status</th><th></th></tr></thead>
        <tbody>
          {(cams.data || []).map((c) => (
            <tr key={c.camera_id}>
              <td>{c.camera_id}</td><td>{c.name}</td><td className="mono small">{c.rtsp_url}</td>
              <td>{c.map_x}, {c.map_y}</td><td><span className={`tag st-${c.status}`}>{c.status}</span></td>
              <td>
                <button onClick={() => setEdit({ ...c })}>Edit</button>{" "}
                <button className="danger" onClick={() => confirm(`Delete ${c.name}?`) && run(async () => { await api(`/api/cameras/${c.camera_id}`, { method: "DELETE" }); cams.reload(); })}>Delete</button>
              </td>
            </tr>
          ))}
        </tbody>
      </table>
      <button className="primary" onClick={() => setEdit({ ...EMPTY })}>+ Add camera</button>
      {edit && (
        <div className="box form">
          <h3>{edit.camera_id ? `Edit camera ${edit.camera_id}` : "New camera"}</h3>
          {[["name", "Name"], ["rtsp_url", "RTSP URL or video file"], ["map_x", "Map X (0–1000)"], ["map_y", "Map Y (0–600)"]].map(([k, lbl]) => (
            <label key={k}>{lbl}<input value={edit[k] ?? ""} onChange={(e) => setEdit({ ...edit, [k]: e.target.value })} /></label>
          ))}
          <label>Status<select value={edit.status} onChange={(e) => setEdit({ ...edit, status: e.target.value })}>
            {["online", "offline", "disabled"].map((s) => <option key={s}>{s}</option>)}
          </select></label>
          <div className="row"><button className="primary" onClick={save}>Save</button><button onClick={() => setEdit(null)}>Cancel</button></div>
        </div>
      )}
    </>
  );
}
