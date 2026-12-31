import React from "react";
import ReactDOM from "react-dom/client";
import App from "./App";
import { recall } from "./lib/hooks";
import "./index.css";

// Set before the first paint. The older key only ever held “light” or “dark”.
const saved = (recall("zell-look") ?? recall("zell-theme") ?? "").replace(
  /"/g,
  "",
);
const look =
  saved ||
  (matchMedia("(prefers-color-scheme: dark)").matches ? "dark" : "light");
document.documentElement.classList.toggle("dark", look !== "light");
document.documentElement.classList.toggle("blueprint", look === "blueprint");

console.log(
  "%cZELL%c Run a society twice. Change one thing.\nPress ? for shortcuts. The rest is for you to find.",
  "font:600 20px sans-serif;color:#f04a12",
  "font:14px sans-serif;margin-left:8px",
);

ReactDOM.createRoot(document.getElementById("root")!).render(
  <React.StrictMode>
    <App />
  </React.StrictMode>,
);
