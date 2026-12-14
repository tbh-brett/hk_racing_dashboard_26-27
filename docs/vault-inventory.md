# The 25-26 Roster Audit Vault, claim by claim

The owner's Obsidian vault is a season post-mortem done by hand: 61 notes, 52
jockey/trainer profiles, four A/E analyses, a methodology note and a pipeline
README. This is the map of what it asserts — one row per distinct claim, with
where the archive would answer it. **Nothing here is a decision.** Decisions go
to `docs/decisions.md` once the re-measurement in §4 is agreed and run.

Vault read at `C:\Users\Den\OneDrive\Desktop\25-26 Roster Audit Vault`
(newest note 2026-09-13). Nothing was copied into this repo, per the brief.

---

## 1. The two sources agree, so the comparison is real

The vault was built from `hkjc__3_.db`; this dashboard reads `hkrd.db`. Before
any claim can be re-measured, those have to be the same facts.

| | Vault | Archive (`hkrd.db`) |
|---|---|---|
| Season window | 2025-09-07 → 2026-07-15 | same |
| Racedays | 88 | 88 |
| Runner-rows | 10,947 | 10,869 |
| Rows with usable win odds | 99.8% | 10,797 (99.3%) |
| Mean book (overround) | 1.227 | **1.227** |

Per-person the agreement is tighter than those totals suggest. Across all 52
profiles, **wins match exactly, 52 of 52**; runs differ by 0–3 (the archive is
never higher). The gap is the vault's non-runner exclusions (WV, WX, WXNR,
TNP) against this archive's own handling of `place_code`.

**These are the same races.** A disagreement in a figure below is a
disagreement in method, not in data.

---

## 2. What the archive already answers

`slices.DIMENSIONS` holds `venue, course, surface, going, class, distance,
draw, style, pace, jockey, trainer, field size, month`. Two mappings are worth
stating because the vault uses different words for the same thing:

- **The vault's "rail position" is this archive's `course`.** `races.course`
  stores A, A+3, B, B+2, C, C+3 and AWT, and `venue` separates ST from HV — so
  the vault's ST-C+3, HV-B and so on are `venue × course`, a dimension that is
  already crossable against any other. The whole Rail Position note is
  measurable now.
- **The vault's running style and this archive's are both four-label, but they
  are not the same classifier.** The vault derives Leader/On Pace/Midfield/
  Closer from first-call position as a percentile of field size (20/36/60).
  `docs/decisions.md` §A2 settled the field-size-scaled version as canonical
  here. Season counts: archive Leader 1,720 / On-Pace 1,720 / Midfield 2,934 /
  Closer 4,364; vault 1,705 / 1,937 / 2,566 / 4,584. Leader agrees to within
  1%; the Midfield–Closer boundary is where they part.

---

## 3. The inventory

`kind` is one of **now** (answerable with what is here), **work** (a small
addition first), **none** (needs data this archive does not hold).

### 3.1 Methodology claims

| claim | kind | where | sample |
|---|---|---|---|
| M1 · A/E is de-vigged per race; a fair market reads 1.00; season overround 1.227 | now | `derive/probability.devig`, `actual_over_expected` | 10,819 runners — **verified, archive book = 1.227** |
| M2 · Each profile's "Market performance (vs win odds)" line is **not** de-vigged, contradicting M1 | now | same | 52 profiles — **re-measured, see §4** |
| M3 · Place odds approximated as win odds ÷ 3 | work | `probability.market_place_probability` / `devig_to` do this properly | every Place column in the vault |
| M4 · Running style from first-call percentile (20/36/60) | now (definition differs) | `runner_pace.pace_style`; `decisions.md` §A2 | 10,738 archive rows |
| M5 · Challenge points, 12/6/4 for 1st/2nd/3rd, season-cumulative | work | no such metric here; derivable from `runners.place` | all 52 profiles |
| M6 · Season phases: Opening 7 Sep–31 Oct, Establishment 1 Nov–31 Dec, Mid-season 1 Jan–27 Feb, Championship Run 1 Mar–30 Apr, Season End 1 May–15 Jul | work | `DIMENSIONS` has `month`, not phase; `query/period.py` knows the season | whole season |
| M7 · Run/win/place definitions — excludes WV/WX/WXNR/TNP; DISQ/DNF/FE/PU/UR count as runs | now | `runners.place_code` | the 0–3 run gap in §1 |

### 3.2 Roster claims (the 52 profiles)

| claim | kind | where | sample |
|---|---|---|---|
| R1 · Season runs/wins/places per jockey and trainer | now | `slices.breakdown("jockey")` / `("trainer")` | **reconciled: wins exact 52/52** |
| R2 · Z Purton champion jockey (143 wins); C Fownes champion trainer (69) | now | same | reconciled exactly |
| R3 · J Size leads Challenge points 1,294 to Fownes's 1,284 despite 53 wins to 69 | work | needs M5 | 601 / 576 runs |
| R4 · Partnerships — top 5 counterparts by rides, tiered Primary 100+ / Strong 40–99 / Occasional <40 | now | `slices.pivot("jockey","trainer", metric="ae")` | both directions, all 52 |
| R5 · Notable horses — 2+ wins this season, top 8 by wins then runs | work | `slices.outliers` is per-run; `repeat_horses` is the nearest thing | per profile |
| R6 · Per-profile splits: style, class, track & trip, course×distance, draw bucket | now | `breakdown` with a jockey/trainer filter | per profile |
| R7 · Per-profile phase split | work | needs M6 | per profile |

### 3.3 Gate / draw — **re-measured, see `docs/decisions.md`**

Gate is assigned by random ballot, so the vault is right that these are closer
to a natural experiment than the style or gear rows — a deviation is track and
pace bias, not horse quality. That made it the first block to re-measure.

**Result: every figure below reproduces against the archive to two decimals,
and none of them is an edge.** Across all 40 gate cells, 8 clear on IV (win
*rate* vs course baseline) against 2.0 expected by chance, but only 2 clear on
Win A/E and 0 on Place A/E, against the same 2.0. The gate decides who wins and
the market prices it correctly. Nothing is built for this; `pivot("draw",
"venue")` already answers it.

| claim | kind | where | sample |
|---|---|---|---|
| G1 · HV gate 1 wins far more than the market expects (Win A/E 1.25, IV 2.01) but places only as expected (Place A/E 0.88) — boom-or-bust off the rail | now | `pivot("draw","venue")` | n=319 |
| G2 · ST wide gates 10–14 win below baseline (IV 0.76–0.94) but are priced about right (A/E 0.91–1.31) | now | same | n≈1,869 |
| G3 · ST AWT gate 3 — Win A/E 1.89, IV 2.24 | now | same | n=84 |
| G4 · HV gates 11–12 are the worst on the card (IV 0.50, 0.56) | now | same | n=594 |

### 3.4 Running style

| claim | kind | where | sample |
|---|---|---|---|
| S1 · Closers are overbet to win (A/E 0.76 ST, 0.76 HV) and much less so to place (~0.83–0.94) | now (subject to M4) | `breakdown("style")`, `pivot("style","venue")` | n=4,584 |
| S2 · Leaders beat the price everywhere (A/E 1.33 HV, 1.43 ST, 1.66 AWT) | now (subject to M4) | same | n=1,705 |
| S3 · Style is a tactical choice, not randomly assigned, so its A/E mixes "is this tactic underpriced" with "were these horses better" | — | the vault's own caveat; keep it | — |
| S4 · The methodology note says closers sit at "~0.73–0.76 by course", but its own table gives AWT 0.46 | now | same | n=452 — minor internal mismatch, worth correcting in the vault |

### 3.5 Rail position

| claim | kind | where | sample |
|---|---|---|---|
| L1 · Rail × distance changes both gate and style effects; 38 of 61 combos clear 150 runs once pooled | now | `pivot("course","distance")`, `pivot("course","style")` | 21,423 pooled rows |
| L2 · Both seasons' rail/course configurations are treated as equivalent | — | assumption; the vault asks for a gut-check | 2 seasons |

### 3.6 Horse age

| claim | kind | where | sample |
|---|---|---|---|
| A1 · `age` is null for ~30% of season runs from May 2026 on — a hard cutoff, not random; imputed by carrying nearest known age with HK's Jan-1 increment | **none** | no age, foal or birth column exists in any table of `hkrd.db` | 7,526 → 9,150 of 10,819 |
| A2 · From age 6 both win and place rate fall (IV) but both A/E climb above 1 — older horses succeed less, but less so than their price implies | **none** | same | 8s n=490, 9s n=121 pooled |
| A3 · The partial-data read (6–7 overvalued, A/E ~0.90) is superseded by the imputed one (undervalued, A/E >1) | — | already self-corrected in the vault | — |

Age is the one block this archive cannot speak to at all. It would need horse
age added at ingest before any of it can be checked.

### 3.7 Gear changes

| claim | kind | where | sample |
|---|---|---|---|
| E1 · +XB (Nose Band) is the least confounded finding — Win A/E 1.42, Place A/E 1.24, IV ~1.01 | work | `runners.gear` + `derive/gear.py` (`parse_pieces`, `GEAR_NAMES`); no gear dimension yet | n=194 |
| E2 · Gear removals beat the price (Win A/E 1.25, Place 1.16) with near-average IV — the market is unfairly sceptical of horses coming out of gear | work | same | n=856 |
| E3 · Gear additions underperform on frequency (IV 0.69) but are priced about right (A/E 0.89) | work | same | n=1,534 |
| E4 · Additions are confounded: gear is added *because* a horse needs help | — | the vault's own caveat; sharper than S3 | — |
| E5 · The fix is a per-horse before/after comparison, not a cross-sectional pool | work | proposal candidate | — |

`derive/gear.py` already models more than the vault does — it tracks
`first`/`second`/`on`/`off` per piece, so "first-time blinkers" is separable
from "blinkers again", which the vault's add/remove/mixed split cannot express.

---

## 4. The one thing already re-measured, because it changes how to read 52 notes

Every profile carries a line like Z Purton's:

> 693 runs with odds data — market-implied wins: 181.7, actual wins: 143
> (**-21.3%** vs market pricing)

Fifty of the 52 profiles are negative. Read plainly, that says almost the
entire Hong Kong roster loses to the market. It does not say that.

The vault's own A/E notes de-vig before comparing, and say why: *"before
de-vigging, every course's aggregate A/E sat at ~0.82 (purely the
overround)."* The profile line does not de-vig. It compares actual wins to raw
`1/odds`, which sums to 1.227 per race — so it charges every rider and trainer
the full tote takeout and then reports the takeout as their shortfall.

Pooled across all 52 profiles: **1,731 actual wins against 2,112.3 "expected"
= 0.819.** Multiply by the 1.227 book and you get **1.006** — the vault's own
definition of a fair market.

Re-measured against this archive, de-vigged per race, over the same window,
using `derive/probability.actual_over_expected` (Poisson interval):

| | pooled A/E | tested | clear 1.00 at 95% | expected by chance |
|---|---|---|---|---|
| Jockeys | 864 / 856.9 = **1.008** | 30 | 1 | 1.5 |
| Trainers | 867 / 861.0 = **1.007** | 22 | 1 | 1.1 |

The two that clear:

| | A/E [95%] | n | reading |
|---|---|---|---|
| M Chadwick | 0.54 [0.24, 0.85] | 418 runs, 12 wins | below the market, not above it |
| C S Shum | 1.38 [1.05, 1.72] | 530 runs, 65 wins | the strongest in the roster |

**Two cells clear out of 52 tested, and 2.6 were expected by chance.** By this
repo's own standard — `query/slices.py`: *"A pivot is the easiest way in this
whole tool to manufacture a false finding"* — that is not a finding. C S Shum
is the one worth watching next season; it is not yet established.

Some names move a long way once the takeout comes off. Purton's "-21.3%" is
A/E 0.96 [0.81, 1.12] — fair. Atzeni's "-4.5%" is 1.18 [0.89, 1.47].
Chadwick's "-55.9%" is 0.54, and stays bad.

**Nothing in the vault's conclusions rests on this line** — the four A/E
analyses all de-vig correctly. It is the 52 profiles that mislead, and the fix
is in the vault's own pipeline: `aggregate.py`'s `odds_prob`, divided by the
race book, the way `ae_gate_style.py` already does it.

---

## 5. Correcting the brief

`handover-vault.md` §5 describes branch `claude/practical-knuth-a95z9f` with
three commits — `fc05473` retire/`closed_date`, `237ee5c`
`docs/proposal-blackbook.md`, `60a4a10` `blackbook_trigger` — and says to pull
it before starting.

**None of it is on this machine.** The branch does not exist, the three SHAs
are in no ref, and there is no `docs/proposal-blackbook.md`,
`docs/handover-vault.md`, `hkrd/query/triggers.py`, `closed_date`,
`blackbook_trigger` or `blackbook_status_log`. The Blackbook module here is the
pre-proposal one. `python -m pytest` collects **1,407** tests, not 1,434.

So §4 step 2 of the brief — "a Blackbook condition (`query/triggers.KINDS`)" —
is not a landing site that exists yet. And the brief's count of nine pages is
ten (`web/pages/`).

The brief's two identified gaps survive verification:

- **Season phase is not a dimension.** Confirmed — and the vault supplies the
  definition to use, five named windows (M6), which is better than inventing
  one.
- **"Outstanding performers" has no home.** Confirmed — `slices.outliers` is
  per-run, `repeat_horses` counts a horse twice over, and the vault's version
  is per-horse-per-season (R5).

A third gap the brief did not name: **gear change is not a dimension**, though
`derive/gear.py` already holds everything needed to make it one (§3.7).

---

## 6. Status

**Done.**

1. **Gate block re-measured** (§3.3) — written up in `docs/decisions.md`, "The
   draw at Happy Valley doubles a horse's chance, and the market already knows".
   No feature built; the existing `draw` dimension covers it.
2. **The profile A/E line is fixed in the vault's pipeline** (§4). `aggregate.py`
   gained `build_race_overround` — which the README always claimed lived there,
   while four analysis scripts each kept a private copy and `build_stats` used
   none of them — and `build_stats` now de-vigs. The four duplicates were
   collapsed onto that one definition. Verified against the vault's own
   database: pooled A/E moves 0.819 → **1.006**, and per-profile it now agrees
   with this archive to two decimals (Purton 0.96, Chadwick 0.54, Shum 1.38).
   **The owner re-runs `render.py` to regenerate the 52 notes.**

**Still open.**

3. **Whether horse age is worth ingesting** (§3.6) — the only way any of the age
   block becomes checkable.
4. **Whether M4 matters.** If a re-measurement of the style block disagrees with
   the vault, the classifier boundary is the first place to look, not the
   finding.
5. **Which block is next.** Partnerships (§3.2 R4) is cheapest and is already
   computable; gear (§3.7) is the one with an unbuilt dimension behind it.
