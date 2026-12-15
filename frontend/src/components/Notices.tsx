import { useEffect } from "react";
import { useWorkbench } from "../state/controller";

export function Notices() {
  const { state, dispatch } = useWorkbench();

  // Confirmations fade out on their own; warnings and errors stay until dismissed.
  useEffect(() => {
    const timers = state.notices
      .filter((n) => n.tone === "success" || n.tone === "info")
      .map((n) => window.setTimeout(() => dispatch({ type: "dismiss", id: n.id }), 7000));
    return () => {
      for (const t of timers) {
        window.clearTimeout(t);
      }
    };
  }, [state.notices, dispatch]);

  return (
    <div className="notices" aria-live="polite">
      {state.notices.map((n) => (
        <div key={n.id} className={`notice ${n.tone}`} role={n.tone === "error" ? "alert" : "status"} data-testid="notice">
          <div className="notice-text">
            {n.text}
            {n.details !== undefined && n.details.length > 0 && (
              <ul>
                {n.details.slice(0, 8).map((d, i) => (
                  <li key={i}>{d}</li>
                ))}
              </ul>
            )}
          </div>
          <button type="button" className="icon" aria-label="Dismiss" onClick={() => dispatch({ type: "dismiss", id: n.id })}>
            ×
          </button>
        </div>
      ))}
    </div>
  );
}
