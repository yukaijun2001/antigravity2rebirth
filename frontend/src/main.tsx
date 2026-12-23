import React from "react";
import ReactDOM from "react-dom/client";
import { MotionConfig } from "motion/react";
import App from "./App";
import Toaster from "./components/smoothui/toast";
import "./index.css";

ReactDOM.createRoot(document.getElementById("root")!).render(
  <React.StrictMode>
    <MotionConfig reducedMotion="user">
      <Toaster limit={4} timeout={4000}>
        <App />
      </Toaster>
    </MotionConfig>
  </React.StrictMode>
);
