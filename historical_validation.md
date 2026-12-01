# Historical validation: examples and failure modes

This is an event-study specification, not a claim that news caused every subsequent return. Run `python backtest.py` to calculate adjusted-close returns at 1, 20, 60, 120 and 240 trading days and 240-day maximum drawdown.

## Cases the process should have surfaced

### 1. Astra Microwave Products — direct, high-quality

On 28 March 2024 the company disclosed ₹385.58 crore of MPR subsystem orders from Bharat Electronics with a 36-month execution period. This checks the important boxes: primary filing, named customer, quantified value, defined deliverable and execution period. Contemporary reporting said the share rose nearly 14% that day; monthly data show a March 2024 close of ₹596.45, April close of ₹697.10 and May close of ₹865.75. This is a strong example of a catalyst that the repaired direct matcher should surface.

Sources:
- https://nsearchives.nseindia.com/corporate/ASTRAMICRO_28032024140113_Orderbookintimation.pdf
- https://www.businesstoday.in/markets/company-stock/story/astra-microwave-stock-rises-bel-orders-rs-38558-crore-423262-2024-03-28
- https://stockpricearchive.com/yearly-data/ASTRAMICRO/2024/

### 2. Transformers & Rectifiers — direct

The 24 February 2024 filing states that POWERGRID awarded ₹232 crore for specified 500 MVA transformers, with completion within 21 months. It should enter the direct queue, then be tested for order/revenue materiality, margin, working capital and customer concentration.

Source: https://nsearchives.nseindia.com/corporate/TRIL_26022024090433_IntimationOrderPGCIL24022024.pdf

### 3. HBL Engineering — direct

The 14 December 2024 filing states a ₹1,522.40 crore order for onboard Kavach/TCAS equipment in 2,200 locomotives, to be completed within 12 months. This is exactly the combination of sector tailwind and material company-level order the radar is intended to detect.

Source: https://www.bseindia.com/xml-data/corpfiling/AttachHis/07a0a3b1-2b70-4003-8322-9ecf4dfde4c3.pdf

### 4. HAL Su-30MKI deal — adjacent hypothesis

On 12 December 2024 the Ministry of Defence signed an approximately ₹13,500 crore contract with HAL for 12 Su-30MKI aircraft; the release said indigenous content would be 62.6%. That is an appropriate trigger to inspect evidence-backed Indian aerostructure/component suppliers. The radar maps Dynamatic Technologies as an adjacent aerospace name but labels it WATCHLIST until a program-specific order or content figure is confirmed. This is the right use of second-order logic: surface the name and explain the link without pretending pass-through is guaranteed.

Sources:
- https://pib.gov.in/PressReleasePage.aspx?PRID=2083948
- https://dynamatics.com/annual-reports.aspx

## Cases where naive catalyst scanning fails

### 5. Gensol Engineering — headline looked strong, governance destroyed the thesis

The company announced 30,000 EV “pre-orders” in January 2025. SEBI later recorded that the underlying documents were non-binding MOUs without price or delivery schedules; its investigation also described debt-service defaults and prima-facie fund diversion. Contemporary reporting described a 91% collapse from the peak. A headline-only model would have produced a dangerous false positive. The repaired process treats `pre-order`, MOU/L1 language, missing price/delivery, debt downgrades and governance actions as penalties or hard blocks.

Sources:
- https://www.bseindia.com/xml-data/corpfiling/AttachHis/602440a8-a4e5-4d34-875c-7a5b0c4fafbc.pdf
- https://www.sebi.gov.in/sebi_data/attachdocs/jul-2025/confirm_order_gensol_engg.pdf
- https://economictimes.indiatimes.com/markets/stocks/news/after-a-91-crash-90-lakh-retail-investors-trapped-with-gensol-engineering-shares/articleshow/120344264.cms

### 6. Borosil Renewables — correct value chain, wrong economics

Domestic solar capacity is a genuine demand tailwind for solar glass, so Borosil can be a valid adjacent name. But it reported a ₹53.32 crore Q4 loss in May 2024 and later a ₹13.13 crore Q2 loss amid sharply lower imported-glass pricing. This demonstrates why “sector boom → supplier buy” fails: import pricing, utilisation, energy cost and financial quality can overwhelm demand growth. The adjacent map should surface it, while financial/risk checks can downgrade or reject it.

Sources:
- https://www.cnbctv18.com/market/borosil-renewables-shares-tank-more-than-5-after-weak-q4-earnings-19418797.htm
- https://www.mercomindia.com/silicon-price-drop-plunges-borosil-into-a-%E2%82%B9131-million-loss-in-q2

## Backtest cautions

- Reconstruct the point-in-time small-cap universe; today's membership creates survivorship bias.
- Use the first tradable session after publication, especially for after-market filings.
- Preserve failures and data gaps; do not tune thresholds on these examples.
- Compare against an index and include maximum drawdown, not only endpoint return.
- Adjacent beneficiaries need a separate hit-rate because their revenue pass-through is less certain than direct orders.
