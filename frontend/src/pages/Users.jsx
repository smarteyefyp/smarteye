import { useState } from "react";
import { api } from "../api";
import { Err, useLoad } from "../components";

const ROLES = ["admin", "operator", "manager"];

export default function Users() {
  const users = useLoad(() => api("/api/users"));
  const [n, setN] = useState({ username: "", password: "", role: "operator" });
  const [err, setErr] = useState(null);
  const run = async (fn) => { setErr(null); try { await fn(); users.reload(); } catch (e) { setErr(e.message); } };
  const patch = (id, json) => run(() => api(`/api/users/${id}`, { method: "PATCH", json }));
  return (
    <>
      <h2>Users</h2>
      <Err msg={users.error || err} />
      <table>
        <thead><tr><th>ID</th><th>Username</th><th>Role</th><th>Active</th><th></th></tr></thead>
        <tbody>
          {(users.data || []).map((u) => (
            <tr key={u.user_id} className={u.is_active ? "" : "muted"}>
              <td>{u.user_id}</td><td>{u.username}</td>
              <td><select value={u.role} onChange={(e) => patch(u.user_id, { role: e.target.value })}>
                {ROLES.map((r) => <option key={r}>{r}</option>)}
              </select></td>
              <td>{u.is_active ? "yes" : "disabled"}</td>
              <td>
                <button onClick={() => patch(u.user_id, { is_active: !u.is_active })}>{u.is_active ? "Disable" : "Enable"}</button>{" "}
                <button onClick={() => { const p = prompt(`New password for ${u.username} (min 8 chars)`); if (p) patch(u.user_id, { password: p }); }}>Reset password</button>
              </td>
            </tr>
          ))}
          <tr>
            <td></td>
            <td><input placeholder="username" value={n.username} onChange={(e) => setN({ ...n, username: e.target.value })} /></td>
            <td><select value={n.role} onChange={(e) => setN({ ...n, role: e.target.value })}>{ROLES.map((r) => <option key={r}>{r}</option>)}</select></td>
            <td><input type="password" placeholder="password (8+)" value={n.password} onChange={(e) => setN({ ...n, password: e.target.value })} /></td>
            <td><button className="primary" onClick={() => run(async () => { await api("/api/users", { method: "POST", json: n }); setN({ username: "", password: "", role: "operator" }); })}>Add user</button></td>
          </tr>
        </tbody>
      </table>
    </>
  );
}
