import { StrictMode } from "react";
import { createRoot } from "react-dom/client";
import App from "./App";
import "./styles.css";
import { setNames } from "./util";

// 日本語名（キャラ・バフ）を先に読んでから描画する。読めなくても英語名のまま動く
fetch("/api/names")
  .then((r) => (r.ok ? r.json() : null))
  .then((n) => { if (n) setNames(n); })
  .catch(() => {})
  .finally(() => {
    createRoot(document.getElementById("root")!).render(
      <StrictMode>
        <App />
      </StrictMode>,
    );
  });
