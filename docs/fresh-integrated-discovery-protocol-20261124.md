# Fresh integrated discovery evaluation — 2026-11-24

Freeze before collection. This is an out-of-sample exploration of the unchanged V2
discovery inference, not the official V1 product promotion benchmark. Do not tune
prompts, merge criteria, or choose search arms after seeing results.

## Collection

Retain at most 100 distinct documents: 60 public user questions from Stack Exchange
(10 per site), and 40 public buyer competition notices from TED (10 per CPV prefix).
These are independent of the archived 55-document replay by observed document ID,
canonical URL and excerpt; they are not necessarily independent authors or markets.
The sample is a bounded cross-domain convenience sample, not a population estimate.
Use only official public read APIs, no credentials, no purchase or contact. A failed
source, quota stop, restricted access or shortfall stays visible; do not fill with
synthetic, stale, index-only, or already seen records. No silent fallback.

Frozen collection window: 2026-08-26 through 2026-11-23 UTC inclusive (90 calendar
days, tied to the unchanged V2 evaluation as-of date). Each listed arm has one
request, at most 50 returned rows, and at most 10 retained rows in returned order.
Stack Exchange sorts newest creation date first; TED uses service response order.

| Source | Arms | Target |
| --- | --- | ---: |
| Stack Exchange questions | graphicdesign, video, photo, writing, webapps, workplace | 60 |
| TED competition notices | 7934* marketing/advertising, 7953* translation, 7982* printing-related, 8042* e-learning | 40 |

Preserve exact public day, source ID, canonical URL, role and bounded source
excerpt; no author/buyer IDs or contact details in the retained data. Cap two
documents per observable account/organization within each platform without
claiming author independence. Exclude duplicate prior IDs, URLs, known procedure
IDs, repeated excerpts and sensitive data or unsafe topics. No model-based
relevance pre-screening: retain eligible negative or irrelevant cases to measure
abstention. No actual payment or award inferred from solicitation. Public questions
and tender excerpts have no observed followup; use the V2 single-observation input
path and preserve literal-excerpt provenance. Enterprise procurement is an economic
signal, not evidence of solo-founder eligibility or small buyer demand.

Official API documentation: https://api.stackexchange.com/docs/questions and
https://docs.ted.europa.eu/api/latest/search.html. Marketplace SDK documentation
requires OAuth (https://github.com/freelancer/freelancer-sdk-python); excluded from
this automated sample rather than assuming unauthenticated access.

## Evaluation

Bind the exact V2 implementation, prompts, schemas, model, collection protocol and
input hashes before inference. Analyze the fresh snapshot without combining with
the 55 development records, using the unchanged six-stage V2 runner. If fewer than
100 eligible documents are available, label the run partial and report exact counts;
do not claim 100-document evaluation. A completed V2 run is only an exploratory
review queue: its sorting is not the official PRD score. Audit up to 20 narrow
candidates; count EVIDENCE_BACKED + ACTIONABLE only where every original gate holds
after human review. Independently verify author/group independence, recent dates,
loss, money, observed current solutions and gaps, counter-evidence and founder fit.
If missing, record HOLD and the exact deficit, rather than promoting a broader
family's case count. Targets: >=5 audited qualified opportunities within 20, >=80%
positive precision when defined, median audit <=5 minutes. No official TOP20 is
claimed by the replay. No model/threshold changes during this evaluation.
