# DTM Canada B2B lead pipeline

Finds, qualifies and independently verifies Canadian companies and their decision-makers for DTM (Janus OS + Arbiter), following SOP 01 (company), SOP 02 (decision-maker) and SOP 03 (independent QC). Built on the structure of the VFX pipeline, but the rules, gates, reason codes and output schema are the DTM SOPs'.

```
CLAUDE.md  README.md  requirements.txt  .env.example  .gitignore
config/dtm.toml        every DTM-specific value (provinces, categories, tiers, columns, caps, regexes)
docs/RULES.md          qualification rules, gate-by-gate enforcement, judgment file shapes, open decisions
SOP/                   the three SOP documents
pipeline/              common web search discover scan owners verify rows hold append run
                       gates (SOP gate logic)  sop01  sop02  qc (SOP 03)
tests/                 offline unit + end-to-end tests (mocked, no spend)
data/                  git-ignored working data, ledgers, held rows
```

## Setup
1. `py -m pip install -r requirements.txt`
2. Fill `.env` (see `.env.example`). Share the Google Sheet with the service account's `client_email`. Create an empty tab named in `config/dtm.toml [sheet].tab` (`Sheet1`).
3. Run the offline tests: `PYTHONUTF8=1 py -m unittest discover -s tests`

## Commands (`py pipeline/run.py <step> --round r1`)
| Step | Cost | Does |
|---|---|---|
| `check` | free (`--live` = 1 Tavily credit) | masked key status, balances, ledgers, sheet header and row count |
| `discover` | Apify + Tavily | Maps and service-phrase search for Canadian candidates; needs `--cap` and `--credits`; `--dry-run` shows the plan |
| `scan` | free | reads each site, saves Canada signals and evidence candidates; safe auto-rejects |
| `review --sop 1` | free | writes the reading list for the SOP 01 judgments |
| `sop01 --judgments f` | free | six gates -> PASS_TO_SOP02 / REJECT / ESCALATE |
| `owners --stage site\|tavily\|google\|leads` | free / 1 credit each / Apify / Apify | decision-makers, cheapest first |
| `verify` | 1 credit per profile | re-checks profile snippets, writes the SOP 02 reading list |
| `sop02 --judgments f` | free | six gates -> PASS_TO_SOP03 / REJECT / ESCALATE |
| `qc` | free; credits only for the one correction cycle | SOP 03 independent audit and final disposition |
| `hold` | free | shared row gate; APPROVED_FINAL rows into `data/held.csv` |
| `status` | free | held, target, dispositions, spend |
| `append --n N [--confirm]` | sheet write | shows the plan; writes only with `--confirm`, only into the DTM tab |
| `search --q ... --credits 1` | 1 credit | the single targeted search of a correction loop |
| `recover --run-id id` | free | re-reads an Apify run instead of paying twice |

## Status
Built and tested offline only (46 tests). Nothing has been run against Apify, Tavily or the sheet. See `docs/RULES.md` section 7 for the decisions that need your review.
