import React from "react";
import { createRoot } from "react-dom/client";
import { BrowserRouter, Navigate, NavLink, Route, Routes, useNavigate } from "react-router-dom";
import { auth } from "./api";
import "./style.css";
import Login from "./pages/Login";
import Home from "./pages/Home";
import Live from "./pages/Live";
import Persons from "./pages/Persons";
import Person from "./pages/Person";
import Search from "./pages/Search";
import Review from "./pages/Review";
import MapPage from "./pages/MapPage";
import Cameras from "./pages/Cameras";
import Users from "./pages/Users";
import Audit from "./pages/Audit";

// role -> visible pages (SRS: "role limits visible pages")
const PAGES = [
  { path: "/", label: "Dashboard", el: <Home />, roles: ["admin", "operator", "manager"] },
  { path: "/live", label: "Live view", el: <Live />, roles: ["admin", "operator"] },
  { path: "/persons", label: "Persons", el: <Persons />, roles: ["admin", "operator", "manager"] },
  { path: "/search", label: "Search", el: <Search />, roles: ["admin", "operator"] },
  { path: "/review", label: "Review", el: <Review />, roles: ["admin", "operator"] },
  { path: "/map", label: "Floor map", el: <MapPage />, roles: ["admin", "operator", "manager"] },
  { path: "/cameras", label: "Cameras", el: <Cameras />, roles: ["admin"] },
  { path: "/users", label: "Users", el: <Users />, roles: ["admin"] },
  { path: "/audit", label: "Audit log", el: <Audit />, roles: ["admin", "manager"] },
];

function Shell() {
  const a = auth.get();
  const nav = useNavigate();
  if (!a) return <Navigate to="/login" replace />;
  const pages = PAGES.filter((p) => p.roles.includes(a.role));
  return (
    <div className="shell">
      <aside>
        <h1>SmartEye</h1>
        <nav>
          {pages.map((p) => (
            <NavLink key={p.path} to={p.path} end={p.path === "/"}>{p.label}</NavLink>
          ))}
        </nav>
        <div className="who">
          {a.username} <span className="tag">{a.role}</span>
          <button className="link" onClick={() => { auth.clear(); nav("/login"); }}>Log out</button>
        </div>
      </aside>
      <main>
        <Routes>
          {pages.map((p) => <Route key={p.path} path={p.path} element={p.el} />)}
          {pages.some((p) => p.path === "/persons") && <Route path="/persons/:gid" element={<Person />} />}
          <Route path="*" element={<Navigate to="/" replace />} />
        </Routes>
      </main>
    </div>
  );
}

createRoot(document.getElementById("root")).render(
  <BrowserRouter>
    <Routes>
      <Route path="/login" element={<Login />} />
      <Route path="/*" element={<Shell />} />
    </Routes>
  </BrowserRouter>
);
