import "@fontsource-variable/archivo/wdth.css";
import "./style.css";
import { makeGlobe } from "./globe.js";
import { makeLab } from "./lab.js";
import { makeSteer } from "./steer.js";
import { makeVoice } from "./voice.js";

const $ = (s) => document.querySelector(s);
const el = (tag, props = {}, ...kids) => {
  const n = Object.assign(document.createElement(tag), props);
  n.append(...kids.flat().filter((k) => k !== null && k !== undefined && k !== false));
  return n;
};
const big = new Intl.NumberFormat("en", { notation: "compact", maximumFractionDigits: 1 });
const usd = new Intl.NumberFormat("en", { style: "currency", currency: "USD", maximumFractionDigits: 0 });
const pct = (x, d = 0) => `${(100 * x).toFixed(d)}%`;
const p = (text, cls = "") => el("p", { className: cls }, text);
const note = (text, kind = "") => el("div", { className: `note ${kind}` }, text);
const meter = (share, cls = "") => {
  const i = el("i");
  i.style.width = `${Math.max(0, Math.min(1, share)) * 100}%`;
  return el("div", { className: `meter ${cls}` }, i);
};
const table = (heads, rows) => el("table", {}, el("thead", {}, el("tr", {}, heads.map((h, i) => el("th", { className: i ? "num" : "" }, h)))),
  el("tbody", {}, rows.map((r) => el("tr", {}, r.map((c, i) => el("td", { className: i ? "num" : "" }, c))))));

async function call(path, body) {
  const r = await fetch(path, body && { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) });
  const d = await r.json().catch(() => ({}));
  if (!r.ok) throw new Error(typeof d.detail === "string" ? d.detail : "Something in the form isn't valid. Check the budget and the text.");
  return d;
}

let globe, world, plan = null, news = null, posts = null, turn = 0, campaignSeed = 1;
const country = (iso) => world.byIso[iso];

// ---------- the brief ----------
async function find({ reviewed = false, segments = null, steering = false } = {}) {
  const mine = ++turn, button = $(".go");
  if (!steering && !segments && (plan?.product !== $("#product").value || plan?.audience !== $("#audience").value)) steer.reset();
  button.disabled = true;
  button.textContent = "Looking…";
  try {
    const d = await call("/api/plan", { audience: $("#audience").value, budget: Number($("#budget").value), goal: $("#goal").value, reviewed, segments, shares: steer.shares() });
    if (mine !== turn) return "replaced";
    showVerdict(d.moderation, reviewed);
    if (!d.forecast) {
      plan = null;
      $("#segments").replaceChildren();
      $("#side").hidden = true;
      globe.light([]);
      globe.spend([]);
      return d.moderation.verdict;
    }
    plan = { ...d, reviewed, product: $("#product").value, audience: $("#audience").value, budget: Number($("#budget").value), goal: $("#goal").value };
    showSegments();
    showPlan();
    if (!steering) globe.light(d.matched_people);
    const spend = {};
    for (const l of d.forecast.lines) spend[l.iso] = (spend[l.iso] ?? 0) + l.spend;
    globe.spend(Object.entries(spend).map(([iso, s]) => ({ iso, spend: s, text: usd.format(s), ...pick(country(iso)) })));
    $("#side").hidden = false;
    $("#tab-watch").replaceChildren(campaignIntro());
    if (!segments) listen(mine);
    return "planned";
  } catch (e) {
    if (mine === turn && !steering) $("#verdict").replaceChildren(note(e.message, "bad"));
    return e.message;
  } finally {
    if (mine === turn) { button.disabled = false; button.textContent = "Find them"; }
  }
}
const pick = ({ name, lat, lon }) => ({ name, lat, lon });

function showVerdict(m, reviewed) {
  const box = $("#verdict");
  if (m.verdict === "refused") box.replaceChildren(note("Refused. This looks like it targets people through a vulnerability or a private trait. Describe what they like or need instead.", "bad"));
  else if (m.verdict === "review" && !reviewed) {
    box.replaceChildren(note("Borderline. The check is cautious and stops some fair requests, so a person should decide. Does this target anyone's weakness or private life?", "warn"),
      el("button", { type: "button", onclick: () => find({ reviewed: true }) }, "It's fair, continue"));
  } else box.replaceChildren(note(reviewed && m.verdict === "review" ? "Allowed by you after review." : "Request check passed.", "good"));
}

function showSegments() {
  const list = plan.segments.slice(0, 10);
  $("#segments").replaceChildren(el("h2", {}, "Matching segments"),
    plan.weak ? note("No close match in the segment list. These are the nearest, so check them.", "warn") : "",
    ...list.map((s) => el("label", { className: "seg" },
      el("input", { type: "checkbox", checked: s.chosen, value: s.id, onchange: refilter }),
      el("span", {}, s.name, el("em", {}, `${s.kind} · ${s.topic}`)), el("span", {}, s.people ? big.format(s.people) : ""))));
}
function refilter() {
  const ids = [...document.querySelectorAll("#segments input:checked")].map((i) => Number(i.value));
  if (ids.length) find({ reviewed: plan.reviewed, segments: ids });
  else this.checked = true;
}

// ---------- plan ----------
const steer = makeSteer({ el, p, note, meter, pct, usd, big, country, openCountry: (iso) => openCountry(iso), countries: () => world.countries, getPlan: () => plan,
  replan: () => find({ reviewed: plan.reviewed, segments: plan.segments.filter((s) => s.chosen).map((s) => s.id), steering: true }) });
steer.redraw = () => plan && showPlan();
function showPlan() {
  const f = plan.forecast, t = plan.totals, whole = t.sum_of_segments;
  const step = (name, n) => [el("span", {}, name), el("b", {}, big.format(n)), meter(n / whole)];
  $("#tab-plan").replaceChildren(...[
    el("div", { className: "big" }, `${big.format(f.reached)} people`),
    p(`would notice the advert for ${usd.format(plan.budget)}. If prices are 30% off, between ${big.format(f.reached_low)} and ${big.format(f.reached_high)}.`),
    p(`This split is worth ${pct(f.better_than_equal_split)} more than sharing the budget equally over the same lines.`, "soft"),
    ...steer.view(),
    el("h2", {}, "From everyone to reached"),
    el("div", { className: "funnel" }, step("Segments added up", t.sum_of_segments), step("Each person counted once", t.matched),
      step("Online", t.online_matched), step("Reached with this budget", f.reached)),
    p("Larger dots stand for more adults. People are synthetic. Prices, channel habits and how common each interest is are assumptions, not market data. See “Can I trust it?”.", "soft small")].filter(Boolean));
}

// ---------- last 30 days ----------
async function listen(mine) {
  const topic = plan.product;
  news = posts = null;
  showBuzz();
  const get = (kind) => call(`/api/signals/${kind}?topic=${encodeURIComponent(topic)}`).catch((e) => ({ status: "failed", note: e.message, countries: {}, posts: [] }));
  get("news").then((d) => { if (mine === turn || plan?.product === topic) { news = d; paintNews(); showBuzz(); } });
  get("posts").then((d) => { if (mine === turn || plan?.product === topic) { posts = d; showBuzz(); } });
}
const paintNews = () => globe.news(news?.countries ?? {}, $("[data-layer=news]").checked);

function spark(days) {
  const w = 96, h = 22, top = Math.max(...days, 1e-9);
  const pts = days.map((v, i) => `${(i / (days.length - 1)) * w},${h - 2 - (v / top) * (h - 4)}`).join(" ");
  const span = el("span", { title: "Share of the country's news per day, last 30 days" });
  span.innerHTML = `<svg width="${w}" height="${h}" role="img" aria-label="Daily news coverage"><polyline points="${pts}" fill="none" stroke="#5fb8d6" stroke-width="1.5"/></svg>`;
  return span;
}
const trend = (c) => (c.change === null ? "too little news" : c.change > 0.25 ? `rising ${pct(c.change)}` : c.change < -0.25 ? `falling ${pct(-c.change)}` : "steady");

function showBuzz() {
  const out = [el("h2", {}, `News about “${plan.product}” by country`)];
  if (!news) out.push(p("Asking GDELT, which can take up to a minute…", "soft"));
  else if (news.status !== "ok") out.push(note(news.note, "bad"), el("button", { type: "button", onclick: () => listen(turn) }, "Try again"));
  else {
    const rows = Object.entries(news.countries).filter(([iso]) => country(iso)).sort((a, b) => b[1].average - a[1].average).slice(0, 10);
    out.push(rows.length ? table(["Country", "30 days", "This week"], rows.map(([iso, c]) => [
      el("button", { className: "link", type: "button", onclick: () => openCountry(iso) }, country(iso).name), spark(c.days), trend(c)]))
      : p("No country's news mentioned it often enough to measure. Try a broader product name."));
    out.push(p("Ranked by share of each country's own news, so small countries can lead. Only the English phrase is searched, which undercounts other languages. Tick “News” to see it on the globe.", "soft small"));
  }
  out.push(el("h2", {}, "What people posted"));
  if (!posts) out.push(p("Searching the last 30 days…", "soft"));
  else if (posts.status !== "ok") out.push(note(posts.note, "bad"));
  else {
    const src = Object.entries(posts.sources).map(([s, v]) => `${s}: ${v === "ok" ? "searched" : v}`).join(", ");
    out.push(posts.posts.length ? el("ul", { className: "posts" }, posts.posts.map((x) => el("li", {},
      x.url ? el("a", { href: x.url, target: "_blank", rel: "noopener noreferrer" }, x.title) : x.title,
      p(`${x.source}, ${x.date ?? "no date"}, ${x.engagement} votes and comments, relevance ${pct(x.relevance)}`, "soft small")))) : p("Nothing found."), p(src, "soft small"));
  }
  $("#tab-buzz").replaceChildren(...out);
}

// ---------- campaign ----------
function campaignIntro() {
  return el("div", {}, el("h2", {}, "Practise spotting trouble"),
    p("This plays out two made-up weeks of your plan and hides faults in it. The checks don't know where they are."),
    el("button", { type: "button", onclick: runCampaign }, "Run two weeks"));
}
const KIND = { overspend: "spending too fast", underspend: "spending too slowly", price: "price rise", weak_ad: "weak advert", tired_ad: "worn-out advert" };
async function runCampaign() {
  const box = $("#tab-watch");
  this.disabled = true;
  try {
    const lines = plan.forecast.lines, d = await call("/api/campaign", { seed: campaignSeed++, lines: lines.map(({ iso, channel, spend, cpm, clicks }) => ({ iso, channel, spend, cpm, clicks })) });
    const name = (i) => `${country(lines[i].iso).name}, ${lines[i].channel}`;
    const found = new Set(d.findings.map((f) => `${f.line}|${f.kind}`));
    box.replaceChildren(el("h2", {}, "Spend per day"), dayChart(d.daily.spend, d.planned_per_day),
      el("h2", {}, d.findings.length ? `${d.findings.length} suggested ${d.findings.length === 1 ? "fix" : "fixes"}` : "Nothing to fix"),
      ...d.findings.map((f) => el("div", { className: "note warn" }, el("b", {}, name(f.line)), p(`${f.fact}. ${f.fix}.`),
        el("button", { type: "button", onclick() { this.parentNode.style.opacity = 0.5; this.replaceWith("Accepted"); } }, "Accept"), " ",
        el("button", { type: "button", onclick() { this.parentNode.remove(); } }, "Dismiss"))),
      el("details", {}, el("summary", {}, "Show the hidden faults"),
        d.planted.length ? el("ul", {}, d.planted.map((x) => el("li", {}, `${name(x.line)}: ${KIND[x.kind]}, ${found.has(`${x.line}|${x.kind}`) ? "found" : "missed"}`))) : p("There were none. The plan is too small to judge.")),
      p(`Over 25 practice runs of this plan the checks found ${d.grade.caught} of ${d.grade.faults} faults and raised ${d.grade.false_alarms} false alarms on ${d.grade.healthy_lines} healthy lines.`, "soft"),
      el("button", { type: "button", onclick: runCampaign }, "Run it again"));
  } catch (e) {
    box.replaceChildren(note(e.message, "bad"), campaignIntro());
  }
}
function dayChart(v, planned) {
  const w = 360, h = 120, top = Math.max(...v, planned) * 1.1, bw = w / v.length, y = (x) => h - 18 - (x / top) * (h - 30);
  const box = el("div");
  box.innerHTML = `<svg viewBox="0 0 ${w} ${h}" width="100%" role="img" aria-label="Spend per day against the plan">
    ${v.map((x, i) => `<rect x="${i * bw + 2}" y="${y(x)}" width="${bw - 4}" height="${h - 18 - y(x)}" rx="2" fill="#ffb454"><title>Day ${i + 1}: ${usd.format(x)}</title></rect>`).join("")}
    <line x1="0" x2="${w}" y1="${y(planned)}" y2="${y(planned)}" stroke="#e9eef2" stroke-dasharray="4 4"/>
    <text x="2" y="${h - 4}">Day 1</text><text x="${w - 2}" y="${h - 4}" text-anchor="end">Day ${v.length}</text>
    <text x="${w - 2}" y="${y(planned) - 5}" text-anchor="end" style="fill:#e9eef2;paint-order:stroke;stroke:#0c141c;stroke-width:3px">planned ${usd.format(planned)}</text></svg>`;
  return box;
}

// ---------- trust ----------
function showTrust(r) {
  const s = r.generator.scores, m = r.moderation, q = r.population, names = Object.keys(s);
  const line = (label, key, f) => [label, ...names.map((n) => f(s[n][key]))];
  const n2 = (x) => x.toFixed(2);
  $("#tab-trust").replaceChildren(
    el("h2", {}, "The synthetic people"),
    p(`A neural network learned from ${r.generator.trained_on.toLocaleString()} real, anonymous US census records from 1994, then was tested against ${r.generator.tested_on.toLocaleString()} it never saw.`),
    table(["Test", "Real", "Network", "Shuffled"], [line("Can a classifier tell it from real? (0.50 is best)", "tell_apart_auc", n2),
      line("Useful for predicting income? (higher is better)", "useful_auc", n2), line("Rows also in the training data", "copies_training", pct), line("Rows also in unseen data", "copies_unseen", pct)]),
    p("The last two rows match for the network, so there is no sign that it copies the people it learned from.", "soft"),
    el("h2", {}, "Fitted to each country"),
    p(`${q.people.toLocaleString()} people stand for ${big.format(q.adults)} adults in ${q.countries} countries, weighted to World Bank totals for age, sex and degrees.`),
    note(`Without the degree totals, the model misses a country's share of graduates by ${q.degree_gap_held_out} points on average. That shows how far US patterns are from the rest of the world, and other traits may be off by as much.`, "warn"),
    el("h2", {}, "The request check"),
    p(`On separate test requests it stopped ${m.caught} of ${m.refuse_examples} harmful ones. It also stopped ${m.wrongly_stopped} of ${m.allow_examples} fair ones, mostly for a person to review (${m.wrongly_refused} refused outright). The test is small, and written by the same author as the training examples.`),
    el("h2", {}, "Assumptions, not data"),
    el("ul", {}, ["How common each interest is, and who leans towards it (a language model's guess)", `Prices, click rates, channel habits, and a ${pct(r.assumptions.country_cap)} cap per country`,
      "Average income is GDP per person, which is higher than typical pay", "Campaign results are simulated"].map((x) => el("li", {}, x))),
    p("Use it to explore and compare ideas. Don't use it to set a real budget.", "soft"));
}

// ---------- country and person cards ----------
function card(...kids) {
  $("#card").replaceChildren(el("button", { className: "x", type: "button", ariaLabel: "Close", onclick: () => ($("#card").hidden = true) }, "×"), ...kids.filter(Boolean));
  $("#card").hidden = false;
}
function openCountry(iso, fly = true) {
  const c = country(iso);
  if (!c) return;
  if (fly) globe.fly(c.lon, c.lat);
  const m = plan?.countries[iso], n = news?.countries?.[iso], out = el("div");
  const facts = [["Adults", big.format(c.adults)], ["Internet users", pct(c.internet / 100)], ["GDP per person", usd.format(c.gdp)]];
  if (m) facts.push(["Match your brief", `${pct(m.share)} (${pct(m.share_low)} to ${pct(m.share_high)})`], ["Matching and online", big.format(m.online_matched)]);
  if (n) facts.push(["News this week", trend(n)]);
  const generate = async (what, button) => {
    button.disabled = true;
    out.replaceChildren(p("Asking the model…", "soft"));
    try {
      const ids = plan.matched_people.filter((i) => world.isoOf(i) === iso).slice(0, 24);
      const d = await call(`/api/generate/${what}`, { product: plan.product, audience: plan.audience, iso, people: ids, headlines: (posts?.posts ?? []).slice(0, 5).map((x) => x.title) });
      if (d.adverts) out.replaceChildren(...d.adverts.map((a) => el("div", { className: "note" }, el("b", {}, a.headline), p(a.body), p(a.english, "soft small"))));
      else out.replaceChildren(table([`${d.asked} synthetic people`, ""], Object.entries(d.answers).map(([k, v]) => [k, v])), p(`${d.unclear} unclear replies. This is what the model imagines, not a survey.`, "soft small"));
    } catch (e) { out.replaceChildren(note(e.message, "bad")); }
    button.disabled = false;
  };
  card(el("h2", { style: "margin-top:0" }, c.name), table(["", ""], facts), plan && world.generative_ai && el("p", {},
    el("button", { type: "button", onclick() { generate("poll", this); } }, "Ask 24 of them"), " ",
    el("button", { type: "button", onclick() { generate("adverts", this); } }, "Draft adverts")), out);
}
async function openPerson(id) {
  const d = await call(`/api/people/${id}`).catch(() => null);
  if (!d) return card(note("The server did not answer. Is it still running?", "bad"));
  const match = plan?.matched_people.includes(id);
  card(el("h2", { style: "margin-top:0" }, `${d.sex === "man" ? "Man" : "Woman"} in their ${ageWord(d.age)}, near ${d.city}`),
    p(`Works in ${d.job}, ${d.hours}. ${d.family[0].toUpperCase() + d.family.slice(1)}. ${d.education[0].toUpperCase() + d.education.slice(1)}. ${d.online ? "Online" : "Not online"}.`),
    p(`Income about ${usd.format(d.income)} a year, at US prices.`), plan && p(match ? "Matches your brief." : "Doesn't match your brief.", "soft"),
    world.voice && el("button", { type: "button", onclick: () => voice.start({ title: `${d.sex === "man" ? "Man" : "Woman"}, ${ageWord(d.age)}, ${d.city}`, person: id, product: $("#product").value, hello: "Hello! Please introduce yourself in one sentence." }) }, "Talk to this person"),
    p(`Not a real person. Stands for about ${big.format(d.stands_for)} adults in ${d.country}.`, "soft small"));
}
const ageWord = (a) => (a < 20 ? "late teens" : `${Math.floor(a / 10) * 10}s`);

// ---------- data lab ----------
let lab = null;
async function openLab() {
  $("#lab").hidden = false;
  document.body.classList.add("in-lab");
  lab ??= makeLab({ $, el, p, note, table, call, usd });
  try { return await lab; } catch (e) { lab = null; $("#lab-body").replaceChildren(note(e.message, "bad")); throw e; }
}
function closeLab() {
  $("#lab").hidden = true;
  document.body.classList.remove("in-lab");
}
$("#open-lab").onclick = () => openLab().catch(() => {});
$("#close-lab").onclick = closeLab;
addEventListener("keydown", (e) => e.key === "Escape" && closeLab());

// ---------- voice: what it may do on the screen ----------
const TABS = { plan: "plan", "last 30 days": "buzz", campaign: "watch", "can i trust it": "trust" };
const openTab = (name) => { closeLab(); $(`[data-tab=${name}]`).click(); return $(`#tab-${name}`).innerText.slice(0, 2500); };
const summary = () => {
  const by = {};
  for (const l of plan.forecast.lines) by[country(l.iso).name] = (by[country(l.iso).name] ?? 0) + Math.round(l.spend);
  return { product: plan.product, audience: plan.audience, budget_usd: plan.budget, people_reached: Math.round(plan.forecast.reached), range: [Math.round(plan.forecast.reached_low), Math.round(plan.forecast.reached_high)],
    budget_moved_by_user: plan.steer ? pct(plan.steer.moved) : "none", matching_and_online: Math.round(plan.totals.online_matched), segments: plan.segments.filter((s) => s.chosen).map((s) => s.name), spend_by_country_usd: by };
};
function named(text) {
  const want = String(text).toLowerCase().trim(), alias = { usa: "united states", us: "united states", america: "united states", uk: "united kingdom", britain: "united kingdom", russia: "russian federation", korea: "republic of korea", "south korea": "republic of korea" }[want] ?? want;
  return world.countries.find((k) => k.name.toLowerCase() === alias) ?? world.countries.find((k) => k.name.toLowerCase().includes(alias));
}
const voice = makeVoice({ $, el, tools: {
  async plan_campaign(a) {
    closeLab();
    $("#product").value = String(a.product).slice(0, 80);
    $("#audience").value = String(a.audience).slice(0, 300);
    if (Number(a.budget) >= 100) $("#budget").value = Math.min(1e9, Number(a.budget));
    if (["buying power", "most people"].includes(a.goal)) $("#goal").value = a.goal;
    const r = await find();
    if (r === "planned") { openTab("plan"); return { did: `Planned: ${plan.product}`, ...summary() }; }
    return { did: r === "refused" ? "Request refused" : r === "review" ? "Waiting for your decision on the left" : "Could not plan", result: r === "review" ? "Borderline. The user must decide by pressing the button on the screen." : r };
  },
  async steer_country(a) {
    const c = named(a.country), now = plan && c && steer.share(c.iso);
    if (!plan) return { error: "There is no plan yet" };
    if (!c) return { error: "That country is not in the data" };
    const want = { "leave out": 0, less: now / 2, more: Math.max(0.05, now * 1.5), "set percent": Number(a.percent) / 100, "back to the model": null }[a.change];
    if (want === undefined || Number.isNaN(want)) return { error: "Say more, less, leave out, or a percentage" };
    openTab("plan");
    const r = await steer.set(c.iso, want);
    return want > 0.35 ? { ...r, note: "35% is the most one country can get" } : r;
  },
  async undo_change() { return plan ? steer.undo() : { error: "There is no plan yet" }; },
  async show_country(a) {
    const c = named(a.country);
    if (!c) return { error: "That country is not in the data" };
    closeLab();
    openCountry(c.iso);
    const m = plan?.countries[c.iso];
    return { did: `Showing ${c.name}`, country: c.name, adults: c.adults, internet_users_percent: c.internet, gdp_per_person_usd: c.gdp, matches_plan_percent: m && Math.round(m.share * 100), matching_and_online: m && Math.round(m.online_matched),
      planned_spend_usd: plan ? Math.round(plan.forecast.lines.filter((l) => l.iso === c.iso).reduce((t, l) => t + l.spend, 0)) : null };
  },
  async open_view({ view }) {
    if (view === "data lab") return { did: "Opened the Data lab", ...(await openLab()).summary() };
    if (view === "globe") { closeLab(); return { did: "Back to the globe" }; }
    if (view !== "can i trust it" && !plan) return { error: "There is no plan yet" };
    $("#side").hidden = false;
    return { did: `Opened ${view}`, says: openTab(TABS[view]) };
  },
  async generate_people() {
    const l = await openLab(), out = l.generate();
    return { did: "Made 5,000 new people", ...out };
  },
  async run_practice_campaign() {
    if (!plan) return { error: "There is no plan yet" };
    openTab("watch");
    await runCampaign.call({});
    return { did: "Ran two practice weeks", says: $("#tab-watch").innerText.slice(0, 2500) };
  },
} });
$("#talk").onclick = $("#talk-lab").onclick = () => voice.start({ title: "Audience Globe guide", hello: "Greet me in one short sentence, then suggest one thing I could ask you to do." });

// ---------- start ----------
document.querySelectorAll("[data-tab]").forEach((b, i, all) => {
  b.onclick = () => all.forEach((o) => { o.setAttribute("aria-selected", o === b); $(`#tab-${o.dataset.tab}`).hidden = o !== b; });
  b.onkeydown = (e) => { const d = { ArrowRight: 1, ArrowLeft: -1 }[e.key]; if (d) { const o = all[(i + d + all.length) % all.length]; o.focus(); o.click(); } };
});
document.querySelectorAll("[data-layer]").forEach((c) => (c.onchange = () => (c.dataset.layer === "news" ? paintNews() : globe.show(c.dataset.layer, c.checked))));
$("#spin").onclick = function () { const on = this.getAttribute("aria-pressed") !== "true"; this.setAttribute("aria-pressed", on); globe.spin(on); };
$("#brief").onsubmit = (e) => { e.preventDefault(); find(); };

try {
  world = await call("/api/world");
  world.byIso = Object.fromEntries(world.countries.map((c) => [c.iso, c]));
  const owner = world.countries.flatMap((c) => Array(c.people).fill(c.iso)); // people are stored country by country
  world.isoOf = (id) => owner[id];
  globe = await makeGlobe(({ person, iso }) => (person !== undefined ? openPerson(person) : openCountry(iso, false)));
  globe.news({}, false);
  globe.addPeople(new Float32Array(await (await fetch("/api/people")).arrayBuffer()));
  showTrust(await call("/api/report"));
  find();
} catch (e) {
  $("#verdict").replaceChildren(note(`The app could not start: ${e.message}. Is the Python server running?`, "bad"));
}
