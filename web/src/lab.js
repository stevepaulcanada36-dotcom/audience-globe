// The Data lab: real people against synthetic ones, and the neural network itself, running in this page.
const REAL = "#2f9bc9", MADE = "#d98a1f", SVG = "http://www.w3.org/2000/svg";
const pct = (x, d = 0) => `${(100 * x).toFixed(d)}%`;

// ---------- the network ----------
export function makeNetwork(d) {
  const unpack = (s) => new Float32Array(Uint8Array.from(atob(s), (c) => c.charCodeAt(0)).buffer);
  const layers = d.layers.map((l) => ({ n: l.in, m: l.out, w: unpack(l.w), b: unpack(l.b) }));
  const normal = () => Math.sqrt(-2 * Math.log(1 - Math.random())) * Math.cos(2 * Math.PI * Math.random());
  const forward = (x) => {
    layers.forEach((l, k) => {
      const y = new Float32Array(l.m);
      for (let i = 0; i < l.m; i++) {
        let s = l.b[i];
        for (let j = 0, at = i * l.n; j < l.n; j++) s += l.w[at + j] * x[j];
        y[i] = k < layers.length - 1 ? s / (1 + Math.exp(-s)) : s; // SiLU between layers
      }
      x = y;
    });
    return x;
  };
  // Random numbers in, one person out: a level is drawn for each column from the network's probabilities.
  const person = () => {
    const out = forward(Float32Array.from({ length: d.code }, normal)), row = {};
    let at = 0;
    for (const c of d.columns) {
      const part = out.subarray(at, at + c.levels.length), top = Math.max(...part), p = Array.from(part, (v) => Math.exp(v - top));
      let r = Math.random() * p.reduce((a, b) => a + b), i = 0;
      while (i < p.length - 1 && (r -= p[i]) > 0) i++;
      row[c.key] = c.levels[i];
      at += c.levels.length;
    }
    return row;
  };
  return { person, forward };
}

export async function makeLab({ $, el, p, note, table, call, usd }) {
  const [d, net, report] = [await call("/api/lab"), makeNetwork(await call("/api/decoder")), await call("/api/report")];
  const s = report.generator.scores["neural network"], real = report.generator.scores["real records"], mixed = report.generator.scores["columns shuffled"];
  let column = "education", live = null, fitted = true, chosen = "IND";

  const tip = el("div", { className: "tip", hidden: true });
  const hover = (node, text) => {
    node.addEventListener("pointermove", (e) => {
      tip.textContent = text;
      tip.hidden = false;
      tip.style.left = `${Math.min(e.clientX + 14, innerWidth - 230)}px`;
      tip.style.top = `${Math.min(e.clientY + 14, innerHeight - 60)}px`;
    });
    node.addEventListener("pointerleave", () => (tip.hidden = true));
    return node;
  };
  const svg = (tag, props, ...kids) => {
    const n = document.createElementNS(SVG, tag);
    for (const [k, v] of Object.entries(props)) n.setAttribute(k, v);
    n.append(...kids);
    return n;
  };
  const key = (...items) => el("div", { className: "key" }, items.map(([c, t]) => { const i = el("i"); i.style.background = c; return el("span", {}, i, t); }));
  const box = (title, ...kids) => el("section", { className: "lab-box" }, el("h2", {}, title), ...kids);

  // Paired bars, one pair per level, with the values written out so colour is never the only cue.
  function pairs(levels, a, b, [nameA, nameB]) {
    const top = Math.max(...a, ...b, 0.0001);
    const bar = (v, c, who, level) => {
      if (v === null) return el("div", { className: "bar-row soft small" }, "too few people");
      const i = el("i");
      i.style.cssText = `width:${(v / top) * 100}%;background:${c}`;
      return hover(el("div", { className: "bar-row" }, el("div", { className: "bar-track" }, i), el("b", {}, pct(v, v < 0.1 ? 1 : 0))), `${level}, ${who}: ${pct(v, 1)}`);
    };
    return el("div", { className: "pairs" }, levels.flatMap((l, i) => [el("span", {}, l), el("div", {}, bar(a[i], REAL, nameA, l), bar(b[i], MADE, nameB, l))]));
  }
  const ageName = (key_, v) => (key_ === "age" ? (v === "18" ? "18 to 19" : v === "75" ? "75 or over" : `${v} to ${Number(v) + 4}`) : v);

  const compare = el("div"), learned = el("div"), rows = el("div");
  function showColumn() {
    const c = d.columns[column], names = c.levels.map((v) => ageName(column, v)), made = live ? live.shares[column] : c.synthetic;
    const gap = c.real.reduce((a, v, i) => a + Math.abs(v - made[i]), 0) / 2;
    compare.replaceChildren(pairs(names, c.real, made, ["real", "synthetic"]),
      p(`${pct(gap, 1)} of synthetic people would have to change ${c.label.toLowerCase()} for the two to match exactly.`, "soft small"));
    learned.replaceChildren(column === "high_income" ? p("Pick another column to see how it goes with income.", "soft") : pairs(names, c.high_income.real, live ? live.rich[column] : c.high_income.synthetic, ["real", "synthetic"]));
    picker.querySelectorAll("button").forEach((b) => b.setAttribute("aria-pressed", b.dataset.key === column));
  }
  const picker = el("div", { className: "chips" }, Object.entries(d.columns).map(([k, c]) => {
    const b = el("button", { type: "button", onclick: () => { column = k; showColumn(); } }, c.label);
    b.dataset.key = k;
    return b;
  }));

  function generate(n = 5000) {
    const start = performance.now(), people = Array.from({ length: n }, net.person), took = performance.now() - start;
    live = { shares: {}, rich: {} };
    let gap = 0;
    for (const [k, c] of Object.entries(d.columns)) {
      const count = c.levels.map((v) => people.filter((q) => q[k] === v));
      live.shares[k] = count.map((g) => g.length / n);
      live.rich[k] = count.map((g) => (g.length < 30 ? null : g.filter((q) => q.high_income === "yes").length / g.length));
      gap += c.real.reduce((a, v, i) => a + Math.abs(v - live.shares[k][i]), 0) / 2 / Object.keys(d.columns).length;
    }
    rows.replaceChildren(note(`${n.toLocaleString()} new people, made on this device in ${(took / 1000).toFixed(1)} seconds. The charts now show them. On average ${pct(gap, 1)} per column would have to change to match real people.`, "good"),
      el("div", { className: "scroll" }, table(["Three of them", "Sex", "Education", "Work", "Family", "Hours", "Over $50,000"],
        people.slice(0, 3).map((q) => [ageName("age", q.age), q.sex, q.education, q.job, q.family, q.hours, q.high_income]))));
    showColumn();
    return { made: n, seconds: Number((took / 1000).toFixed(1)), average_column_gap_percent: Number((gap * 100).toFixed(1)), example: people[0] };
  }

  // Relationships: three small grids on one shared scale.
  function grid(title, m) {
    const names = d.relations.labels, short = ["Age", "Sex", "Educ.", "Work", "Fam.", "Hours", "Inc."], w = 34, left = 78;
    const g = svg("svg", { viewBox: `0 0 ${left + 7 * w} ${20 + 7 * w}`, role: "img", "aria-label": `${title}: strength of the link between each pair of columns` });
    names.forEach((n, i) => {
      g.append(svg("text", { x: left - 6, y: 20 + i * w + 21, "text-anchor": "end" }, n), svg("text", { x: left + i * w + w / 2, y: 12, "text-anchor": "middle" }, short[i]));
      names.forEach((o, j) => {
        if (j >= i) return;
        const v = m[i][j], cell = svg("g", {}, svg("rect", { x: left + j * w + 1, y: 21 + i * w, width: w - 2, height: w - 2, rx: 3, fill: `color-mix(in oklab, #2f9bc9 ${Math.min(100, (v / 0.45) * 100)}%, #17232e)` }),
          svg("text", { x: left + j * w + w / 2, y: 20 + i * w + 21, "text-anchor": "middle", class: "in" }, v.toFixed(2).replace(/^0/, "")));
        g.append(hover(cell, `${n} and ${o}, ${title.toLowerCase()}: ${v.toFixed(2)}`));
      });
    });
    return el("figure", {}, el("figcaption", {}, title), g);
  }

  function lossChart() {
    const v = d.curve, w = 420, h = 170, lo = Math.floor(Math.min(...v) * 2) / 2, hi = Math.ceil(Math.max(...v)), x = (i) => 34 + (i / (v.length - 1)) * (w - 44), y = (a) => 10 + ((hi - a) / (hi - lo)) * (h - 38);
    const g = svg("svg", { viewBox: `0 0 ${w} ${h}`, role: "img", "aria-label": `Training error fell from ${v[0]} to ${v.at(-1)}` });
    for (let t = Math.ceil(lo); t <= hi; t++) g.append(svg("line", { x1: 34, x2: w - 10, y1: y(t), y2: y(t), stroke: "#22303c" }), svg("text", { x: 28, y: y(t) + 4, "text-anchor": "end" }, String(t)));
    g.append(svg("polyline", { points: v.map((a, i) => `${x(i)},${y(a)}`).join(" "), fill: "none", stroke: MADE, "stroke-width": 2, "stroke-linejoin": "round" }),
      svg("text", { x: 34, y: h - 6 }, "Start"), svg("text", { x: w - 10, y: h - 6, "text-anchor": "end" }, "40 passes over the data"));
    v.forEach((a, i) => g.append(hover(svg("rect", { x: x(i) - 3.5, y: 0, width: 7, height: h - 24, fill: "transparent" }), `${pct(i / (v.length - 1))} through training: ${a.toFixed(2)}`)));
    return g;
  }

  // Countries
  const world = el("div"), ages = el("div");
  const known = d.countries.filter((c) => c.degree_known);
  function showCountries() {
    const w = 520, h = 340, top = 60, x = (v) => 40 + (v / top) * (w - 52), y = (v) => h - 34 - (Math.min(v, top) / top) * (h - 46);
    const g = svg("svg", { viewBox: `0 0 ${w} ${h}`, role: "group", "aria-label": "Share of adults with a degree: World Bank against synthetic people" });
    for (let t = 0; t <= top; t += 20) g.append(svg("line", { x1: 40, x2: w - 12, y1: y(t), y2: y(t), stroke: "#22303c" }), svg("text", { x: 34, y: y(t) + 4, "text-anchor": "end" }, `${t}%`), svg("text", { x: x(t), y: h - 18, "text-anchor": "middle" }, `${t}%`));
    g.append(svg("line", { x1: x(0), y1: y(0), x2: x(top), y2: y(top), stroke: "#a3b1bd", "stroke-dasharray": "4 4" }), svg("text", { x: x(top) - 4, y: h - 3, "text-anchor": "end" }, "World Bank: adults with a degree"), svg("text", { x: 40, y: 10 }, "Synthetic people with a degree"));
    for (const c of known) {
      const v = fitted ? c.degree_after : c.degree_before, on = c.iso === chosen;
      const dot = svg("circle", { cx: x(Math.min(c.degree, top)), cy: y(v), r: on ? 7 : 4.5, fill: MADE, stroke: on ? "#e9eef2" : "#0c141c", "stroke-width": on ? 2 : 1, tabindex: 0, role: "button", "aria-label": c.name });
      const go = () => { chosen = c.iso; showCountries(); };
      dot.addEventListener("click", go);
      dot.addEventListener("keydown", (e) => { if (e.key === "Enter") go(); });
      g.append(hover(dot, `${c.name}: World Bank ${c.degree}%, synthetic ${v}%`));
    }
    const miss = known.reduce((a, c) => a + Math.abs(c.degree - (fitted ? c.degree_after : c.degree_before)), 0) / known.length;
    const flip = (label, v) => { const b = el("button", { type: "button", onclick: () => { fitted = v; showCountries(); } }, label); b.setAttribute("aria-pressed", fitted === v); return b; };
    world.replaceChildren(el("div", { className: "chips" }, flip("Without local degree totals", false), flip("With them", true)), g,
      p(`Each dot is a country, and the dashed line is a perfect match. The average miss is ${miss.toFixed(1)} points.${fitted ? "" : " The network only knows American patterns, so most countries come out with too many graduates."}`));
    const c = d.countries.find((q) => q.iso === chosen);
    const pick = el("select", { onchange() { chosen = this.value; showCountries(); }, ariaLabel: "Country" }, d.countries.toSorted((a, b) => a.name.localeCompare(b.name)).map((q) => el("option", { value: q.iso, selected: q.iso === chosen }, q.name)));
    ages.replaceChildren(pick, el("h3", {}, "Adults by age"), key([REAL, "World Bank"], [MADE, "Synthetic"]), pairs(d.bands, c.ages, c.ages_after, ["World Bank", "synthetic"]),
      p(`Adults with a degree: ${c.degree}% ${c.degree_known ? "(World Bank)" : "(estimated from income, no figure published)"}, ${c.degree_after}% synthetic.`));
  }

  const legend = () => key([REAL, "Real people the network never saw"], [MADE, "Synthetic people"]);
  $("#lab-body").replaceChildren(
    el("p", { className: "lead" }, `A small neural network studied ${report.generator.trained_on.toLocaleString()} anonymous census records and learned to make people who don't exist. This page checks its work against ${d.tested_on.toLocaleString()} real people it never saw.`),
    el("div", { className: "stats" },
      el("div", {}, el("b", {}, s.tell_apart_auc.toFixed(2)), el("h3", {}, "Hard to tell apart"), p(`Score of a second model trying to spot the synthetic people. 0.50 is a coin flip, 1.00 is always right. Shuffled data scores ${mixed.tell_apart_auc.toFixed(2)}.`, "soft")),
      el("div", {}, el("b", {}, s.useful_auc.toFixed(2)), el("h3", {}, "Almost as useful"), p(`How well income is predicted after learning only from synthetic people. Real records score ${real.useful_auc.toFixed(2)}, shuffled ones ${mixed.useful_auc.toFixed(2)}.`, "soft")),
      el("div", {}, el("b", {}, `${pct(s.copies_training)} / ${pct(s.copies_unseen)}`), el("h3", {}, "No sign of copying"), p("Synthetic people with an exact twin in the training data, and in data the network never saw. Copying would push the first number up.", "soft"))),
    box("Run the network yourself", p("Its generating half is loaded in this page. It turns eight random numbers into one person. No server is involved."),
      el("button", { type: "button", className: "go narrow", onclick: () => generate() }, "Make 5,000 new people"), rows),
    box("Do they look like real people?", picker, legend(), el("div", { className: "two" }, el("div", {}, el("h3", {}, "How common each answer is"), compare), el("div", {}, el("h3", {}, "How many in each group earn over $50,000"), learned))),
    box("Did it learn how traits go together?", p("Each square is the strength of a link between two traits, from 0 (none) to 1. Good synthetic data repeats the pattern on the left. Shuffling keeps every column's totals but destroys the links, so it shows what failure looks like."),
      el("div", { className: "three" }, grid("Real", d.relations.real), grid("Neural network", d.relations.synthetic), grid("Shuffled", d.relations.shuffled))),
    box("From America to the world", el("div", { className: "two wide" }, world, ages)),
    box("Training", el("div", { className: "two" }, el("div", {}, el("h3", {}, "Error during training (lower is better)"), lossChart()),
      el("div", {}, p("The network squeezes each record into eight numbers and rebuilds it. It is penalised for bad rebuilding and for codes that stray from a simple bell shape. The second rule is what lets it make new people from random numbers."),
        p("Limits: the records are American and from 1994, and only seven traits are covered. Race and birthplace were left out on purpose."), p("Method: a variational autoencoder in PyTorch, then iterative proportional fitting for each country.", "soft small")))),
    tip);
  showColumn();
  showCountries();
  return { generate, summary: () => ({ tell_apart_score: s.tell_apart_auc, useful_score: s.useful_auc, useful_score_real: real.useful_auc, viewing_column: d.columns[column].label }) };
}
