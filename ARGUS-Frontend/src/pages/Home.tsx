import { Link } from "react-router-dom";
import { usePageTitle } from "../lib/usePageTitle";

const STEPS = [
  { n: "01", title: "Bring records together", desc: "Add FIRs and other supported records to the workspace." },
  { n: "02", title: "Trace a lead", desc: "Search entities, explore connections and inspect source records." },
  { n: "03", title: "Build the case", desc: "Save findings, add notes and prepare a reviewable report." },
];

function NetworkArt() {
  const nodes = [
    [230, 60], [120, 120], [340, 110], [70, 230], [210, 190], [330, 240], [150, 320], [290, 350], [400, 180], [40, 120],
  ];
  const edges = [[0, 1], [0, 2], [0, 4], [1, 3], [1, 4], [2, 5], [2, 8], [4, 5], [4, 6], [5, 7], [6, 7], [3, 6], [9, 1], [8, 5]];
  return (
    <svg viewBox="0 0 440 400" role="img" aria-label="Illustration of a network graph" className="home-art">
      {edges.map(([a, b], i) => (
        <line key={i} x1={nodes[a][0]} y1={nodes[a][1]} x2={nodes[b][0]} y2={nodes[b][1]} className={i % 4 === 0 ? "art-edge dashed" : "art-edge"} />
      ))}
      {nodes.map(([x, y], i) => (
        <g key={i}>
          {i === 4 && <circle cx={x} cy={y} r="26" className="art-halo" />}
          <circle cx={x} cy={y} r={i === 4 ? 12 : i % 3 === 0 ? 8 : 6} className={i === 4 ? "art-node hub" : i % 3 === 0 ? "art-node phone" : "art-node"} />
        </g>
      ))}
    </svg>
  );
}

export default function Home() {
  usePageTitle("");
  return (
    <div className="home">
      <header className="home-bar">
        <Link to="/" className="home-brand" aria-label="ARGUS home">
          <span className="home-logo" aria-hidden="true" />
          <span>ARGUS</span>
        </Link>
        <nav className="home-nav" aria-label="Sections">
          <a href="#workflow">Workflow</a>
          <Link to="/login" className="home-signin">Sign in</Link>
        </nav>
      </header>

      <main className="home-main">
      <section className="home-hero">
        <div className="home-hero-text">
          <span className="home-eyebrow">ARGUS / INVESTIGATION WORKSPACE</span>
          <h1>See the network<br />{" "}behind the case.</h1>
          <p className="home-lede">
            Search records, trace connections and keep every finding tied to its source.
          </p>
          <div className="home-cta">
            <Link to="/login" className="home-btn primary">Open workspace <span aria-hidden="true">↗</span></Link>
            <a href="#workflow" className="home-btn">View workflow</a>
          </div>
          <p className="home-note">For authorised investigators and analysts.</p>
        </div>
        <NetworkArt />
      </section>

      <section id="workflow" className="home-section">
        <span className="home-eyebrow">Workflow</span>
        <h2>From record to report</h2>
        <ol className="home-steps">
          {STEPS.map((s) => (
            <li key={s.n}>
              <span className="home-step-n">{s.n}</span>
              <h3>{s.title}</h3>
              <p>{s.desc}</p>
            </li>
          ))}
        </ol>
      </section>
      </main>

      <footer className="home-foot">
        Analytical leads require source verification. Access is restricted to authorised users and recorded in the audit log.
      </footer>
    </div>
  );
}
