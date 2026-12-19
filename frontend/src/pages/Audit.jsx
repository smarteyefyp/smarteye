import { useState } from "react";
import { api, fmt } from "../api";
import { Err, useLoad } from "../components";

const ACTIONS = ["", "login", "login_failed", "search", "export", "confirm_match", "merge", "label", "create_user",
  "update_user", "camera_add", "camera_update", "camera_delete", "link_upsert", "link_delete", "retention"];

export default function Audit() {
  const [action, setAction] = useState("");
  const [page, setPage] = useState(0);
  const logs = useLoad(() => api(`/api/audit-logs?limit=100&offset=${page * 100}${action ? `&action=${action}` : ""}`), [action, page]);
  return (
    <>
      <h2>Audit log</h2>
      <div className="row">
        <select value={action} onChange={(e) => { setPage(0); setAction(e.target.value); }}>
          {ACTIONS.map((a) => <option key={a} value={a}>{a || "all actions"}</option>)}
        </select>
        <button disabled={!page} onClick={() => setPage(page - 1)}>‹ Newer</button>
        <button disabled={(logs.data || []).length < 100} onClick={() => setPage(page + 1)}>Older ›</button>
      </div>
      <Err msg={logs.error} />
      <table>
        <thead><tr><th>Time</th><th>User</th><th>Action</th><th>Details</th></tr></thead>
        <tbody>
          {(logs.data || []).map((l) => (
            <tr key={l.log_id}><td>{fmt(l.timestamp)}</td><td>{l.user_id ?? "system"}</td><td>{l.action}</td>
              <td className="mono small">{l.details ? JSON.stringify(l.details) : ""}</td></tr>
          ))}
        </tbody>
      </table>
    </>
  );
}
