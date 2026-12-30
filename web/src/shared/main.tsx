// The chat with one agent for other people. It has no token, and shares only looks with the page of agent-dock.
import { StrictMode } from "react"
import { createRoot } from "react-dom/client"

import "../index.css"
import { SharedChat } from "./chat"

createRoot(document.getElementById("root")!).render(
  <StrictMode>
    <SharedChat />
  </StrictMode>
)
