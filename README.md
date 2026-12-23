# Audience Globe

**Live: https://audience-globe.onrender.com** (free hosting, so the first visit can take a minute to wake up)

Describe a product and who should see it. The app checks the request, finds matching synthetic people around the
world, forecasts what a budget would reach, shows what people said about the product in the last 30 days, and
practises spotting trouble in a running campaign. Everything is drawn on a night-time globe.
You can **steer the plan**: set a country's share of the budget, and the app splits the rest again and says what your change cost.
The **Data lab** compares the synthetic people with real ones and runs the neural network in your browser, and you can **talk** to
the app, or to one of its synthetic people.

**It is a learning project. The people are synthetic, and prices and interests are assumptions. Don't set a real budget with it.**

## Run it

Needs Python 3.13, Node 22 or later, and git.

```powershell
python -m venv .venv
.venv\Scripts\python -m pip install -r requirements.txt
.venv\Scripts\python -m engine.fetch
cd web; npm install; npm run build; cd ..
.venv\Scripts\python -m engine.api
```

Then open http://localhost:8010. The built data is in the repo. To train the network and rebuild everything
yourself, run `python -m engine.prepare` (one to two minutes). No key or account is needed for any of this.

To switch on voice, copy `.env.example` to `.env` and set `BOSON_API_KEY` ([Boson AI](https://www.boson.ai/workspace)).

To switch on the two AI buttons (ask synthetic people, draft adverts), copy `.env.example` to `.env` and set
`GEMINI_API_KEY`, or `OLLAMA_MODEL` for a free local model. Without either they say they are off.

## How it works

| Step | Method | Code |
|---|---|---|
| Synthetic people | A variational autoencoder (PyTorch) learns from 30,388 real US census records | `engine/vae.py` |
| Every country | Iterative proportional fitting to World Bank totals for age, sex and degrees | `engine/population.py` |
| 1. Request check | Logistic regression on BGE sentence embeddings: allow, ask a person, or refuse | `engine/matching.py` |
| 2. Audience match | Semantic search over 1,359 IAB audience segments | `engine/matching.py` |
| 3. Forecast | Diminishing-returns curves, and the split where the last dollar is worth the same everywhere | `engine/planning.py` |
| 4. Campaign checks | Five statistical checks, marked against hidden faults | `engine/planning.py` |
| Last 30 days | Posts from the last30days engine, news volume by country from GDELT | `engine/signals.py` |
| Data lab | Column, relationship and country comparisons; the decoder runs in JavaScript | `engine/lab.py`, `web/src/lab.js` |
| Steering | A person fixes a country's share, the model splits the rest; every change is measured against the model's own plan, with undo and a downloadable brief | `engine/planning.py`, `web/src/steer.js` |
| Voice | Boson AI Higgs Realtime, speech to speech, with tools that act on the screen | `engine/voice.py`, `web/src/voice.js` |
| Generative AI | Strictly read persona polls, and advert drafts (optional) | `engine/genai.py` |
| Globe | CesiumJS with NASA city lights | `web/src` |

## How good is it?

| Test on 15,149 people the network never saw | Real records | Network | Shuffled columns |
|---|---|---|---|
| Can a classifier tell it from real? (AUC, 0.50 is best) | 0.50 | 0.54 | 0.83 |
| Trained on it, how well is income predicted? (AUC) | 0.88 | 0.87 | 0.45 |
| Rows that also occur in the training data / in unseen data | 91% / 82% | 77% / 78% | 45% / 45% |

- **Request check:** stopped 36 of 36 harmful test requests, and also 10 of 48 fair ones (9 go to a person, 1 is refused).
  The test is small and has the same author as the training examples.
- **Relationships are American, from 1994.** Without local degree totals, the network misses a country's share of
  graduates by 12.3 points on average. Traits that are not fitted may be off by as much.
- **Assumed, not measured:** how common each interest is, who leans towards it, prices, click rates and channel use.
- **Campaign results are simulated**, so the checks' score says they work on these faults, not on real campaigns.
- The last30days engine searches Reddit, Hacker News, Polymarket and GitHub. Any source that can't be reached is named in the app.

## Voice, safely

The browser never gets the Boson key. Audio goes through this app's server, which sets the instructions, drops any message it
doesn't know, and stops at limits: 4 minutes per conversation, 40 minutes a day for everyone, two people at once. The daily count
resets if the server restarts, so also set a monthly cap in your Boson account. Voice is sent to Boson AI and is not stored by this app.

A synthetic person's answers are a language model's guess, not survey data.

## Host it

On Render, a Python web service on the free plan:

- Build: `pip install -r requirements-server.txt && python -m engine.fetch && cd web && npm ci && npm run build`
- Start: `python -m engine.api`
- Environment: `BOSON_API_KEY` for voice (optional)

## Tests

```powershell
.venv\Scripts\python -m pytest -q
```

Voice is tested against a stand-in for Boson. `python -m tests.fake_boson` runs the whole app against it, at no cost.

## Credits

- The four steps (moderation, matching, forecasting, correction) follow the idea on Tausif Ahmed's ShyftLabs poster at the
  University of Toronto's Applied Research in Action event. This is separate work with its own code and data.
- Steering follows the idea in Muijlwijk et al. (2024), [Benefits of Human-AI Interaction for Expert Users Interacting with Prediction Models](https://doi.org/10.1145/3640543.3645205): let people adjust a model's prediction instead of only accepting or rejecting it.
- The look is inspired by [God's Eye View](https://github.com/bilawalsidhu/gods-eye-view) by Bilawal Sidhu. No code is copied.
- [last30days](https://github.com/mvanhorn/last30days-skill) by Matt Van Horn (MIT), downloaded at a fixed version.
- Voice by [Boson AI](https://www.boson.ai) Higgs Realtime.
- Data: [UCI Adult](https://archive.ics.uci.edu/dataset/2/adult) (CC BY 4.0), World Bank (CC BY 4.0),
  [IAB Audience Taxonomy 1.1](https://github.com/InteractiveAdvertisingBureau/Taxonomies) (CC BY 3.0), Natural Earth (public domain),
  [GDELT](https://www.gdeltproject.org), NASA GIBS Black Marble.
