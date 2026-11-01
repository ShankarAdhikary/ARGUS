import { useEffect, useState } from "react";
import { useLocation, useNavigate } from "react-router-dom";

type WalkthroughStep = {
  label: string;
  title: string;
  description: string;
  route: string;
  action: string;
};

const STEPS: WalkthroughStep[] = [
  {
    label: "01 · Orient",
    title: "Start with the investigation picture",
    description: "Use the dashboard to show open cases, alerts, detected patterns, and the fastest path into the evidence.",
    route: "/",
    action: "Open dashboard",
  },
  {
    label: "02 · Case",
    title: "Move from a lead to a case",
    description: "Open a synthetic case and explain the jurisdiction, priority, assigned officer, entities, and sensitive-case controls.",
    route: "/cases",
    action: "Open cases",
  },
  {
    label: "03 · Timeline",
    title: "Explain what happened, in order",
    description: "Use the case timeline to filter activity by date and officer, then open a source drawer to show the recorded fields behind an event.",
    route: "/cases",
    action: "Choose a case",
  },
  {
    label: "04 · Network",
    title: "Show the connections behind the case",
    description: "Trace people, phones, accounts, and FIRs as a graph. Emphasise that graph relationships are leads to verify, not verdicts.",
    route: "/network",
    action: "Open network",
  },
  {
    label: "05 · Intelligence",
    title: "Explain the detected pattern",
    description: "Open a pattern, review its confidence and supporting signals, and distinguish an analytical hypothesis from source evidence.",
    route: "/patterns",
    action: "Open patterns",
  },
  {
    label: "06 · Accountability",
    title: "Finish with control and auditability",
    description: "Show alerts, access controls, system status, and the audit trail before explaining how the workflow supports human review.",
    route: "/security",
    action: "Open security",
  },
];

export default function DemoWalkthrough() {
  const navigate = useNavigate();
  const location = useLocation();
  const [open, setOpen] = useState(false);
  const [step, setStep] = useState(0);
  const current = STEPS[step];

  useEffect(() => {
    if (!open) return;
    const onKey = (event: KeyboardEvent) => {
      if (event.key === "Escape") setOpen(false);
      if (event.key === "ArrowRight") setStep((value) => Math.min(STEPS.length - 1, value + 1));
      if (event.key === "ArrowLeft") setStep((value) => Math.max(0, value - 1));
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [open]);

  function openStep() {
    navigate(current.route);
    setOpen(false);
  }

  function start() {
    setStep(0);
    setOpen(true);
    navigate(STEPS[0].route);
  }

  if (import.meta.env.VITE_DEMO_MODE !== "true") return null;

  return (
    <>
      <button type="button" className="demo-walkthrough-trigger" onClick={start}>
        <span aria-hidden="true">▶</span> Demo guide
      </button>
      {open && (
        <div className="demo-walkthrough-backdrop" role="presentation" onClick={() => setOpen(false)}>
          <section className="demo-walkthrough" role="dialog" aria-modal="true" aria-labelledby="demo-guide-title" onClick={(event) => event.stopPropagation()}>
            <div className="demo-walkthrough-top">
              <span className="eyebrow">Hackathon presentation flow</span>
              <button type="button" className="link-btn" onClick={() => setOpen(false)}>Close</button>
            </div>
            <div className="demo-progress" aria-label={`Step ${step + 1} of ${STEPS.length}`}>
              {STEPS.map((item, index) => <span key={item.label} className={index <= step ? "demo-progress-active" : ""} />)}
            </div>
            <p className="demo-step-label">{current.label}</p>
            <h2 id="demo-guide-title">{current.title}</h2>
            <p className="demo-walkthrough-copy">{current.description}</p>
            <p className="demo-current-route">Current view: <code>{location.pathname}</code></p>
            <div className="demo-walkthrough-actions">
              <button type="button" className="secondary" disabled={step === 0} onClick={() => setStep((value) => value - 1)}>Previous</button>
              <button type="button" className="primary" onClick={openStep}>{current.action} →</button>
              <button type="button" className="link-btn" disabled={step === STEPS.length - 1} onClick={() => setStep((value) => value + 1)}>Next</button>
            </div>
            <p className="hint">Use the arrow keys to move through the guide. Close this panel to interact with the current screen.</p>
          </section>
        </div>
      )}
    </>
  );
}
