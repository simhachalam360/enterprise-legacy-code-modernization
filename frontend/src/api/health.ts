export interface Health {
  status: "ok" | "error";
  database: "ok" | "error";
  version: string;
}

export async function fetchHealth(signal: AbortSignal): Promise<Health> {
  const response = await fetch("/health", { signal });
  // The API answers 503 with the same body when the database is down.
  if (!response.ok && response.status !== 503) {
    throw new Error(`The API answered with status ${response.status}`);
  }
  return (await response.json()) as Health;
}
