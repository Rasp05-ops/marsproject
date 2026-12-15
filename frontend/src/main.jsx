import React from "react";
import { createRoot } from "react-dom/client";
import App from "./App.jsx";
import "@tabler/icons-webfont/dist/tabler-icons.min.css";
import "./styles.css";

class ErrorBoundary extends React.Component {
  constructor(props) {
    super(props);
    this.state = { hasError: false, error: null, info: null };
  }
  static getDerivedStateFromError(error) {
    return { hasError: true, error };
  }
  componentDidCatch(error, info) {
    this.setState({ info });
  }
  render() {
    if (this.state.hasError) {
      return (
        <div style={{ padding: "40px", color: "#FCA5A5", background: "#7F1D1D", minHeight: "100vh", fontFamily: "monospace" }}>
          <h2>React Application Crashed</h2>
          <p>{this.state.error?.toString()}</p>
          <pre style={{ whiteSpace: "pre-wrap", marginTop: "20px" }}>
            {this.state.info?.componentStack}
          </pre>
        </div>
      );
    }
    return this.props.children;
  }
}

createRoot(document.getElementById("root")).render(
  <React.StrictMode>
    <ErrorBoundary>
      <App />
    </ErrorBoundary>
  </React.StrictMode>
);
