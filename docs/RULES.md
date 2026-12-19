# RULES: what qualifies, how each gate is checked, and what the judgment files look like

Source of truth: `SOP/DTM-SOP-1.docx`, `DTM-SOP-2.docx`, `DTM-SOP-3.docx` (v2.0). Where this file and an SOP disagree, the SOP wins and this file is wrong. All values below live in `config/dtm.toml`.

## 1. The target
One row = one verified decision-maker at one verified Canadian company, with the full SOP 03 section 6.2 schema (21 columns, exact order in `config/dtm.toml` `[sheet].columns`). Only `APPROVED_FINAL` records ever reach the sheet. Quality over volume: a short list of correct rows is a good result; a wrong person is a failure.

Pipeline = the three SOPs run in order, each with its own six gates and its own reason codes:

```
discover -> scan -> [Claude reads] -> sop01 (PASS_TO_SOP02) -> owners -> verify -> [Claude reads] -> sop02 (PASS_TO_SOP03) -> qc (SOP 03) -> hold -> append (only when asked)
```

## 2. Ideal company (SOP 01 s3-s6)
Canadian headquarters, or a verifiable active Canadian operating entity / delivery team. No headcount cap. Must fit one of:

| Cat | Who | Needs concrete proof of |
|---|---|---|
| P1 | Agentic AI / AI workflow automation builders | multi-step agent or workflow products where guardrails, evaluation or human approval matter |
| P2 | AI engineering, integration and implementation consultancies | custom AI delivered into client production environments |
| P3 | Technology consultancies and MSPs with an AI practice | an AI / intelligent-automation / managed-AI service line |
| P4 | Software and SaaS companies integrating AI | live AI features, or complex AI-assisted engineering / QA / ops |
| P5 | Operations-heavy firms with recurring, rules-driven workflows | named workflows (reconciliation, compliance checks, onboarding, recurring briefings) with visible review/exception friction |

Never qualify on the words "AI", "machine learning", "automation" or "digital transformation" alone (SOP 01 s2.2).

**Excluded:** single-prompt copy generators and chatbot skins (P1); non-technical recruiters, creative/marketing agencies, IT resellers (P2); hardware-only resellers, break-fix IT, telecom brokers (P3); legacy vendors with zero AI integration (P4); a finance/legal/accounting firm chosen only for its sector (P5). Non-Canadian-only companies, defunct or absorbed entities.

## 3. Gates and who enforces them
`gates.py` only **downgrades**: it never turns a REJECT/ESCALATE into a pass. A `[VERIFIED]` claim must carry a URL and a quote, and the quote must appear in text this pipeline actually saved for that URL (`web.quote_verified`). That is how "zero fabricated citations" is enforced.

**SOP 01 (company), codes R01-NON-CANADIAN, R02-HYPE-ONLY, R03-EXCLUDED-MODEL, R04-INACTIVE-ENTITY**

| Gate | Enforced by |
|---|---|
| 1 Input and Canada | name, canonical URL on the scanned domain, Canadian province, a `[VERIFIED]` claim whose saved quote shows a Canadian address / province / postal code |
| 2 Source and contradiction | every claim audited; any `contradictions` entry escalates |
| 3 Category and anti-hype | P1-P5 chosen; at least one `[VERIFIED]` workflow quote containing concrete workflow wording (`workflow_terms`), else DEFECT_HYPE_OVERREACH escalation |
| 4 Opportunity | one of the six SOP types; supported by `[VERIFIED]` facts plus an explicit `[REASONABLE INFERENCE]` |
| 5 Correction loop | open questions -> `NEEDS_CORRECTION`: ONE targeted `run.py search`, set `correction_done`, re-judge. Gaps left after that escalate |
| 6 Independent final | label audit and schema completeness; output PASS_TO_SOP02 / REJECT (code) / ESCALATE |

**SOP 02 (decision-maker), codes R02-WRONG-ROLE, R02-DEPARTED, R02-NO-WORKFLOW-AUTHORITY, R02-NO-CONTACT-PATH**

| Gate | Enforced by |
|---|---|
| 1 Upstream and designation | parent is PASS_TO_SOP02; title matches a SOP designation (same-title synonyms only, EN+FR); tier fits the company's category and opportunity |
| 2 Current employment | a `[VERIFIED]` employment quote naming the person, on the company's own site or from two independent sources |
| 3 Responsibility | four written points (owned workflow, alignment, DTM mechanism, authority) + a `[VERIFIED]` scope quote with real content beyond name and title + a `[REASONABLE INFERENCE]` |
| 4 LinkedIn and channels | 6-month activity status; LinkedIn and e-mail judged independently; one missing channel never disqualifies |
| 5 Selection | 1 contact per company; a second needs `dual_track` plus a written reason; co-equal executives escalate |
| 6 Audit | label audit and schema |

LinkedIn URLs and e-mails are **never typed into a judgment**: judgments cite a `person_id`; the script copies the URL from the saved page link or result.

**SOP 03 (independent QC)**: `qc.py` re-reads primary sources itself (fresh fetches, bypassing the cache) and assigns the five dimensions: `EMP_*`, `LI_*`, `EMAIL_*`, `RELEVANCE_*`, final disposition (matrix in `gates.channel_disposition`). One bounded correction cycle is the only time a search credit is spent. Codes R03-FAILED-CANADA-OR-HYPE, R03-EMPLOYMENT-INVALID, R03-RELEVANCE-UNSUPPORTED, R03-NO-VERIFIED-CHANNEL.

## 4. Evidence examples (invented, for calibration only)
- **Strong:** "We design, build and deploy multi-agent AI workflows into production for enterprise clients, including a governed review pipeline." (what, for whom, how)
- **Strong (P5):** "Our controllers run month-end reconciliation and invoice verification for 40 clients, with a second-reviewer approval step."
- **Acceptable:** "We offer AI implementation and integration services to mid-market companies." (a stated service; say so in the thesis)
- **Fails:** "We are an innovative leader in artificial intelligence and digital transformation." (buzzwords: R02-HYPE-ONLY)
- **Fails:** a blog post about AI, a tool-vendor customer page, a cookie notice, a job ad for an unrelated role.

## 5. Decision-maker titles (SOP 02 s2.1, verbatim, config `[tiers.*]`)
- Tier 1 Executive: Founder, Co-Founder, Chief Executive Officer, Chief Technology Officer, Chief AI Officer, Chief Operating Officer (FR synonyms: fondateur/fondatrice, cofondateur, PDG / président-directeur général / chef de la direction, chef de la technologie, chef de l'exploitation).
- Tier 2 AI Eng & Impl, Tier 3 Eng & Tech, Tier 4 Partnerships, Tier 5 Ops & Workflow: the lists in the SOP (see `dtm.toml`). `VP of X` also matches `Vice President, X` and `VP X`.
- Junior, IC, HR, recruiting, sales and marketing titles are R02-WRONG-ROLE.

## 6. Judgment files (what Claude writes after reading `review_sop01.txt` / `review_sop02.txt`)
Claim `kind` values: SOP 01 = `canada`, `workflow`, `opportunity`; SOP 02 = `employment`, `scope`, `activity`. `basis` lists claim ids. Tags: `VERIFIED` | `REASONABLE INFERENCE` | `UNSUPPORTED ASSUMPTION`.

```json
// SOP 01: data/rounds/r1/j01.json (a list of these)
{"domain": "acme.ca", "decision": "PASS_TO_SOP02", "company_name": "Acme AI Inc.", "canonical_url": "https://acme.ca",
 "city": "Toronto", "province": "Ontario", "size_note": "about 30 staff, AI engineering team",
 "priority": "P2", "secondary_priority": "", "workflow_summary": "...",
 "primary_opportunity": "AI Implementation Partnership", "secondary_opportunity": "",
 "claims": [
   {"id": "c1", "tag": "VERIFIED", "kind": "canada", "text": "Toronto office", "url": "https://acme.ca/contact", "quote": "100 King Street West, Toronto, ON M5X 1A9, Canada"},
   {"id": "c2", "tag": "VERIFIED", "kind": "workflow", "text": "...", "url": "https://acme.ca/services", "quote": "<sentence copied from the saved page>"},
   {"id": "c3", "tag": "REASONABLE INFERENCE", "kind": "opportunity", "text": "...", "basis": ["c1", "c2"]}],
 "gate_basis": {"canada": ["c1"], "workflow": ["c2"], "opportunity": ["c2", "c3"]},
 "open_questions": [], "contradictions": [], "correction_done": false}
// To reject: {"domain": "x.ca", "decision": "REJECT", "reject_code": "R02-HYPE-ONLY", "reason": "..."}

// SOP 02: data/rounds/r1/j02.json (person_id comes from review_sop02.txt)
{"person_id": "P-001", "decision": "PASS_TO_SOP03", "tier": "t1",
 "owned_workflow": "...", "alignment": "...", "dtm_mechanism": "...", "authority": "...",
 "claims": [{"id": "e1", "tag": "VERIFIED", "kind": "employment", "text": "...", "url": "...", "quote": "..."},
            {"id": "s1", "tag": "VERIFIED", "kind": "scope", "text": "...", "url": "...", "quote": "..."},
            {"id": "s2", "tag": "REASONABLE INFERENCE", "kind": "scope", "text": "...", "basis": ["e1", "s1"]}],
 "gate_basis": {"employment": ["e1"], "scope": ["s1", "s2"], "activity": []},
 "linkedin_activity": "UNVERIFIED_ACTIVITY", "activity_note": "", "email_use": true,
 "dual_track": false, "dual_track_reason": "", "open_questions": [], "correction_done": false}
```

## 7. Choices I made where the SOP or your inputs were silent (please review)
1. **Sheet.** Resolved: a dedicated DTM sheet (`1uztbb...oWsg`, tab `Sheet1`, empty). The pipeline writes only to that tab and never writes the header unless you say so. The old VFX sheet is no longer referenced.
2. **Titles not on the SOP list** (President, Owner, Managing Director, Partner, Principal, General Manager, any "Head of / Director" outside the lists) are **escalated to a human**, not passed or failed. The VFX pipeline accepted these; the SOP does not list them.
3. **1 contact per company** (SOP 02 s2.2 standard). A second needs dual-track evidence.
4. **E-mail.** No address is ever guessed from a pattern (SOP 03 escalates guessed patterns). Sources are the company site and the lead finder. `EMAIL_VERIFIED_VALID` needs a provider "valid" status **and** a live MX record; nothing probes mailboxes (no SMTP), so most addresses will read `EMAIL_CATCHALL_OR_UNVERIFIED`, which SOP 03 allows with a transparent caveat. A real mailbox verifier is an open decision.
5. **LinkedIn 6-month activity.** Public search results rarely show dates, so most profiles will be `UNVERIFIED_ACTIVITY` (still fully eligible per the SOP). `CONFIRMED_ACTIVE_6M` is only kept when a saved source shows an observed signal.
6. **Target 50** (= the SOP 03 first-50-records human audit) and test caps **$5 Apify / 150 Tavily credits** are placeholders in `dtm.toml`. The Tavily test cap was not specified.
7. **Canada filter on discovery** uses Maps `countryCode == CA`; the site itself must still prove it at SOP 01 Gate 1.
8. Reading evidence (Gates 3-4 of SOP 01, 3 of SOP 02) is Claude's job in the loop, as in the VFX pipeline; scripts only collect dossiers and enforce rules.
