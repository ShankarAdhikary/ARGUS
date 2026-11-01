import { useEffect, useState } from "react";
import { useNavigate } from "react-router-dom";

type DemoScenario = {
  id: string;
  label: string;
  mission: string;
  detail: string;
  anchor: string;
  route: string;
  action: string;
};

const SCENARIOS: DemoScenario[] = [
  {
    id: "financial-layering",
    label: "Financial layering",
    mission: "Trace structured transfers across linked accounts.",
    detail: "Start with the detected pattern, verify the supporting entities, then open the related case.",
    anchor: "Alpha Holdings",
    route: "/patterns",
    action: "Open patterns",
  },
  {
    id: "coordination-network",
    label: "Coordination network",
    mission: "Map the phones and people connecting a wider network.",
    detail: "Use the graph to move from a high-volume phone to the entities and records behind it.",
    anchor: "9999988888",
    route: "/network",
    action: "Open network",
  },
  {
    id: "trafficking-risk",
    label: "Trafficking-risk triage",
    mission: "Prioritise a synthetic exploitation lead for human review.",
    detail: "Review the confidence, women-safety signal, and source context before escalating anything.",
    anchor: "Vikram Singh",
    route: "/patterns",
    action: "Review leads",
  },
];

const STORAGE_KEY = "argus.demo.scenario";

function readScenario(): DemoScenario {
  const saved = window.localStorage.getItem(STORAGE_KEY);
  return SCENARIOS.find((scenario) => scenario.id === saved) ?? SCENARIOS[0];
}

export default function DemoScenario() {
  const navigate = useNavigate();
  const [selected, setSelected] = useState<DemoScenario>(readScenario);

  useEffect(() => {
    window.localStorage.setItem(STORAGE_KEY, selected.id);
  }, [selected]);

  function openAnchor() {
    navigate(`/search?q=${encodeURIComponent(selected.anchor)}`);
  }

  return (
    <section className="demo-scenario" aria-labelledby="demo-scenario-title">
      <div className="demo-scenario-heading">
        <div>
          <span className="section-label">Presentation lens</span>
          <h2 id="demo-scenario-title">Choose a demo scenario</h2>
        </div>
        <span className="demo-scenario-badge">Synthetic data</span>
      </div>
      <label className="demo-scenario-select">
        <span className="sr-only">Demo scenario</span>
        <select
          value={selected.id}
          onChange={(event) => {
            const next = SCENARIOS.find((scenario) => scenario.id === event.target.value);
            if (next) setSelected(next);
          }}
        >
          {SCENARIOS.map((scenario) => <option key={scenario.id} value={scenario.id}>{scenario.label}</option>)}
        </select>
      </label>
      <p className="demo-scenario-mission">{selected.mission}</p>
      <p className="hint">{selected.detail}</p>
      <div className="demo-scenario-meta">
        <span>Anchor: <strong>{selected.anchor}</strong></span>
        <div className="demo-scenario-actions">
          <button type="button" className="link-btn" onClick={openAnchor}>Search anchor</button>
          <button type="button" className="secondary" onClick={() => navigate(selected.route)}>{selected.action} →</button>
        </div>
      </div>
      <p className="demo-scenario-note">This changes the presentation path only. It never changes or implies a change to source records.</p>
    </section>
  );
}
