import { useCallback, useEffect, useState } from "react";
import { health } from "../lib/api";

type Check = { label: string; ok: boolean; detail: string };

export default function DemoReadiness() {
  const [checks, setChecks] = useState<Check[]>([
    { label: "Synthetic-data boundary", ok: true, detail: "Demo mode is active; records are synthetic." },
  ]);
  const [loading, setLoading] = useState(true);
  const [checkedAt, setCheckedAt] = useState("");

  const refresh = useCallback(async () => {
    setLoading(true);
    try {
      const result = await health();
      const dependencies = Object.entries(result.dependencies);
      setChecks([
        { label: "Synthetic-data boundary", ok: true, detail: "Demo mode is active; records are synthetic." },
        ...dependencies.map(([name, ok]) => ({
          label: name.replace(/_/g, " "),
          ok,
          detail: ok ? "Ready" : "Unavailable — do not start the walkthrough.",
        })),
      ]);
      setCheckedAt(new Date().toLocaleTimeString());
    } catch (error) {
      setChecks([
        { label: "Synthetic-data boundary", ok: true, detail: "Demo mode is active; records are synthetic." },
        { label: "ARGUS API", ok: false, detail: error instanceof Error ? error.message : "Health check failed." },
      ]);
      setCheckedAt(new Date().toLocaleTimeString());
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => { void refresh(); }, [refresh]);

  const healthy = checks.every((check) => check.ok);

  return (
    <section className={`demo-readiness ${healthy ? "demo-readiness-ok" : "demo-readiness-warning"}`} aria-labelledby="demo-readiness-title">
      <div className="demo-readiness-heading">
        <div>
          <span className="section-label">Operator check</span>
          <h2 id="demo-readiness-title">Demo readiness</h2>
        </div>
        <button type="button" className="link-btn" onClick={() => void refresh()} disabled={loading}>
          {loading ? "Checking…" : "Recheck"}
        </button>
      </div>
      <p className="demo-readiness-summary">
        {healthy ? "The presentation path is ready." : "One or more services are unavailable. Pause the walkthrough and recover the stack first."}
        {checkedAt && <span> Last checked {checkedAt}.</span>}
      </p>
      <ul className="demo-readiness-list">
        {checks.map((check) => (
          <li key={check.label}>
            <span className={`demo-readiness-dot ${check.ok ? "ok" : "bad"}`} aria-hidden="true" />
            <span><strong>{check.label}</strong><small>{check.detail}</small></span>
          </li>
        ))}
      </ul>
      {!healthy && <p className="demo-readiness-recovery">Recovery path: check <code>docker compose logs api nginx</code>, restore the stack, then select Recheck.</p>}
    </section>
  );
}
