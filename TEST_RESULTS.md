# TEST_RESULTS — SalsaPath v3 (Shortest Path Blitz)

Entry: `main.py` (Python 3.13 target, stdlib only). Solver: C `_json`
parsing, one packed-int heap Dijkstra per distinct source with early
stop, Dial buckets for small weights (max ≤ 64, few sources),
many-source stamp arrays, sink-skip, hub heapify, reverse direction on
16x target/source asymmetry, `os.write` + `os._exit(0)`.

## 1. Kit examples — 4/4 byte-identical

| Case | Cap | Fresh-process wall min (local) | Output vs reference |
| --- | --- | --- | --- |
| ex1-brief | 1000 ms | 24.7 ms | byte-identical (15, -1) |
| ex2-edges | 1000 ms | ~25 ms | byte-identical (43 lines) |
| ex3-single | 1000 ms | ~25 ms | byte-identical (0) |
| p1-practice | 1600 ms | 98.5 ms | byte-identical (10,000 lines) |

Local Python startup floor on this VM is ~25 ms of every number above;
the grader subtracts a do-nothing control from CPU time. Parse alone:
`_json` scanner 8.2 ms vs `map(int, data.split())` 13.4 ms on practice.

## 2. Fuzz — 150,000 solver-runs, 0 mismatch

61,000 randomized cases (seed 20261212) against an independent plain
heapq reference; each case run through every applicable branch
(fresh-dist Dijkstra, stamp Dijkstra, Dial):

| Regime | Cases | Branches | Mismatch |
| --- | --- | --- | --- |
| tiny, zero/parallel/self-loop | 20,000 | fresh/stamp/Dial | 0 |
| small, huge weights (to 10^12, 2^31) | 15,000 | fresh/stamp | 0 |
| ties 0–2 + shortcut 64 | 10,000 | Dial/fresh | 0 |
| sparse, mostly unreachable | 8,000 | fresh/stamp/Dial | 0 |
| dense small | 5,000 | fresh/stamp | 0 |
| chain + back edges, w 10^11–10^12 | 3,000 | fresh/stamp | 0 |
| **Total** | **61,000 cases / 150,000 runs** | | **0** |

Parser edge cases verified end-to-end: input over 4 KiB without a final
newline (1,024 queries, all correct) and with double-space separators
(fallback parser, all correct).

## 3. Synthetic hidden-test shapes — all correct

Fresh-process wall min, local, startup included; caps are 0.6–1.65 s
on the grader.

| Shape | N | M | Q | min wall | Correct |
| --- | --- | --- | --- | --- | --- |
| small graphs, many sources | 6,840 | 6,988 | 905 | 35 ms | yes |
| no edges | 1,000 | 0 | 603 | 28 ms | yes |
| random sparse, 2 sources | 15,000 | 30,000 | 15,000 | 78 ms | yes |
| chain 10^11–10^12 + shortcuts | 20,000 | 25,999 | 10,001 | 104 ms | yes |
| fan-out hub | 21,003 | 52,120 | 10,001 | 139 ms | yes |
| repeated pairs | 7,500 | 17,500 | 50,000 | 119 ms | yes |
| many ties 0–2 + ≤64 | 12,345 | 35,249 | 10,000 | 83 ms | yes |
| road grid + highways | 12,100 | 27,450 | 10,000 | 78 ms | yes |
| many sources | 18,149 | 34,415 | 999 | 87 ms | yes |
| mixed random+chain+fan-out | 13,001 | 27,162 | 10,000 | 99 ms | yes |

## 4. Judge — SolAPI gpt-6.1-sol, Mode MAX audit

Score 72/100 on v2, with three concrete findings, all fixed in v3 and
re-verified: (1) parser deleted the last byte unconditionally — a
>4 KiB input without final newline silently truncated the last number
(now: strip only separator ends, fallback parser on scanner error);
(2) Dial branch allocated a fresh distance list per source, unbounded
for many-source small-weight graphs (now gated to ≤32 sources);
(3) reverse-direction heuristic could pick far larger searches on a
mild imbalance (now requires 16x asymmetry). Also applied from the
audit: zero-weight Dial discoveries append to the active bucket, hub
heapify only when new keys are a large share of the heap, repeated
pairs format each distinct answer once, weight slice reused for the
max-weight check. Deferred-heappushpop was measured locally before the
audit and was neutral-to-slower, so it was not adopted. No correctness
bug in the three search implementations was found by the audit; this is
a metric bounty, so the speed/fuzz evidence above is the gate.

## 5. Kit check and sandbox

- Kit check (fresh kit): **15 passed, 1 failed, 6 skipped, 5 at
  submission**. `thinking_reproduces` 83.5% (259/310 authored, 0
  pasted). The one failure is `thinking_priced` (0 usage rows in the
  subagent bundle; the top-level agent re-bundles with usage rows
  attached before submit).
- Sandbox-sim PASS: repo copied read-only, run as user `nobody` with
  `python3 -P -s`, exit 0, practice output byte-identical, repo files
  unchanged (sha256 verified).
- grade-local not run (no Docker / python3.13 on this VM); substitute
  verification is the byte-identical kit examples plus sandbox-sim.
