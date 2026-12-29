import { useEffect, useState } from "react";

import { fetchHealth, type Health } from "../api/health";

export function HomePage() {
  const [health, setHealth] = useState<Health>();
  const [failed, setFailed] = useState(false);

  useEffect(() => {
    const controller = new AbortController();
    fetchHealth(controller.signal)
      .then(setHealth)
      .catch(() => {
        if (!controller.signal.aborted) setFailed(true);
      });
    return () => controller.abort();
  }, []);

  return (
    <section>
      <h1>System status</h1>
      <p role="status">{message(health, failed)}</p>
    </section>
  );
}

function message(health: Health | undefined, failed: boolean): string {
  if (failed) return "Cannot reach the API. Check that the backend is running.";
  if (!health) return "Checking the API…";
  if (health.status === "ok") return `API is healthy (version ${health.version}).`;
  return "The API is running, but it cannot reach the database.";
}
