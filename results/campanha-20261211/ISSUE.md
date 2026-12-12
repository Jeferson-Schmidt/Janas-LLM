**Title:** Prefill re-reads the same experts from the SSD once per block (80B: 54 GB read for a 2,200-token prompt) — proposal: layer-major prefill and a scan-resistant expert cache

## Summary

When a mixture's experts do not fit in RAM plus the GPU tier, a single prompt reads more bytes from the SSD than the whole model file. On Qwen3-Next-80B (45 GB file), every fresh 2,200-token prompt read **~54 GB** from the SSD with a 14 GiB expert cache and a 7 GiB GPU tier.

The cause is the order in which prefill visits the experts. The prompt is split into blocks, and each block walks every layer and asks each layer for nearly all of its experts. The experts that are not in memory are therefore read again for every block, and the LRU cache cannot help, because a cyclic scan larger than the cache is LRU's worst case.

I would like to propose three changes, from the largest gain to the smallest effort:

1. **Layer-major prefill:** run each layer over the whole prompt before moving to the next, so that each missing expert is read once per prompt instead of once per block.
2. **A scan-resistant expert cache** during prefill, so that streaming the missing experts no longer evicts the hot set.
3. **A larger default prefill block** where the experts do not fit, as an immediate mitigation. Measured here: +55–75% prompt speed on the 80B.

Below are the measurements, the diagnosis, each proposal in detail, and what I expect each to change. I am happy to test patches on this machine.

## Setup

- **CPU:** AMD Ryzen 9 7900X (Zen 4, 12 cores / 24 threads, AVX-512 VNNI)
- **RAM:** 32 GB DDR5-4800, dual channel (~50 GB/s measured copy)
- **GPU:** NVIDIA RTX 5070 12 GB, PCIe Gen5 x16, Vulkan backend ("every pass whole on the card")
- **SSD:** NVMe PCIe Gen4 x4, Maxio MAP1602 (DRAM-less). Measured without the OS cache: 6.2 GB/s sequential, 6.4 GB/s random 2 MB reads with 4+ in flight, 5.0 GB/s sustained.
- **OS:** Windows 11
- **Janas:** v2026.12.11, `--cache 14 --reserve 6`, calibrated (`POST /janas/calibration`), MTP drafts on
- **Models:**
  - Qwen3-Next-80B-A3B Q4_K_M (`qwen3-next-80b-a3b-q4km.jns`, 45 GB)
  - Qwen3.6-35B-A3B Q4_K_M (41 layers, 256 experts, k = 8, experts 20.36 GB, resident 1.92 GB)
  - Qwen4-35B-A3B (GSQ-RCO IQ3_XXS and Q4_K_M), for the appendix

## How prefill reads the experts today (as I understand the code)

`janas_llm_prefill_block` cuts the prompt into blocks: 256 tokens for `qwen35moe` and `qwen3next`, which do not match the `qwen3` / `qwen3moe` / `qwen35` names that get 512. A block runs through all layers. In each layer its tokens are routed, and with 256+ tokens × k experts nearly every expert of the layer is asked for. The ones not in the GPU tier or the RAM cache are read from the file into cache slots, with LRU replacement (`expert_cache.h`).

With a cache smaller than the experts the prompt touches, by the time block 2 comes back to layer 0, layer 0's experts were evicted by layers 1..N of block 1. Each block therefore re-reads roughly everything outside the GPU tier. The bytes read grow **linearly with the number of blocks**, which is linear in the prompt length.

## Measurements

### 1. The 80B reads more than its file for one prompt

Three requests of ~2,200 fresh tokens each: a unique prefix, 0 tokens computed before, 300-token reply, no reasoning, figures from `--metrics`.

| | prompt speed | first token | `bytes_read` per request |
|---|---:|---:|---:|
| before calibration | 99–106 tok/s | 23.5–25.7 s | 54.6–57.3 GB |
| after calibration | 95–107 tok/s | 23.5–25.9 s | 53.7–54.3 GB |

The file is 45 GB, and the GPU tier held 7,069 MiB of experts ("4170 slots" in `janas-bench`). The same experts are read about twice within one prompt. That is ~2.4 GB/s averaged over the prompt, on a drive that sustains 5–6.4 GB/s, so the bottleneck is the number of bytes, not the drive.

### 2. Fewer blocks, fewer bytes: the 80B with a larger block

`janas-bench --prompt 2048 --gen 128 --rounds 2 --cache 14`:

| `JANAS_PREFILL_BLOCK` | blocks for 2,048 tokens | prefill (best row) | prefill (rows with GPU) | experts found in memory |
|---|---:|---:|---:|---:|
| 256 (default for `qwen3next`) | 8 | 65.0 tok/s | 44.0–44.3 tok/s | 87.7–93.7% |
| 1024 | 2 | 112.0 tok/s | 81.6–84.3 tok/s | 85.5–87.3% |

The speed follows the number of passes over the missing experts, not the hit rate, which even dropped slightly.

### 3. Where everything fits, the block does not matter (control)

Qwen3.6-35B with the same 14 GiB cache keeps 97–98% of its experts in memory (15 GB in RAM, 7.3 GB in the tier). Prefill was 504 / 571 / 549 tok/s at blocks 256 / 1024 / 2048, within the ±20% spread between rounds. In real server use, after calibration, it reads ~2,200-token prompts at 678–713 tok/s with ~3 GB read per request.

### 4. The same pattern on the 35B when the cache is small

The same model on v2026.12.01, with the automatic cache size (8.6 GiB, `--reserve 8` with a desktop open), read 650–1,000-token prompts at ~77–92 tok/s and **24–32 GB per prompt**, more than its 20.4 GB of experts. The GPU then went no faster than the CPU alone. From the server logs of that period:

| expert cache | prompt speed | read from the SSD per reply |
|---|---:|---:|
| 14.0 GiB | 214 tok/s | 6.7 GB |
| 12.0 GiB | 144–191 tok/s | 12–14 GB |
| 8.6 GiB | 77–92 tok/s | 24–33 GB |
| 7.2 GiB | 57–73 tok/s | 28–29 GB |

The step from 12 to 8.6 GiB halves the speed and doubles the bytes: the cliff LRU has when a cyclic scan outgrows the cache.

## Proposal 1: layer-major prefill (largest gain)

**Idea.** For a prompt longer than one block, when the experts do not all fit, swap the loops. Today the order is "for each block: for each layer". Make it "for each layer: for each block": compute layer L for the whole prompt, keep its output hidden states, then move to layer L + 1. A missing expert is then read **once per prompt**, used by every token of the prompt that routes to it, and can be dropped as soon as the layer is done.

**Why it fits Janas.**
- **Cheap hidden states.** The state between layers is small: d_model 2048 × 4 bytes is 8 KiB a token, so 18 MB for 2,200 tokens and 64 MB for 8,000.
- **Bounded MoE scratch.** The per-expert dispatch buffers grow with the tokens per layer pass, but a pass can still be tiled internally in chunks of the current block size. Only the loop order changes, not the kernels.
- **Recurrent layers.** The Gated DeltaNet layers of Qwen3-Next / Qwen3.5 carry their state from token to token within a layer. Layer-major keeps that order: within a layer the blocks still run in sequence, and the state flows from one to the next exactly as now.
- **Attention layers.** Each block's attention still sees the KV of the earlier blocks of the same layer, already written when it runs.
- **Same arithmetic.** The results should be bit-identical to today's, since the same operations run on the same data in the same order within each layer.

**Expected effect.** These are my estimates, to be measured.
- **Bytes read per prompt become roughly constant in the prompt length.** For the 80B the floor is "experts the prompt touches minus tier minus cache", at most ~25 GB (46.8 GB of experts − 7 GB tier − 15 GB cache) and likely less. Today it is ~54 GB at 2,200 tokens with 256-token blocks, and it grows with every block.
- **The gain grows with the prompt:** about 2–3x fewer bytes at 2,200 tokens, and far more at 8k–32k tokens (agents, RAG, long documents, tool outputs), where today the reads multiply by the number of blocks.
- **Expected speed:** on the 80B, prompt speed limited by the SSD should move from ~100 tok/s toward the compute limit. The `janas-bench` row with 2 blocks instead of 8 already gave 112 tok/s, and layer-major would be "1 pass" for any length.
- **Prefetch fits better too:** the reads for layer L + 1 can overlap the compute of layer L over the whole prompt, which is a much longer window than one block.

## Proposal 2: scan-resistant expert cache during prefill

**Idea.** Even with layer-major prefill, streaming the missing experts through the cache evicts the experts the reply will want. And without layer-major, LRU makes every block start cold. Two options, from the simplest:

- **Bypass / streaming buffer:** while a prefill pass runs and the layer's working set does not fit, read missing experts into a small ring of scratch slots, or insert them at the LRU end, instead of at the MRU end. The resident set then survives the scan.
- **A frequency-aware policy:** 2Q, ARC or CLOCK-Pro, or LFU with aging, seeded from the expert profile the engine already keeps (`experts-*.bin`). The experts that decoding uses most stay resident, and one-off prefill reads do not displace them.

**Expected effect.**
- **Without Proposal 1:** each block reads only "touched − tier − cache" instead of "touched − tier", because the cache keeps serving the same hot experts from block to block. On the 80B that removes up to ~15 GB (the cache size) from every block.
- **With Proposal 1:** the reply that follows a long prompt starts with the cache holding the experts decoding needs, not the last layers' leftovers from the prompt. Faster first tokens and fewer misses in the first part of the reply.
- **Precedent:** FlashMoE (arXiv 2601.17063) reports up to 51% higher hit rate than LRU and LFU for SSD-offloaded experts. The prefill scan here is an even more favorable case for scan resistance than general use.

## Proposal 3: a larger default block where the experts do not fit (smallest effort)

As a stop-gap, raise the default prefill block for `qwen35moe` and `qwen3next` to 1024 (or more) when the cache plus the tier cannot hold every expert. Measured here: **+55–75% prompt speed on the 80B**, and neutral on the 35B when everything fits, so there is no regression where it does not help. The cost is larger per-pass scratch buffers.

## Expected impact, summarized

| Case | Today | With Proposal 3 | With Proposals 1 + 2 (estimate) |
|---|---|---|---|
| 80B, 2,200-token prompt, 14 GiB cache | ~54 GB read, ~100 tok/s, 24 s to first token | 2–4 blocks: measured 112 tok/s in `janas-bench` | ≤ ~25 GB read once, prompt speed near compute limit |
| 80B, 8,000-token prompt | reads grow ×4 versus 2,000 tokens | grow ×4 / (block / 256) | about the same bytes as 2,000 tokens |
| 35B with a small automatic cache (8–9 GiB) | 24–33 GB per short prompt, ~85 tok/s | fewer passes | each missing expert once; reply starts warm |
| Any model that fits in memory | unaffected | unaffected | unaffected |

## How to verify

- **Count re-reads:** per prompt, count the experts read that were already read earlier in the same prompt. Today I expect this to be ~(blocks − 1) × (non-resident experts). After Proposal 1 it should be ~0.
- **Watch the read volume:** compare `bytes_read` in `--metrics` for the same prompt at 1k, 4k and 16k tokens. Today it grows linearly, and after Proposal 1 it should flatten.

I can run any of this with `JANAS_CACHE_VERBOSE=1`, the monitor, or a test build, if you tell me which output is most useful.

## Appendix: full measurements from this machine (Janas v2026.12.11, cache 14 GiB, reserve 6 GiB)

`janas-bench --prompt 2048 --gen 128 --rounds 2`:

| Model | Block | Prefill (best) | Decode | Decode with MTP | Experts in memory |
|---|---|---:|---:|---:|---:|
| Qwen3.6-35B-A3B Q4_K_M | 256 | 504 tok/s | 44–51 tok/s | 73 tok/s | 97.6% |
| Qwen3.6-35B-A3B Q4_K_M | 1024 | 571 tok/s | 45–54 tok/s | 81 tok/s | 98.4% |
| Qwen3.6-35B-A3B Q4_K_M | 2048 | 549 tok/s | 41–53 tok/s | 66–79 tok/s | 98.3% |
| Qwen4-35B-A3B GSQ-RCO IQ3_XXS | 256 | 186 tok/s | 18 tok/s | 28 tok/s | 100% |
| Qwen4-35B-A3B GSQ-RCO IQ3_XXS | 1024 | 202 tok/s | 17 tok/s | 26 tok/s | 100% |
| Qwen4-35B-A3B Q4_K_M | 256 | 184 tok/s | 13 tok/s | 24 tok/s | 100% |
| Qwen4-35B-A3B Q4_K_M | 1024 | 175 tok/s | 13 tok/s | 25 tok/s | 100% |
| Qwen3-Next-80B-A3B Q4_K_M | 256 | 65 tok/s | 32–43 tok/s | 35–53 tok/s | 87–94% |
| Qwen3-Next-80B-A3B Q4_K_M | 1024 | 112 tok/s | 19–29 tok/s | 39–59 tok/s | 86–88% |

Server, 3 requests of ~2,200 fresh tokens, 300-token replies, block 1024:

| Model | Calibration | Prompt | Reply | First token | Read per request | Calibration time |
|---|---|---:|---:|---:|---:|---:|
| Qwen3.6-35B | before | 216–397 tok/s | 56–69 tok/s | 5.9–10.2 s | ≤ 17.9 GB | |
| Qwen3.6-35B | after | 678–713 tok/s | 65–74 tok/s | 3.2–3.3 s | ≤ 3.6 GB | 61 s |
| Qwen4 GSQ | after | 171–177 tok/s | 23–28 tok/s | 12.6–12.8 s | 0 | 150 s |
| Qwen4 Q4_K_M | after | 156–164 tok/s | 18–21 tok/s | 13.6–14.2 s | ≤ 3.6 GB | 165 s |
| Qwen3-Next-80B | after | 95–107 tok/s | 42–48 tok/s | 23.5–25.9 s | ~54 GB | 286 s |

**A separate observation, in case it is useful:** `qwen4exp` on this discrete card runs "GPU present (active, on blocks)", not "every pass whole on the card". Its "+ GPU" rows were slower than the CPU alone (for example GSQ decode 7.6–10.3 tok/s against 14.6–18.0), and `janas-bench`'s tuner chose the CPU for every kind of pass. I understand the whole-pass path for discrete cards is new and untested for Qwen4. I am happy to run `gpu_check` or any test build for it.

Thank you for Janas: on this machine it is what makes these models usable at all. With a 14 GiB cache and calibration, Qwen3.6-35B now reads prompts at ~700 tok/s and replies at ~70 tok/s on the RTX 5070.
