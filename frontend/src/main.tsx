import React from "react";
import ReactDOM from "react-dom/client";
import { MotionConfig } from "motion/react";
import RootApp from "./RootApp";
import Toaster from "./components/smoothui/toast";
import "./index.css";

ReactDOM.createRoot(document.getElementById("root")!).render(
  <React.StrictMode>
    <MotionConfig reducedMotion="user">
      <Toaster limit={4} timeout={4000}>
        <RootApp />
      </Toaster>
    </MotionConfig>
  </React.StrictMode>
);
