// Steering: a person fixes a country's share of the budget, the model splits the rest, and the app says what that did.
const MAX = 35, LIMIT = 10;

export function makeSteer({ el, p, note, meter, pct, usd, big, country, countries, openCountry, getPlan, replan }) {
  let shares = {}, log = [], asked = new Set(), problem = "", waiting = null;

  const spendOf = (plan) => plan.forecast.lines.reduce((o, l) => ({ ...o, [l.iso]: (o[l.iso] ?? 0) + l.spend }), {});
  const shareOf = (plan, iso) => (spendOf(plan)[iso] ?? 0) / plan.budget;
  const worthWord = () => (getPlan().goal === "buying power" ? "buying power" : "reach");

  async function apply(next, entry) {
    const before = getPlan(), old = shares;
    clearTimeout(waiting);
    if (Object.keys(next).length > LIMIT) { problem = `You can fix up to ${LIMIT} countries. Hand one back to the model first.`; return null; }
    shares = next;
    problem = "";
    const r = await replan();
    if (r === "replaced") return null;
    if (r !== "planned") { shares = old; problem = r; return null; }
    const now = getPlan();
    if (entry) {
      log.push({ ...entry, old, from: shareOf(before, entry.iso), to: shareOf(now, entry.iso), reached: now.forecast.reached - before.forecast.reached,
        worth: now.forecast.worth / before.forecast.worth - 1 });
    }
    return now;
  }
  // share: 0 to 0.35, or null to hand the country back to the model
  async function set(iso, share) {
    const next = { ...shares };
    if (share === null) delete next[iso];
    else next[iso] = Math.max(0, Math.min(MAX / 100, share));
    const ok = await apply(next, { iso });
    api.redraw();
    if (ok) document.querySelector(`#share-${iso}`)?.focus({ preventScroll: true });
    return ok ? describe(log.at(-1)) : { error: problem || "Something else changed first. Try again." };
  }
  async function undo() {
    const last = log.at(-1);
    if (!last) return { error: "There is nothing to undo" };
    if (await apply(last.old, null)) log.pop();
    api.redraw();
    return problem ? { error: problem } : { did: `Undid the change to ${country(last.iso).name}` };
  }
  async function startOver() {
    if (await apply({}, null)) log = [];
    api.redraw();
  }

  // Does the data back the change? Two facts: what the model's own forecast lost, and how well the country matches.
  function judge(c) {
    const plan = getPlan(), m = plan.countries[c.iso], cost = -c.worth;
    const kind = cost > 0.01 ? "against" : cost > 0.002 ? "small" : "free";
    const title = { against: "The model disagrees", small: "A small cost", free: "Costs almost nothing" }[kind];
    const effect = Math.abs(c.worth) < 0.0005 ? `No real change in ${worthWord()}` : `${pct(Math.abs(c.worth), 1)} ${c.worth < 0 ? "less" : "more"} ${worthWord()}`;
    const avg = pct(plan.world_share);
    const match = m.share_low > plan.world_share ? `more than the ${avg} average` : m.share_high < plan.world_share ? `less than the ${avg} average` : `which the data can't tell apart from the ${avg} average`;
    return { kind, title, effect, match: `${pct(m.share)} of adults there match, ${match}.` };
  }
  const people = (n) => (Math.abs(n) < 500 ? "about the same number of people" : `${big.format(Math.abs(n))} ${n < 0 ? "fewer" : "more"} people`);
  function describe(c) {
    const j = judge(c), s = getPlan().steer;
    return { did: `${country(c.iso).name}: ${pct(c.from)} to ${pct(c.to)}`, verdict: j.title, effect: `${j.effect}, ${people(c.reached)}`, match: j.match,
      people_reached: Math.round(getPlan().forecast.reached), budget_moved_by_user: pct(s?.moved ?? 0) };
  }

  const button = (text, onclick, cls = "") => el("button", { type: "button", className: cls, onclick }, text);
  function changeCard(c) {
    const j = judge(c);
    return el("div", { className: `change ${j.kind}`, role: "status" }, el("b", {}, j.title), p(`${j.effect}, and ${people(c.reached)}. ${j.match}`),
      button("Undo", undo));
  }

  function row(iso, spend, plan, last) {
    const share = spend / plan.budget, mine = iso in shares, model = plan.steer?.model_spend[iso] ?? (plan.steer ? 0 : spend);
    const amount = el("b", {}, usd.format(spend)), tag = el("span", { className: "soft small" }, pct(share));
    const slider = el("input", { type: "range", id: `share-${iso}`, min: 0, max: MAX, step: 1, value: Math.round(share * 100), ariaLabel: `${country(iso).name}, share of the budget` });
    slider.style.setProperty("--fill", `${(Math.round(share * 100) / MAX) * 100}%`);
    slider.oninput = () => { tag.textContent = `${slider.value}%`; amount.textContent = usd.format((slider.value / 100) * plan.budget); slider.style.setProperty("--fill", `${(slider.value / MAX) * 100}%`); };
    slider.onchange = () => { clearTimeout(waiting); waiting = setTimeout(() => set(iso, slider.value / 100), 250); };
    const lines = plan.forecast.lines.filter((l) => l.iso === iso);
    return el("li", { className: mine ? "mine" : "" },
      el("div", { className: "row-head" }, button(country(iso).name, () => openCountry(iso), "link"), amount),
      el("div", { className: "row-slide" }, slider, tag),
      el("div", { className: "small soft" }, lines.length ? lines.map((l) => `${l.channel} ${pct(l.spend / spend)}`).join(", ") : "Left out",
        mine && el("span", {}, `. You set this, the model had ${pct(model / plan.budget)}. `, button("Give it back", () => set(iso, null), "link"))),
      last?.iso === iso && changeCard(last));
  }

  // Ask about the places that get real money on the thinnest evidence.
  function question(plan) {
    if (asked.size >= 3) return null;
    const spend = spendOf(plan), doubt = (iso) => (plan.countries[iso].share_high - plan.countries[iso].share_low) / plan.countries[iso].share;
    const iso = Object.keys(spend).filter((i) => !(i in shares) && !asked.has(i) && spend[i] >= 0.04 * plan.budget && spend[i] <= 0.23 * plan.budget).sort((a, b) => doubt(b) - doubt(a))[0];
    if (!iso) return null;
    const m = plan.countries[iso], answer = (share) => () => { asked.add(iso); if (share === null) api.redraw(); else set(iso, share); };
    return el("div", { className: "ask" }, el("b", {}, `What do you know about ${country(iso).name}?`),
      p(`It gets ${usd.format(spend[iso])}, but the data is unsure: between ${pct(m.share_low)} and ${pct(m.share_high)} of adults there match.`),
      el("div", { className: "chips" }, button("It sells well there", answer((spend[iso] / plan.budget) * 1.5)), button("Leave it out", answer(0)), button("I don't know", answer(null))));
  }

  function view() {
    const plan = getPlan(), s = plan.steer, spend = spendOf(plan), last = log.at(-1);
    const isos = [...new Set([...Object.keys(spend), ...Object.keys(shares)])].sort((a, b) => (spend[b] ?? 0) - (spend[a] ?? 0));
    const add = el("select", { ariaLabel: "Add a country", onchange() { if (this.value) set(this.value, 0.05); } }, el("option", { value: "" }, "Add a country…"),
      countries().filter((c) => !isos.includes(c.iso) && plan.countries[c.iso]?.online_matched > 0).sort((a, b) => a.name.localeCompare(b.name)).map((c) => el("option", { value: c.iso }, c.name)));
    const list = el("ul", { className: "steer" }, isos.map((i) => row(i, spend[i] ?? 0, plan, last)));
    const gone = last && !isos.includes(last.iso) && el("div", {}, el("b", {}, country(last.iso).name), changeCard(last));
    return [
      s && el("div", { className: "whose" }, el("div", { className: "row-head" }, el("span", {}, "The model's plan"), el("b", {}, `You moved ${pct(s.moved)}`)), meter(1 - s.moved),
        p(`Against the model's own plan: ${people(plan.forecast.reached - s.model_reached)}, ${pct(Math.abs(s.worth_change), 1)} ${s.worth_change < 0 ? "less" : "more"} ${worthWord()}.`, "small"),
        button("Undo last", undo), " ", button("Start over", startOver)),
      el("h2", {}, "Where the money goes"), p("Drag a country to set its share. The model splits the rest again.", "soft small"),
      problem && note(problem, "bad"), question(plan), gone, list, add,
      log.length > 1 && el("details", {}, el("summary", {}, `Your ${log.length} changes`), el("ol", {}, log.map((c) => el("li", {}, `${country(c.iso).name}: ${pct(c.from)} to ${pct(c.to)}. ${judge(c).effect}.`)))),
      p(""), button("Download the brief", download)];
  }

  // A page that opens anywhere and prints. Built from elements, so typed text can't become markup.
  function brief() {
    const plan = getPlan(), f = plan.forecast, s = plan.steer, spend = spendOf(plan);
    const tr = (cells, tag = "td") => el("tr", {}, cells.map((c) => el(tag, {}, c)));
    const css = "body{font:16px/1.5 system-ui,sans-serif;max-width:46em;margin:2.5em auto;padding:0 1em;color:#14202b}table{border-collapse:collapse;width:100%}th,td{text-align:left;padding:6px 10px 6px 0;border-bottom:1px solid #ccd5dc;vertical-align:top}";
    const doc = el("html", { lang: "en" }, el("head", {}, el("meta", { httpEquiv: "Content-Type", content: "text/html; charset=utf-8" }), el("title", {}, `Campaign brief: ${plan.product}`), el("style", {}, css)),
      el("body", {}, el("h1", {}, `Campaign brief: ${plan.product}`), el("p", {}, `Made with Audience Globe on ${new Date().toLocaleDateString("en", { dateStyle: "long" })}.`),
        el("h2", {}, "Who should see it"), el("p", {}, plan.audience), el("p", {}, `Matched segments: ${plan.segments.filter((x) => x.chosen).map((x) => x.name).join(", ")}.`),
        el("h2", {}, "Forecast"), el("p", {}, `${big.format(f.reached)} people reached for ${usd.format(plan.budget)}, aiming for ${plan.goal}. If prices are 30% off, between ${big.format(f.reached_low)} and ${big.format(f.reached_high)}.`),
        el("h2", {}, "Budget by country"), el("table", {}, el("thead", {}, tr(["Country", "Spend", "Share", "Channels", "Set by"], "th")),
          el("tbody", {}, Object.entries(spend).sort((a, b) => b[1] - a[1]).map(([iso, x]) => tr([country(iso).name, usd.format(x), pct(x / plan.budget),
            f.lines.filter((l) => l.iso === iso).map((l) => `${l.channel} ${usd.format(l.spend)}`).join(", "), iso in shares ? "You" : "Model"])))),
        ...(s ? [el("h2", {}, "What you changed"), el("p", {}, `You moved ${pct(s.moved)} of the budget. Against the model's own plan: ${people(f.reached - s.model_reached)}, ${pct(Math.abs(s.worth_change), 1)} ${s.worth_change < 0 ? "less" : "more"} ${worthWord()}.`),
          el("ol", {}, log.map((c) => el("li", {}, `${country(c.iso).name}: ${pct(c.from)} to ${pct(c.to)}. ${judge(c).title}: ${judge(c).effect.toLowerCase()}. ${judge(c).match}`)))] : []),
        el("h2", {}, "Read this first"), el("p", {}, "The people are synthetic. Prices, channel habits and how common each interest is are assumptions, not market data. Use this to compare ideas, not to set a real budget.")));
    return `<!doctype html>\n${doc.outerHTML}`;
  }
  function download() {
    const a = el("a", { href: URL.createObjectURL(new Blob([brief()], { type: "text/html" })), download: "campaign-brief.html" });
    a.click();
    setTimeout(() => URL.revokeObjectURL(a.href), 5000);
  }

  const api = { set, undo, view, brief, shares: () => shares, share: (iso) => shareOf(getPlan(), iso), redraw() {}, reset() { shares = {}; log = []; asked = new Set(); problem = ""; clearTimeout(waiting); } };
  return api;
}
