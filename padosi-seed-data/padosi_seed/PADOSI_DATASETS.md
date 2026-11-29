# Padosi: dataset shortlist (Paytm Build for India AI Hackathon, Mumbai)

The hackathon gives out no datasets or Paytm/Soundbox APIs, so bring your own data and simulate the payments.
No real Indian dataset has merchant ID, customer ID and timestamp together. The plan is to use **real Mumbai merchants** and **simulate the Paytm transactions**, with the simulation's numbers shaped by the datasets below.

## 1. Merchants: location, category, opening hours (PostGIS `merchants` table)

| Pick | Dataset | Why | Licence |
|---|---|---|---|
| ⭐ 1 | [Zomato Restaurants in India (Kaggle)](https://www.kaggle.com/datasets/rabhar/zomato-restaurants-in-india) | The only one with **lat/long, timings and type** (Café, Dessert Parlour, Quick Bites). Filter `city=='Mumbai'`, dedupe on `res_id`, parse `timings` | Unknown (scraped, 2019) |
| ⭐ 2 | OpenStreetMap via Overpass (query below) | Real, current: about **2,576 Mumbai food POIs**, about 18% with `opening_hours` | ODbL (credit OSM) |
| 3 | [india-public-overture-places (HF)](https://huggingface.co/datasets/therajasekhar/india-public-overture-places) | 2.74M India POIs with lat/long, category and confidence. Densest; no hours | CDLA-Permissive (upstream) |
| 4 | [Mumbai Restaurant Reviews: Google Maps (Kaggle)](https://www.kaggle.com/datasets/zaidpatel9597/mumbai-restaurant-reviews-google-maps-api) | May 2025, **opening hours + price level**, grouped by local-train station area. Needs geocoding | Unknown |
| 5 | [BharatPOI (Kaggle)](https://www.kaggle.com/datasets/mansiaggarwal88/bharatpoi-india-places-intelligence-dataset) | 509k OSM-based POIs with H3 indexes and `poi_count_500m`. Non-food merchants (kirana, pharmacy) | ODbL |
| 6 | [Swiggy_Zomato_Compare_Data (HF)](https://huggingface.co/datasets/shambhuraje/Swiggy_Zomato_Compare_Data) | Synthetic, but has **open/close times, cost per person, commission %, repeat-customer %**: seed data for the perk and margin logic | CC-BY-4.0 |

Backups with clean CC0 licences: [Zomato Restaurants Data](https://www.kaggle.com/datasets/shrutimehta/zomato-restaurants-data) (Delhi-heavy) and [Zomato Pune/Bangalore](https://www.kaggle.com/datasets/aestheteaman01/zomato-restaurant-caf-dataset-pune-bangalore).

Overpass QL (paste into https://overpass-turbo.eu, export GeoJSON, load with `ogr2ogr -f PostgreSQL PG:"..." mumbai_food.geojson -nln merchants`):
```
[out:json][timeout:120][bbox:18.89,72.77,19.28,73.00];
(
  nwr["amenity"~"^(restaurant|cafe|fast_food|ice_cream|food_court|bar|pub)$"]["name"];
  nwr["shop"~"^(bakery|confectionery|pastry|sweets|tea|coffee)$"]["name"];
);
out center tags;
```

## 2. Busy and quiet hours: hourly payment patterns

| Dataset | Why | Licence |
|---|---|---|
| ⭐ [UPI Transactions 2024 (Kaggle)](https://www.kaggle.com/datasets/skullagos5246/upi-transactions-2024-dataset) | Indian (synthetic), with timestamp, **merchant category (Food, Grocery, …)** and hour_of_day/day_of_week. Gives hour-of-day curves per category | CC0 |
| [Coffee Shop Sales (Kaggle)](https://www.kaggle.com/datasets/ahmedabbas757/coffee-sales) | Hourly café sales for 3 stores (~149k rows) | LGPL-3.0 |
| [French Bakery Sales (Kaggle)](https://www.kaggle.com/datasets/matthieugimbert/french-bakery-daily-sales) | Real POS data, 234k rows, time of day for dessert/bakery | Restrictive; use for patterns only |
| [Online UPI Transactions (Kaggle)](https://www.kaggle.com/datasets/deelipsolanki/online-upi-transactions) | Real UPI timing from one Indian store, to check the simulated curves against | Apache 2.0 |

Popular-times data is not freely available for India. BestTime.app and Outscraper are paid.

## 3. "Next stop" matching: co-visit sequences

| Dataset | Why | Licence |
|---|---|---|
| ⭐ [Sparkov fraud dataset (Kaggle)](https://www.kaggle.com/datasets/kartik2112/fraud-detection) | Same customer paying at many merchants, with **merchant lat/long + category + time** (US). Mine pairs of payments at merchant A then a nearby merchant B | CC0 |
| ⭐ [Sparkov generator (GitHub)](https://github.com/namebrandon/Sparkov_Data_Generation) | **Use it to generate a simulated Mumbai Paytm ledger**: plug in the Mumbai merchants above and the UPI hourly curves | MIT |
| [FourSquare NYC check-ins (HF)](https://huggingface.co/datasets/yyh11/FourSquare_checkin) | 227k check-ins with user, venue category, lat/long and time. Learn which category tends to follow which (restaurant to dessert) | Apache-2.0 (cite Yang et al. 2015) |
| [FourSquare-NYC-POI LLM prompts (HF)](https://huggingface.co/datasets/w11wo/FourSquare-NYC-POI) | Ready-made "what's next?" LLM prompts, to test the matcher | Not stated |
| [Zomato cart add-on sessions (HF)](https://huggingface.co/datasets/jason1966/abdullahsafwan333_zomato-cart-add-on-sessions-dataset) | ~100k rows of suggestion vs acceptance, a stand-in for **referral acceptance rate** | Unknown |
| [Financial Transactions (Kaggle)](https://www.kaggle.com/datasets/computingvictor/transactions-fraud-datasets) | ~13M transactions, client → merchant_id + MCC, for a larger co-visit model | Apache 2.0 |

## 4. AI features: rule parsing, tool calling, perks, summaries

| Dataset | Use | Licence |
|---|---|---|
| [Hermes function-calling v1 (HF)](https://huggingface.co/datasets/NousResearch/hermes-function-calling-v1) | Templates for turning a plain-language rule into a structured JSON referral rule | Apache-2.0 |
| [Glaive function-calling v2 (HF)](https://huggingface.co/datasets/glaiveai/glaive-function-calling-v2) | Few-shot tool-call examples | Apache-2.0 |
| [Berkeley Function-Calling Leaderboard (HF)](https://huggingface.co/datasets/gorilla-llm/Berkeley-Function-Calling-Leaderboard) | Tests whether the agent refuses or asks a clarifying question | Apache-2.0 |
| [Zomato Bangalore w/ reviews (HF)](https://huggingface.co/datasets/ManikaSaini/zomato-restaurant-recommendation) | Real Indian reviews and menus for perk wording and summaries | Not stated (scraped) |

There is no Hinglish dataset of owner rules. Write 50–100 pairs yourselves (e.g. "dusre restaurant ko mat bhejo" → `{block_categories:["restaurant"]}`) to use as a test set.

## 5. Real numbers for the pitch slides
- [PhonePe Pulse](https://github.com/PhonePe/pulse): merchant payment volume by district, including Mumbai (CDLA-Permissive-2.0)
- [india-upi-ecosystem-2018-2025 (HF)](https://huggingface.co/datasets/prasad-gade05/india-upi-ecosystem-2018-2025) and [NPCI UPI statistics](https://www.npci.org.in/what-we-do/upi/upi-ecosystem-statistics)

## Recommended build pipeline
1. **Merchants:** load OSM Overpass Mumbai food POIs into PostGIS, enrich with Zomato India (Mumbai rows) for timings and type, and fill missing hours with category defaults.
2. **Pick 1–2 demo lanes** (e.g. Bandra Hill Road, Lower Parel) and take 20–50 merchants within 400 m of each other (`ST_DWithin`).
3. **Hourly curves** per category from UPI 2024, plus the coffee and bakery data.
4. **Simulated Paytm ledger:** Sparkov, configured with the Mumbai merchants, Indian categories and those hourly curves.
5. **Next-stop priors:** category transition probabilities from the Foursquare check-ins, then scoring on distance, opening status and hour fit.
6. **LLM:** a JSON schema for referral rules (Hermes-style), plus your own Hinglish test set.

Licence caveat: Zomato, Swiggy and Google scrapes are fine for a hackathon demo, but don't present them as production data. Credit OSM and Overture on screen.
