import { StrictMode } from "react";
import { createRoot } from "react-dom/client";
import { ProfilePicker } from "./ProfilePicker";
import "./index.css";

createRoot(document.getElementById("root")!).render(
  <StrictMode>
    <ProfilePicker />
  </StrictMode>,
);
