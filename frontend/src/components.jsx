import { useEffect, useRef, useState } from "react";
import { Link } from "react-router-dom";
import { api, fmt, media } from "./api";

export function useLoad(fn, deps = []) {
  const [state, set] = useState({ data: null, error: null, loading: true });
  const reload = () => {
    set((s) => ({ ...s, loading: true }));
    return fn().then((data) => set({ data, error: null, loading: false }))
      .catch((e) => set({ data: null, error: e.message, loading: false }));
  };
  useEffect(() => { reload(); }, deps); // eslint-disable-line
  return { ...state, reload };
}

export const Err = ({ msg }) => (msg ? <div className="err">{msg}</div> : null);

export const Status = ({ s }) => <span className={`tag st-${s}`}>{s}</span>;

export function Snap({ src, size = 64, onClick }) {
  return src
    ? <img className="snap" src={media(src)} style={{ height: size * 2, width: size }} onClick={onClick} loading="lazy" />
    : <div className="snap empty" style={{ height: size * 2, width: size }} />;
}

// Plays a sighting clip starting at the moment the person appears (clip has a pre-roll)
export function ClipModal({ sighting, onClose }) {
  const ref = useRef();
  const [err, setErr] = useState(null);
  if (!sighting) return null;
  return (
    <div className="modal" onClick={onClose}>
      <div className="modal-body" onClick={(e) => e.stopPropagation()}>
        <div className="row between">
          <b>G{sighting.global_id} · {sighting.camera || `Camera ${sighting.camera_id}`} · {fmt(sighting.start)}</b>
          <button onClick={onClose}>Close</button>
        </div>
        {sighting.clip && !err ? (
          <video ref={ref} src={media(sighting.clip)} controls autoPlay width="640"
                 onLoadedMetadata={() => { ref.current.currentTime = sighting.clip_offset || 0; }}
                 onError={() => setErr("Clip could not be played")} />
        ) : (
          <div className="err">{err || "Clip not available: it was deleted after the retention period or never recorded."}</div>
        )}
      </div>
    </div>
  );
}

// SVG floor map. Cameras at (map_x, map_y) in a 1000x600 space; optional path; draggable for admins.
export function FloorMap({ cameras, links = [], path = [], onMove, height = 420 }) {
  const svg = useRef();
  const [drag, setDrag] = useState(null);
  const [hasPlan, setHasPlan] = useState(true);
  const pos = Object.fromEntries(cameras.map((c) => [c.camera_id, [c.map_x ?? 50, c.map_y ?? 50]]));
  const toSvg = (e) => {
    const p = svg.current.createSVGPoint();
    p.x = e.clientX; p.y = e.clientY;
    const r = p.matrixTransform(svg.current.getScreenCTM().inverse());
    return [Math.round(Math.min(Math.max(r.x, 0), 1000)), Math.round(Math.min(Math.max(r.y, 0), 600))];
  };
  const pts = path.map((cid) => pos[cid]).filter(Boolean);
  return (
    <svg ref={svg} viewBox="0 0 1000 600" className="floormap" style={{ height }}
         onMouseMove={(e) => drag && setDrag({ ...drag, xy: toSvg(e) })}
         onMouseUp={() => { if (drag) { onMove?.(drag.id, drag.xy); setDrag(null); } }}>
      <defs>
        <marker id="arrow" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="6" markerHeight="6" orient="auto">
          <path d="M0,0 L10,5 L0,10 z" fill="#e5484d" />
        </marker>
      </defs>
      {hasPlan && <image href={media("/api/floorplan")} width="1000" height="600" preserveAspectRatio="xMidYMid meet"
                         onError={() => setHasPlan(false)} opacity="0.6" />}
      {!hasPlan && <rect width="1000" height="600" fill="#f6f7f9" />}
      {links.map((l) => pos[l.cam_a] && pos[l.cam_b] && (
        <g key={l.link_id}>
          <line x1={pos[l.cam_a][0]} y1={pos[l.cam_a][1]} x2={pos[l.cam_b][0]} y2={pos[l.cam_b][1]}
                stroke="#9aa4b2" strokeDasharray="6 4" strokeWidth="2" />
          <text x={(pos[l.cam_a][0] + pos[l.cam_b][0]) / 2} y={(pos[l.cam_a][1] + pos[l.cam_b][1]) / 2 - 6}
                className="maplabel" textAnchor="middle">{l.avg_travel_sec}s</text>
        </g>
      ))}
      {pts.slice(1).map((p, i) => (
        <line key={i} x1={pts[i][0]} y1={pts[i][1]} x2={p[0]} y2={p[1]} stroke="#e5484d" strokeWidth="3"
              markerEnd="url(#arrow)" />
      ))}
      {cameras.map((c) => {
        const [x, y] = drag?.id === c.camera_id ? drag.xy : pos[c.camera_id];
        const visited = path.includes(c.camera_id);
        return (
          <g key={c.camera_id} transform={`translate(${x},${y})`} style={{ cursor: onMove ? "grab" : "default" }}
             onMouseDown={(e) => onMove && setDrag({ id: c.camera_id, xy: toSvg(e) })}>
            <circle r="16" fill={visited ? "#e5484d" : c.status === "online" ? "#30a46c" : "#687076"} />
            <text y="5" textAnchor="middle" fill="#fff" fontSize="14" fontWeight="bold">{c.camera_id}</text>
            <text y="34" textAnchor="middle" className="maplabel">{c.name}</text>
          </g>
        );
      })}
    </svg>
  );
}

export function Sightings({ rows, onPlay, showPerson }) {
  return (
    <table>
      <thead>
        <tr><th></th>{showPerson && <th>Person</th>}<th>Camera</th><th>Start</th><th>End</th><th>Status</th><th>Score</th><th></th></tr>
      </thead>
      <tbody>
        {rows.map((s) => (
          <tr key={s.sighting_id}>
            <td><Snap src={s.snapshot} size={28} /></td>
            {showPerson && <td><Link to={`/persons/${s.global_id}`}>G{s.global_id}</Link></td>}
            <td>{s.camera || `Camera ${s.camera_id}`}</td>
            <td>{fmt(s.start)}</td>
            <td>{fmt(s.end)}</td>
            <td><Status s={s.status} /></td>
            <td>{s.score?.toFixed(2)}</td>
            <td><button onClick={() => onPlay(s)}>▶ Clip</button></td>
          </tr>
        ))}
      </tbody>
    </table>
  );
}

export { api };
