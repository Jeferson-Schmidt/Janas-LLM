# Janas on a Ryzen 9 7900X + RTX 5070: speed, quality and cost/benefit

Measured on 11 December 2026 with Janas v2026.12.11. Raw outputs, logs and test scripts are in this folder.

## Summary

- **The expert cache size is what decides the speed.** With a fixed 14 GiB cache, a 6 GiB reserve and the current release, Qwen3.6-35B-A3B keeps 97–98% of its experts in memory: 15 GB in RAM and 7.3 GB in the RTX 5070's tier. In real server use, after `--calibrate`, it reads a ~2,200-token prompt at **678–713 tok/s** and replies at **65–74 tok/s**. On 9 December, with an 8.6 GiB cache, the same model read prompts at ~85 tok/s.
- **Calibration matters only where the GPU does the work.** Qwen3.6-35B gained the most: prompt speed roughly doubled, first token from 6–10 s down to 3.2 s, in a 61 s calibration. Qwen4 (CPU-bound) and the 80B (SSD-bound) did not change.
- **The prefill block size matters only when the SSD is the bottleneck.** On the 80B, raising `JANAS_PREFILL_BLOCK` from 256 to 1024 lifted prompt speed from 64 to 99–112 tok/s (+55–75%). On the 35B, where everything fits, 256, 1024 and 2048 were within run-to-run noise. 1024 is now the launcher's default.
- **Qwen4-35B-A3B gives the best quality per second, despite the slowest tokens.** It produces tokens ~3x slower than Qwen3.6 here, because Janas does not yet run `qwen4exp` whole on a discrete card. At low reasoning effort it still solved the hard battery 13/13 in 198–218 s. Qwen3.6, which thinks fully on every question, scored 12/13 in 985 s.
- **GSQ 3.25-bit lost nothing against Q4_K_M** in these tests (19/20 and 13/13, against 18/20 and 13/13). It also fits entirely in RAM: zero bytes read from the SSD.
- **The 80B (Instruct, no reasoning) is strong in math and logic but weak in code** (11/13 on the hard battery, both code tasks failed). It reads **~54 GB from the SSD per 2,200-token prompt**, more than its whole 45 GB file: the clearest evidence of LRU thrashing during prefill (see the issue draft).

## Hardware

| Part | Model | State |
|---|---|---|
| CPU | AMD Ryzen 9 7900X (Zen 4, AVX-512 VNNI) | 12 cores / 24 threads |
| RAM | 2 x 16 GB ADATA XPG Lancer Blade AX5U6000C3016G (DDR5-6000 CL30 EXPO kit) | **Running at 4800 MT/s, 1.10 V (JEDEC, EXPO off)**, dual channel |
| GPU | NVIDIA GeForce RTX 5070, 12 GB | PCIe **Gen5 x16** (max), Vulkan backend |
| SSD (models) | YSDHB-4TN7000, 4 TB, firmware H230523a, Maxio MAP1602 controller (DRAM-less, HMB) | PCIe **Gen4 x4** (max) |
| Motherboard | Gigabyte X670 AORUS ELITE AX **rev 1.0** | BIOS **F11c (15 Aug 2023)**; latest for rev 1.0/1.2 is F42f (AGESA 1.3.0.1e, 19 Oct 2026) |
| OS | Windows 11 Pro (build 26300) | Page file fixed at 4.3 GB |

### Raw device speed

The SSD was read without the OS cache (`FILE_FLAG_NO_BUFFERING`) over the 80B model file. RAM was measured with multi-threaded numpy copies.

| Test | Result |
|---|---|
| SSD sequential, 8 MB blocks, 4 threads | 6.23 GB/s |
| SSD random 2 MB (Janas' expert-sized reads), 1 thread | 3.64 GB/s, 0.57 ms per read |
| SSD random 2 MB, 4 / 8 / 16 / 32 threads | 6.38 / 6.43 / 6.43 / 6.44 GB/s |
| SSD random 4 KB, 1 thread | 0.12 ms latency |
| SSD random 4 KB, 32 threads | ~80k IOPS (likely limited by the Python harness) |
| SSD random 2 MB, 16 threads, sustained 60 s | 5.0 GB/s, flat across six 10 s slices (no further throttling) |
| RAM copy, 1 / 4 / 8 / 12 threads | 46.6 / 50.8 / 48.3 / 48.1 GB/s (read + write; theoretical DDR5-4800 dual channel 76.8 GB/s) |

**Takeaways:**
- **Janas uses less than half of the SSD's random-read bandwidth.** The SSD reaches 6.4 GB/s with 4+ reads in flight. The 80B read ~54 GB in a ~23 s prompt, about 2.4 GB/s, interleaved with compute. Reading fewer bytes (better cache policy, larger blocks) is worth more than a faster SSD.
- **RAM bandwidth is about 25% short of what the kit is rated for** (4800 instead of 6000 MT/s). It is the bound for the CPU-side experts (Qwen4, the 80B's misses).

## Speed

### `janas-bench` (2,048-token prompt, 128 generated, 2 rounds, cache 14 GiB, reserve 6 GiB)

| Model | Prefill block | Prefill¹ | Decode | Decode with MTP | Experts in memory |
|---|---|---:|---:|---:|---:|
| Qwen3.6-35B-A3B Q4_K_M | 256 (default) | 504 tok/s | 44–51 tok/s | 73 tok/s | 97.6% |
| Qwen3.6-35B-A3B Q4_K_M | 2048 | 549 tok/s | 41–53 tok/s | 66–79 tok/s | 98.3% |
| Qwen3.6-35B-A3B Q4_K_M | 1024 | 571 tok/s | 45–54 tok/s | 81 tok/s | 98.4% |
| Qwen4-35B-A3B GSQ-RCO IQ3_XXS (3.25 bpw) | 256 | 186 tok/s | 18 tok/s | 28 tok/s | 100% |
| Qwen4-35B-A3B GSQ-RCO IQ3_XXS | 1024 | 202 tok/s | 17 tok/s | 26 tok/s | 100% |
| Qwen4-35B-A3B Q4_K_M | 256 | 184 tok/s | 13 tok/s | 24 tok/s | 100% |
| Qwen4-35B-A3B Q4_K_M | 1024 | 175 tok/s | 13 tok/s | 25 tok/s | 100% |
| Qwen3-Next-80B-A3B Q4_K_M | 256 | 65 tok/s | 32–43 tok/s | 35–53 tok/s | 87–94% |
| Qwen3-Next-80B-A3B Q4_K_M | 1024 | 112 tok/s | 19–29 tok/s | 39–59 tok/s | 86–88% |

¹ Best configuration measured. Rows varied by up to ±20% between rounds.

### Real server use (3 requests of ~2,200 tokens, 300-token replies, no reasoning, block 1024)

| Model | Calibration | Prompt | Reply | First token | Read from SSD per request | Calibration time |
|---|---|---:|---:|---:|---:|---:|
| Qwen3.6-35B | before | 216–397 tok/s | 56–69 tok/s | 5.9–10.2 s | up to 17.9 GB | |
| Qwen3.6-35B | after | **678–713 tok/s** | **65–74 tok/s** | **3.2–3.3 s** | up to 3.6 GB | 61 s |
| Qwen4 GSQ | before | 164–175 tok/s | 23–26 tok/s | 12.8–13.8 s | 0 | |
| Qwen4 GSQ | after | 171–177 tok/s | 23–28 tok/s | 12.6–12.8 s | 0 | 150 s |
| Qwen4 Q4_K_M | before | 151–164 tok/s | 18–20 tok/s | 13.2–14.3 s | up to 3.4 GB | |
| Qwen4 Q4_K_M | after | 156–164 tok/s | 18–21 tok/s | 13.6–14.2 s | up to 3.6 GB | 165 s |
| Qwen3-Next-80B | before | 99–106 tok/s | 33–43 tok/s | 23.5–25.7 s | ~55 GB | |
| Qwen3-Next-80B | after | 95–107 tok/s | 42–48 tok/s | 23.5–25.9 s | ~54 GB | 286 s |

Part of Qwen3.6's gain between "before" and "after" is the cache finishing its background fill. The "before" state was also partly tuned by the benchmarks run earlier in the same cache folder.

## Quality

Two batteries were written for this test, in Portuguese, the language of the real workloads. Every answer is graded automatically: a final numeric or textual answer, Python code run against unit tests, JSON parsed and checked, or format rules checked. Each grader was validated against reference answers and against wrong answers before use. All models ran the same prompts with the same `max_tokens` (8,192 basic, 16,384 hard) and `reasoning_effort: low`. Qwen3.6 only has on/off, so low means full reasoning. The 80B is the Instruct model and does not reason.

- **Basic battery (20 questions):**
  - **Math:** 9 questions, from word problems to modular arithmetic.
  - **Logic:** 4 questions (knights and knaves, the three mislabeled boxes, calendar, sequence).
  - **Code:** 3 Python functions with tests (CPF validation, interval merging, Roman numerals).
  - **Other:** 1 JSON extraction from a public-tender notice, 2 instruction-following tasks and 1 knowledge question.
- **Hard battery (13 questions):**
  - **Number theory and combinatorics:** digit sums, trailing zeros of 2026!, last digits of 3^2026, tribonacci stairs.
  - **Probability:** at least one ace, the coupon collector expectation, the "boy born on a Tuesday" problem (13/27).
  - **Other math and logic:** a linear system, Heron's formula, a three-person knights-and-knaves puzzle.
  - **Code:** two Python tasks, an expression evaluator without `eval`, and island counting that must not overflow recursion on a 50x50 grid.

| Model | Effort | Basic | Time (tokens) | Hard | Time (tokens) |
|---|---|---:|---:|---:|---:|
| Qwen3.6-35B Q4_K_M | reasoning on | 19/20 | 847 s (60.3k) | 12/13 | 985 s (64.6k) |
| Qwen4-35B GSQ 3.25 bpw | low | 19/20 | **178 s** (5.2k) | **13/13** | 218 s (7.2k) |
| Qwen4-35B Q4_K_M | low | 18/20 | 431 s (10.2k) | **13/13** | **198 s** (5.5k) |
| Qwen3-Next-80B Q4_K_M | none (Instruct) | 19/20 | 230 s (7.8k) | 11/13 | 223 s (9.1k) |
| Qwen4-35B GSQ 3.25 bpw | **high** | — | — | 12/13 | 336 s (9.9k) |

**Failures, each checked by hand:**
- **Every model:** the instruction "three sentences without the letter z" failed for all four ("produz", "natureza", "luz"). It is a hard constraint for Portuguese prose.
- **Qwen4 Q4_K_M, basic:** the CPF validator rejects valid CPFs.
- **Qwen3.6, hard:** the expression evaluator crashes on every input (a missing `nonlocal`).
- **80B, hard:** the evaluator fails its tests, and island counting uses recursion that overflows on 50x50, which the prompt warned against.
- **Qwen4 GSQ at high effort:** its reasoning reached the right answer (knave, knight, knave) but the final line read "CKP" instead of "PCP".

**Grader correction:** one grader was fixed after the first run. A "### RESPOSTA:" heading followed by "RESPOSTA: 5/36" on the next line had been read as a wrong answer, and an unstated requirement to use the word "fotossíntese" was removed. All results were re-graded with the fixed graders. This moved the 80B's basic score from 18 to 19.

### Assessment

These batteries are small (33 questions), so one question is about 3–5 points. Differences of one answer are within noise, and this is not a substitute for public benchmarks. With that in mind:

1. **Every model is competent on everyday tasks.** 18–19/20 on the basic battery, with the same single trap failing everywhere.
2. **Reasoning helps on the hard battery, but how much a model thinks matters more than whether it thinks.** The Qwen4 models think briefly at low effort and get everything right. Qwen3.6 thinks 9–12x longer for one fewer correct answer. The 80B, without reasoning, still solves all the math and logic, and its weakness is code.
3. **Higher effort did not pay on Qwen4 here:** 54% more time, no gain. Low is the sensible default for this kind of task.
4. **Quantization:** GSQ-RCO at 3.25 bpw matched or beat Q4_K_M on Qwen4 in quality, in less memory, and was faster.

## Cost/benefit on this machine

Wall time includes thinking tokens, which is what a user waits for.

| Use | Best choice now | Why |
|---|---|---|
| Long outputs without reasoning (summaries, extraction, chat replies, RAG answers) | **Qwen3.6-35B**, reasoning off | 65–74 tok/s and 3 s to first token: the fastest by far, and quality is fine on simple tasks |
| Questions that need reasoning (math, planning, debugging, tricky logic) | **Qwen4-35B GSQ**, effort low | Best accuracy measured, finished the hard battery 4.5x sooner than Qwen3.6, fits in RAM (no SSD reads, leaves the GPU free) |
| Code | Qwen4 (either) or Qwen3.6 with reasoning | The 80B failed both hard code tasks |
| The 80B | Only when its broader knowledge is needed | The slowest prompts (~100 tok/s, 24 s to first token) and ~54 GB of SSD reads per prompt; no quality advantage in these tests |

Qwen4 should become several times faster once Janas runs `qwen4exp` whole on a discrete GPU, as it already does for Qwen3.6. Today its decode is CPU-bound (13–18 tok/s, 23–28 with MTP).

## What changed in the project

- **`scripts/run-chat-web.ps1`:**
  - `--reserve 6` (was 8).
  - `JANAS_CACHE_DIR` = `D:\Janas LLM\cache\janas` (was `XDG_CACHE_HOME`, which the current Janas still accepts; verified: no file written under `%LOCALAPPDATA%\janas`).
  - New `-PrefillBlock`, default 1024.
- **`scripts/run-benchmark.ps1`:**
  - Reserve 6, with `-Cache`, `-PrefillBlock`, `-Context` and `-Extra`, and the same cache folder as the server.
  - **Fixed:** the script stopped on a model with its MTP block in a separate file, because PowerShell 5.1 turned janas-bench's stderr note into an error.
- **`scripts/run-chat.ps1`, `scripts/run-chat-window.cmd`, `test-mcp.ps1`:** `--reserve 6`.
- **`README.md`, `infra.md`:** updated for the new reserve and cache variable.

## Recommendations

1. **Start the server with a fixed cache of 14 GiB** (`-Cache 14`) with heavy programs closed. **Calibrate each model once** (`POST /janas/calibration`, or `--calibrate`); the choices are kept.
2. **Keep the prefill block at 1024.**
3. **Use Qwen3.6-35B for fast plain answers and Qwen4-35B GSQ (low effort) for reasoning.** The 80B is hard to justify on 32 GB.
4. **Optional, your decision:** update the BIOS (F11c → F42f for rev 1.0) and retry memory speed, first 5600 with the EXPO timings, then EXPO 6000 with SoC ≤ 1.30 V, each step validated with TestMem5 or OCCT. Expect up to +17% / +25% RAM bandwidth, mostly helping Qwen4 and the 80B. Rerun `hwbench.py` and the benchmarks afterwards to measure it.
5. **Upstream:** the issue draft (`ISSUE.md`) proposes a scan-resistant expert cache policy for prefill and the 512+ block for `qwen35moe`, with the 80B's 54 GB-per-prompt reads as evidence.
