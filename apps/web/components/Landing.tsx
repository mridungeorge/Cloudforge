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
const ASK = `A web shop for customers in Australia. It has to stay up ${F.target_pct}% of the time.`;
const FETCHED = F.prices_fetched
  ? new Date(`${F.prices_fetched}T12:00:00Z`).toLocaleDateString("en-AU", {
      day: "numeric",
      month: "long",
      year: "numeric",
    })
  : "recently";

function Arrow() {
  return (
    <svg width="16" height="16" viewBox="0 0 16 16" aria-hidden="true">
      <path d="M3 8h10M9 4l4 4-4 4" fill="none" stroke="currentColor" strokeWidth="2" />
    </svg>
  );
}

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
      tl.fromTo(el, { autoAlpha: 0, y: 36, filter: "blur(8px)" },
        { autoAlpha: 1, y: 0, filter: "blur(0px)", duration: 0.6, ease: "power2.out" }, at);
    const hide = (el: string, at: number) =>
      tl.to(el, { autoAlpha: 0, y: -32, filter: "blur(8px)", duration: 0.4, ease: "power1.in" }, at);

    hide(".p0", 1);
    show(".p1", 1.3);
    tl.to(words, { opacity: 1, stagger: 0.06, duration: 0.2 }, 1.5);
    const draw = [[0.8, 2], [0.6, 2.8], [0.3, 3.4], [0.9, 3.3]];
    paths.forEach((p, i) => tl.to(p, { strokeDashoffset: 0, duration: draw[i][0] }, draw[i][1]));
    [2.1, 2.85, 3.45, 3.4].forEach((at, line) =>
      tl.to(stations.filter((s) => Number(s.dataset.line) === line),
        { scale: 1, stagger: 0.15, duration: 0.25, ease: "back.out(2)" }, at),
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
      { opacity: 1, scale: 1, duration: 0.4, stagger: 0.15, ease: "back.out(2)" }, 7.9);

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
                <h1>Describe a system. Get the design, the monthly bill and the Terraform.</h1>
                <p>
                  CloudForge turns a conversation or a sketch into a cloud architecture, prices it
                  on AWS, Azure and Google Cloud, checks it against the uptime you asked for, and
                  exports code that passed the same tools your pipeline runs.
                </p>
                <div className="cta">
                  <Link className="btn-lp solid" href="/projects">
                    Start a design <Arrow />
                  </Link>
                  <a className="btn-lp" href="#rules">
                    What it promises
                  </a>
                </div>
              </div>
              <div className="panel p1">
                <span className="tag">Describe</span>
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
                  The architect asks only what it must know, then places each part on the canvas:{" "}
                  {F.parts} parts across three subnets and three zones for this shop.
                </p>
              </div>
              <div className="panel p2">
                <span className="tag">Price</span>
                <h2>Every dollar traced to a published price.</h2>
                <p>
                  Totals come from each cloud&apos;s list prices, refreshed daily, never from the
                  model. Every line names the price it used, and the range shows how much usage
                  could move it.
                </p>
              </div>
              <div className="panel p3">
                <span className="tag">Check</span>
                <h2>It tells you when the design falls short.</h2>
                <p>
                  Availability is worked out from each service&apos;s published SLA. Here it comes to{" "}
                  {Number(LEAD.availability_pct).toFixed(2)}%
                  {LEAD.meets_target ? ", meeting" : ", under"} the {F.target_pct}% you asked for:{" "}
                  {downtime(LEAD.availability_pct)} down a month against {downtime(F.target_pct)}{" "}
                  allowed. The review puts that first, with the fix.
                </p>
              </div>
              <div className="panel p4">
                <span className="tag">Export</span>
                <h2>Code that already passed review.</h2>
                <p>
                  Terraform modules and Ansible roles come from tested templates, then run through
                  six checkers before you download them. Nothing is applied for you: your pipeline
                  stays in charge.
                </p>
              </div>
              <ol className="steps" aria-hidden="true">
                {["Describe", "Price", "Check", "Export"].map((s) => (
                  <li key={s}>
                    <i />
                    {s}
                  </li>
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
                <p className="scale" style={{ marginTop: 10 }}>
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

        <section className="band" id="rules">
          <div className="inner">
            <div className="lead">
              <h2>Built to be checked, not to impress a demo.</h2>
              <p>
                The model talks and arranges parts. Everything you would put in a budget or a change
                request comes from engines and templates you can audit.
              </p>
            </div>
            <div className="rules">
              <div className="rule" style={{ "--c": "var(--lp-red)" } as CSSProperties}>
                <h3>The model never writes a price or a line of Terraform</h3>
                <p>
                  Prices, SLA figures, HCL and YAML come from the catalogue&apos;s engines and
                  templates. The model can only call them.
                </p>
              </div>
              <div className="rule" style={{ "--c": "var(--lp-blue)" } as CSSProperties}>
                <h3>Every figure carries its source</h3>
                <p>
                  Each cost line and SLA names the published price or document it came from, and the
                  date it was fetched.
                </p>
              </div>
              <div className="rule" style={{ "--c": "var(--lp-amber)" } as CSSProperties}>
                <h3>Nothing is deployed for you</h3>
                <p>
                  CloudForge stores no cloud credentials and never runs apply. You review the bundle
                  and ship it through your own pipeline.
                </p>
              </div>
            </div>
          </div>
        </section>

        <section className="band close" aria-label="Get started">
          <div className="inner">
            <div>
              <h2>Start with one sentence.</h2>
              <p>Describe the system you need. You will have a priced, reviewed design in minutes.</p>
            </div>
            <Link className="btn-lp" href="/projects">
              Start a design <Arrow />
            </Link>
          </div>
        </section>
        <div className="metro" aria-hidden="true" />
      </main>
      <footer>
        <span data-testid="source">
          Sample figures: the three-tier reference design, catalogue {F.catalog_version}, list prices
          fetched {FETCHED}, in US dollars, excluding tax.
        </span>
        <nav aria-label="Footer">
          <a href="#how">How it works</a>
          <a href="#rules">What it promises</a>
          <Link href="/signin">Sign in</Link>
        </nav>
      </footer>
    </div>
  );
}
