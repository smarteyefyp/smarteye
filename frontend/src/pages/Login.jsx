import { useState } from "react";
import { useNavigate } from "react-router-dom";
import { login } from "../api";

export default function Login() {
  const [u, setU] = useState("");
  const [p, setP] = useState("");
  const [err, setErr] = useState(null);
  const nav = useNavigate();
  const submit = async (e) => {
    e.preventDefault();
    try { await login(u, p); nav("/"); } catch (x) { setErr(x.message); }
  };
  return (
    <form className="login" onSubmit={submit}>
      <h1>SmartEye</h1>
      <p className="muted">Multi-camera person tracking</p>
      <input placeholder="Username" value={u} onChange={(e) => setU(e.target.value)} autoFocus />
      <input placeholder="Password" type="password" value={p} onChange={(e) => setP(e.target.value)} />
      {err && <div className="err">{err}</div>}
      <button className="primary">Log in</button>
    </form>
  );
}
