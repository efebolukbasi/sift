import { createRoot } from "react-dom/client";
import "@fontsource-variable/geist/index.css";
import "@fontsource-variable/geist-mono/index.css";
import "./tokens.css";
import "./styles.css";
import App from "./App";
createRoot(document.getElementById("root")!).render(<App />);
