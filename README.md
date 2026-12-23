# Audience Globe

Describe a product and who should see it. The app checks the request, finds matching synthetic people around the
world, forecasts what a budget would reach, shows what people said about the product in the last 30 days, and
practises spotting trouble in a running campaign. Everything is drawn on a night-time globe.

**It is a learning project. The people are synthetic, and prices and interests are assumptions. Don't set a real budget with it.**

## Run it

Needs Python 3.13, Node 22 or later, and git.

```powershell
python -m venv .venv
.venv\Scripts\python -m pip install -r requirements.txt
.venv\Scripts\python -m engine.prepare
cd web; npm install; npm run build; cd ..
.venv\Scripts\python -m engine.api
```

Then open http://localhost:8010. `engine.prepare` takes one to two minutes. No key or account is needed.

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
| Generative AI | Strictly read persona polls, and advert drafts (optional) | `engine/genai.py` |
| Globe | CesiumJS with NASA city lights | `web/src` |

## How good is it?

| Test on 15,149 people the network never saw | Real records | Network | Shuffled columns |
|---|---|---|---|
| Can a classifier tell it from real? (AUC, 0.50 is best) | 0.50 | 0.54 | 0.82 |
| Trained on it, how well is income predicted? (AUC) | 0.88 | 0.87 | 0.48 |
| Rows that also occur in the training data / in unseen data | 91% / 82% | 77% / 78% | 49% / 49% |

- **Request check:** stopped 36 of 36 harmful test requests, and also 10 of 48 fair ones (9 go to a person, 1 is refused).
  The test is small and has the same author as the training examples.
- **Relationships are American, from 1994.** Without local degree totals, the network misses a country's share of
  graduates by 12.3 points on average. Traits that are not fitted may be off by as much.
- **Assumed, not measured:** how common each interest is, who leans towards it, prices, click rates and channel use.
- **Campaign results are simulated**, so the checks' score says they work on these faults, not on real campaigns.
- The last30days engine searches Reddit, Hacker News, Polymarket and GitHub. Any source that can't be reached is named in the app.

## Tests

```powershell
.venv\Scripts\python -m pytest -q
```

## Credits

- The four steps (moderation, matching, forecasting, correction) follow the idea on Tausif Ahmed's ShyftLabs poster at the
  University of Toronto's Applied Research in Action event. This is separate work with its own code and data.
- The look is inspired by [God's Eye View](https://github.com/bilawalsidhu/gods-eye-view) by Bilawal Sidhu. No code is copied.
- [last30days](https://github.com/mvanhorn/last30days-skill) by Matt Van Horn (MIT), downloaded at a fixed version.
- Data: [UCI Adult](https://archive.ics.uci.edu/dataset/2/adult) (CC BY 4.0), World Bank (CC BY 4.0),
  [IAB Audience Taxonomy 1.1](https://github.com/InteractiveAdvertisingBureau/Taxonomies) (CC BY 3.0), Natural Earth (public domain),
  [GDELT](https://www.gdeltproject.org), NASA GIBS Black Marble.
