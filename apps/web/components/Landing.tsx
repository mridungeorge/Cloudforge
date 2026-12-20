"use client";

import { gsap } from "gsap";
import { ScrollTrigger } from "gsap/ScrollTrigger";
import Link from "next/link";
import { useEffect, useRef, type CSSProperties } from "react";
import figures from "@/lib/landing-figures.json";
import {
  CLOUD_ROWS,
  downtime,
  LINES,
  listOf,
  meterPct,
  money,
  STATIONS,
  ZONES,
  type Figures,
} from "@/lib/landing";

const F = figures as Figures;
const ROWS = CLOUD_ROWS(F);
const LEAD = F.clouds.aws ?? Object.values(F.clouds)[0]!;
const ACCENT = ["var(--lp-ink)", "var(--lp-blue)", "var(--lp-soft)"];
const CHECKERS = ["terraform validate", "TFLint", "Checkov", "Trivy", "Conftest", "ansible-lint"];
const PROMISES = [
  {
    colour: "var(--lp-red)",
    promise: "The model never writes a price or a line of Terraform",
    proof: "Prices and SLAs come from engines, HCL and YAML from catalogue templates. The model only calls them.",
  },
  {
    colour: "var(--lp-blue)",
    promise: "Every figure carries its source",
    proof: "Each cost line names its published price and fetch date. Each SLA names its document.",
  },
  {
    colour: "var(--lp-amber)",
    promise: "Prices are checked every day",
    proof: "A daily watcher proposes price changes as a pull request for review. Nothing updates silently.",
  },
  {
    colour: "var(--lp-green)",
    promise: "Nothing is deployed for you",
    proof: "No cloud credentials are stored and apply never runs. You ship the bundle through your pipeline.",
  },
];
const AI = F.ai;
const AI_SAMPLE = AI.sample;
const AI_FEATURES = [
  {
    colour: "var(--lp-blue)",
    title: "Priced on each platform, gaps left visible",
    proof: `Token and service costs from list prices on ${listOf(AI.lenses)}. A part with no published price is marked unpriced, never guessed.`,
  },
  {
    colour: "var(--lp-red)",
    title: `Reviewed against ${AI.rules} rules`,
    proof: "Quality, safety, privacy, cost and latency findings, each with a fix. Your priorities can raise a finding, never switch a protection off.",
  },
  {
    colour: "var(--lp-amber)",
    title: "Quality measured, not promised",
    proof: "Every design carries an eval suite. A live run’s result is attached as evidence; the model never predicts accuracy.",
  },
  {
    colour: "var(--lp-green)",
    title: "A starter project, and somewhere to run it",
    proof: "Export a Python project with prompts, guardrails and evals, checked before download. Host it as a linked cloud design on AWS, Azure or Google Cloud.",
  },
];
const ASK = `A web shop for customers in Australia. It has to stay up ${F.target_pct}% of the time.`;
const FETCHED = F.prices_fetched
  ? new Date(`${F.prices_fetched}T12:00:00Z`).toLocaleDateString("en-AU", {
      day: "numeric",
      month: "long",
      year: "numeric",
    })
  : "recently";

function Tick() {
  return (
    <svg width="16" height="16" viewBox="0 0 16 16" aria-hidden="true">
      <path d="M3 8.5l3 3 7-7" fill="none" stroke="currentColor" strokeWidth="2.4" />
    </svg>
  );
}

function MetroMap() {
  return (
    <svg
      id="lp-map"
      viewBox="0 0 1000 540"
      role="img"
      aria-label="The sample design as a metro map: traffic runs from the internet through DNS, CDN and WAF in the public subnet, to the load balancer and web servers in the app subnet, to the database and cache in the data subnet. Storage, backups, monitoring, NAT egress and firewall rules sit on the platform line."
    >
      {ZONES.map((z) => (
        <g key={z.label}>
          <rect x="110" y={z.y} width="880" height={z.h} rx="14" fill={z.colour} fillOpacity=".08" />
          <text className="zone-l" x="976" y={z.y + 26} textAnchor="end">
            {z.label}
          </text>
        </g>
      ))}
      {LINES.map((l) => (
        <path key={`ghost-${l.d}`} d={l.d} fill="none" stroke={l.colour} strokeOpacity=".14"
          strokeWidth="16" strokeLinecap="round" strokeLinejoin="round" />
      ))}
      {LINES.map((l) => (
        <path key={l.d} className="ln" d={l.d} fill="none" stroke={l.colour} strokeWidth="16"
          strokeLinecap="round" strokeLinejoin="round" />
      ))}
      {STATIONS.filter((s) => s.flagged).map((s) => (
        <circle key={`flag-${s.id}`} className={`flag${s.minor ? " minor" : ""}`} cx={s.x} cy={s.y} r="26" />
      ))}
      {STATIONS.map((s) => (
        <g key={s.id} className={`st${s.minor ? " minor" : ""}`} data-line={s.line} data-id={s.id}>
          <circle cx={s.x} cy={s.y} r={s.end ? 14 : 11} />
          <text x={s.x} y={s.above ? s.y - 26 : s.y + 42} textAnchor="middle">
            {s.name}
          </text>
        </g>
      ))}
    </svg>
  );
}

/** Scroll story: each step fades in, the line draws, figures count up. Skipped entirely when
 * the visitor prefers reduced motion; the page then reads top to bottom with every figure. */
function play(root: HTMLElement): () => void {
  if (matchMedia("(prefers-reduced-motion: reduce)").matches) return () => {};
  gsap.registerPlugin(ScrollTrigger);
  root.classList.add("anim");
  const q = <T extends Element>(s: string) => [...root.querySelectorAll<T>(s)];
  const ctx = gsap.context(() => {
    const words = q<HTMLSpanElement>(".words span");
    const paths = q<SVGPathElement>(".ln");
    for (const p of paths) {
      const n = p.getTotalLength();
      p.style.strokeDasharray = `${n}`;
      p.style.strokeDashoffset = `${n}`;
    }
    const stations = q<SVGGElement>(".st").filter((s) => s.dataset.id !== "internet");
    gsap.set(stations, { scale: 0, transformOrigin: "50% 50%" });
    gsap.set(words, { opacity: 0.12 });
    gsap.set(".card .bar i, .meter i", { scaleX: 0 });
    gsap.set(".checks li", { opacity: 0, y: 8 });

    const steps = q<HTMLLIElement>(".steps li");
    const tl = gsap.timeline({
      defaults: { ease: "none" },
      scrollTrigger: {
        trigger: ".story",
        start: "top top",
        end: "bottom bottom",
        scrub: 0.7,
        onUpdate: (s) => {
          const k = Math.min(3, Math.floor((s.progress - 0.1) / 0.215));
          steps.forEach((li, i) => li.classList.toggle("on", s.progress > 0.1 && i === k));
        },
      },
    });
    const show = (el: string, at: number) =>
      tl.fromTo(el, { autoAlpha: 0, y: 24 },
        { autoAlpha: 1, y: 0, duration: 0.6, ease: "power3.out" }, at);
    const hide = (el: string, at: number) =>
      tl.to(el, { autoAlpha: 0, y: -16, duration: 0.4, ease: "power2.in" }, at);

    hide(".p0", 1);
    show(".p1", 1.3);
    tl.to(words, { opacity: 1, stagger: 0.06, duration: 0.2 }, 1.5);
    const draw = [[0.8, 2], [0.6, 2.8], [0.3, 3.4], [0.9, 3.3]];
    paths.forEach((p, i) => tl.to(p, { strokeDashoffset: 0, duration: draw[i][0] }, draw[i][1]));
    [2.1, 2.85, 3.45, 3.4].forEach((at, line) =>
      tl.to(stations.filter((s) => Number(s.dataset.line) === line),
        { scale: 1, stagger: 0.15, duration: 0.25, ease: "power3.out" }, at),
    );

    hide(".p1", 4.6);
    show(".p2", 4.9);
    show(".cost", 5);
    // The map steps back while a card is in front of it, so the overlap reads as layers.
    tl.to("#lp-map", { opacity: 0.4, scale: 0.97, transformOrigin: "0% 50%", duration: 0.5 }, 5);
    tl.to(".cost .bar i", { scaleX: 1, stagger: 0.2, duration: 0.8, ease: "power2.out" }, 5.3);
    q<HTMLElement>(".cost .v[data-to]").forEach((el, i) => {
      const n = { v: 0 };
      tl.to(n, { v: Number(el.dataset.to), duration: 0.9, ease: "power2.out",
        onUpdate: () => { el.textContent = money(n.v); } }, 5.3 + i * 0.2);
    });

    hide(".p2", 6.8);
    hide(".cost", 6.8);
    show(".p3", 7.1);
    show(".avail", 7.2);
    tl.to("#lp-map", { opacity: 0.75, duration: 0.4 }, 7.8);
    tl.to(".meter i", { scaleX: 1, duration: 0.8, ease: "power2.out" }, 7.5);
    const big = root.querySelector<HTMLElement>(".avail .big")!;
    const pct = { v: 99 };
    const to = Number(LEAD.availability_pct);
    tl.to(pct, { v: to, duration: 0.8, ease: "power2.out",
      onUpdate: () => { big.textContent = `${pct.v.toFixed(2)}%`; } }, 7.5);
    tl.fromTo(".flag", { opacity: 0, scale: 0.4, transformOrigin: "50% 50%" },
      { opacity: 1, scale: 1, duration: 0.4, stagger: 0.15, ease: "power3.out" }, 7.9);

    hide(".p3", 9);
    hide(".avail", 9);
    tl.to("#lp-map", { opacity: 0.15, duration: 0.6 }, 9);
    show(".p4", 9.3);
    show(".files", 9.4);
    tl.to(".checks li", { opacity: 1, y: 0, stagger: 0.12, duration: 0.25, ease: "power2.out" }, 9.8);
    tl.to({}, { duration: 0.8 }, 10.8);
  }, root);
  return () => {
    ctx.revert();
    root.classList.remove("anim");
  };
}

export default function Landing() {
  const root = useRef<HTMLDivElement>(null);
  useEffect(() => (root.current ? play(root.current) : undefined), []);
  const counts = F.findings;

  return (
    <div className="lp" ref={root}>
      <a className="skip" href="#main">
        Skip to content
      </a>
      <header>
        <Link className="logo" href="/" aria-label="CloudForge home">
          <svg width="28" height="28" viewBox="0 0 28 28" aria-hidden="true">
            <path d="M2 9h10l6 6h8" fill="none" stroke="#e6261f" strokeWidth="4" />
            <path d="M2 19h8l6-6" fill="none" stroke="#0a5cff" strokeWidth="4" />
            <circle cx="14" cy="14" r="5.5" fill="var(--lp-bg)" stroke="currentColor" strokeWidth="3" />
          </svg>
          CloudForge
        </Link>
        <nav aria-label="Main">
          <a href="#how">How it works</a>
          <a href="#ai">AI systems</a>
          <a href="#rules">What it promises</a>
        </nav>
        <Link className="signin" href="/signin">
          Sign in
        </Link>
        <Link className="btn-lp solid" href="/projects">
          Start a design
        </Link>
      </header>

      <main id="main">
        <section className="story" id="how" aria-label="How CloudForge works">
          <div className="stage">
            <div className="copy">
              <div className="panel p0">
                <h1>Design, price and ship cloud and AI architecture.</h1>
                <p>
                  Describe or draw a system and get it priced, checked and exported.
                </p>
                <div className="cta">
                  <Link className="btn-lp solid" href="/projects">
                    Start a design
                  </Link>
                  <a className="text-link" href="#rules">
                    What it promises
                  </a>
                </div>
              </div>
              <div className="panel p1">
                <h2>Say what you need, or draw it.</h2>
                <div className="chat">
                  <b>You</b>
                  <span className="words">
                    {ASK.split(" ").map((w, i) => (
                      <span key={i}>{w} </span>
                    ))}
                  </span>
                </div>
                <p>
                  The architect asks what it must know, then places {F.parts} parts across three
                  subnets and three zones.
                </p>
              </div>
              <div className="panel p2">
                <h2>Every dollar traced to a published price.</h2>
                <p>
                  Totals use each cloud’s list prices, refreshed daily, never the model. The range
                  shows how far usage could move them.
                </p>
              </div>
              <div className="panel p3">
                <h2>It tells you when the design falls short.</h2>
                <p>
                  From each service’s published SLA:{" "}
                  {Number(LEAD.availability_pct).toFixed(2)}%
                  {LEAD.meets_target ? ", meeting" : ", under"} your {F.target_pct}%. That is{" "}
                  {downtime(LEAD.availability_pct)} down a month against {downtime(F.target_pct)}{" "}
                  allowed.
                </p>
              </div>
              <div className="panel p4">
                <h2>Code that already passed review.</h2>
                <p>
                  Terraform and Ansible from tested templates, run through six checkers before you
                  download. Nothing is applied for you.
                </p>
              </div>
              <ol className="steps" aria-hidden="true">
                {["Describe", "Price", "Check", "Export"].map((s) => (
                  <li key={s}>{s}</li>
                ))}
              </ol>
            </div>

            <div className="map">
              <MetroMap />

              <div className="card cost">
                <h3>Monthly cost, on demand</h3>
                {ROWS.map((r, i) => (
                  <div className="row" key={r.cloud} data-testid={`cost-${r.cloud}`}>
                    <span>{r.label}</span>
                    {r.total ? (
                      <>
                        <span className="v" data-to={r.to}>
                          {r.total}
                        </span>
                        <span className="bar">
                          <i style={{ width: `${r.width}%`, background: ACCENT[i] }} />
                        </span>
                        <small>{r.note}</small>
                      </>
                    ) : (
                      <span className="v pending">{r.note}</span>
                    )}
                  </div>
                ))}
              </div>

              <div className="card avail">
                <h3>Composite availability on AWS</h3>
                <div className="big" data-testid="availability">
                  {Number(LEAD.availability_pct).toFixed(2)}%
                </div>
                <div
                  className="meter"
                  role="img"
                  aria-label={`${Number(LEAD.availability_pct).toFixed(2)} percent against a ${F.target_pct} percent target`}
                >
                  <i style={{ width: `${meterPct(LEAD.availability_pct)}%` }} />
                  <b style={{ left: `${meterPct(F.target_pct)}%` }} />
                </div>
                <div className="scale">
                  <span>99.0%</span>
                  <span>target {F.target_pct}%</span>
                  <span>100%</span>
                </div>
                <ul className="find">
                  {counts.top.map((f) => (
                    <li key={f.title}>
                      <span className={`sev ${f.severity}`}>
                        {f.severity[0].toUpperCase() + f.severity.slice(1)}
                      </span>
                      {f.title}
                    </li>
                  ))}
                </ul>
                <p className="total">
                  {counts.high} high, {counts.medium} medium and {counts.low} low findings in all
                </p>
              </div>

              <div className="card files">
                <h3>shop-three-tier.zip</h3>
                <pre className="tree">
                  <b>terraform/aws/</b>
                  {"\n  bootstrap/main.tf\n  modules/network  compute  data\n  modules/edge  security  observability\n"}
                  <b>ansible/</b>
                  {"\n  roles/baseline/tasks/main.yml\n"}
                  <b>DECISIONS.md</b>
                  {"  "}
                  <b>README.md</b>
                </pre>
                <ul className="checks">
                  {CHECKERS.map((c) => (
                    <li key={c}>
                      <Tick />
                      {c}
                    </li>
                  ))}
                </ul>
              </div>
            </div>
          </div>
        </section>

        <section className="band ai" id="ai" aria-labelledby="ai-title">
          <div className="inner">
            <div className="lead">
              <h2 id="ai-title">AI systems, designed the same way.</h2>
              <p>
                Describe an assistant, an agent or a retrieval app. The architect draws it from{" "}
                {AI.kinds} kinds of AI component, then prices, reviews and exports it.
              </p>
            </div>
            <div className="ai-grid">
              <ul className="ledger">
                {AI_FEATURES.map((row) => (
                  <li key={row.title} style={{ "--c": row.colour } as CSSProperties}>
                    <h3>{row.title}</h3>
                    <p>{row.proof}</p>
                  </li>
                ))}
              </ul>
              <div className="sample" data-testid="ai-sample">
                <h3>A support assistant on the {AI_SAMPLE.lens}</h3>
                <div className="row">
                  <span>Priced parts, a month</span>
                  <span className="v">{money(AI_SAMPLE.priced_monthly_usd)}</span>
                  <small>
                    {AI_SAMPLE.unpriced} of {AI_SAMPLE.parts} parts have no list price, so they
                    are shown as unpriced and left out.
                  </small>
                </div>
                {AI_SAMPLE.budget_usd && (
                  <div className="row">
                    <span>Budget</span>
                    <span className="v">{money(AI_SAMPLE.budget_usd)}</span>
                  </div>
                )}
                <ul className="find">
                  {AI_SAMPLE.findings.top.map((f) => (
                    <li key={f.title}>
                      <span className={`sev ${f.severity}`}>
                        {f.severity[0].toUpperCase() + f.severity.slice(1)}
                      </span>
                      {f.title}
                    </li>
                  ))}
                </ul>
                <p className="total">
                  {AI_SAMPLE.findings.high} high, {AI_SAMPLE.findings.medium} medium and{" "}
                  {AI_SAMPLE.findings.low} low findings in all
                </p>
              </div>
            </div>
            <p className="credit">
              {AI.patterns} starting patterns, {AI.profiles} priority profiles and{" "}
              {AI.principles} design principles, each linked to lessons from{" "}
              <a href="https://github.com/rohitg00/ai-engineering-from-scratch">
                AI Engineering from Scratch
              </a>
              .
            </p>
          </div>
        </section>

        <section className="band" id="rules">
          <div className="inner">
            <div className="lead">
              <h2>Built to be checked.</h2>
              <p>
                The model talks and arranges parts. Every number and line of code comes from
                engines and templates you can audit.
              </p>
            </div>
            <ul className="ledger">
              {PROMISES.map((row) => (
                <li key={row.promise} style={{ "--c": row.colour } as CSSProperties}>
                  <h3>{row.promise}</h3>
                  <p>{row.proof}</p>
                </li>
              ))}
            </ul>
          </div>
        </section>

        <section className="band close" aria-label="Get started">
          <div className="inner">
            <div>
              <h2>Start with one sentence.</h2>
              <p>Describe the system you need and get a priced, reviewed design.</p>
            </div>
            <Link className="btn-lp" href="/projects">
              Start a design
            </Link>
          </div>
        </section>
        <div className="metro" aria-hidden="true" />
      </main>
      <footer>
        <span data-testid="source">
          Sample figures: the three-tier reference design, catalogue {F.catalog_version}, list prices
          fetched {FETCHED}, in US dollars, excluding tax. AI sample: the support assistant reference
          design, AI catalogue {AI.catalog_version}.
        </span>
        <nav aria-label="Footer">
          <a href="#how">How it works</a>
          <a href="#ai">AI systems</a>
          <a href="#rules">What it promises</a>
          <Link href="/signin">Sign in</Link>
        </nav>
      </footer>
    </div>
  );
}
