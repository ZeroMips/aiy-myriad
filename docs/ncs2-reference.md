# NCS2 reference data (2026-12-19)

Measurements from the MyriadForge USB-stick project
([chadstthomas-svg/myriadforge](https://github.com/chadstthomas-svg/myriadforge)),
complementing this repo's bonnet work: the same Movidius family through the
stock runtime instead of bare metal. Both sticks were attached simultaneously
for the multi-stick rows. Measurements below are from real silicon, with estimates identified as such;
no vendor performance figures. Tools and full verdicts live in the MyriadForge repo.

## Runtime and envelope

- The NCS2 (MA2480-class Myriad X, USB `03E7:2485`) is driven by **OpenVINO
  2022.3.1 LTS** — the MYRIAD plugin is removed in 2023.0 and the PyPI wheel
  ships no plugin DLL, so the runtime comes from the LTS archive (Python ≤ 3.10).
- FP16 only, static shapes. Comfortable weight budget per graph is about
  **224 MiB**; a 256 MiB dense-weights probe times out. A 30-layer 269 MB
  FP16 decoder graph exceeded **6 hours in Model Optimizer conversion**
  without finishing — treat big transformer exports as convert-bound.
- OpenVINO 2020.3.2 also drives the Myriad X: the MobileNetV2-7 control runs
  at 28.24 ms p50 / 66.5 inf/s (async-2) through the *older* runtime too.

## Thermal: the firmware duty-cycles under sustained all-SHAVE load

Per-minute p50/p95/throughput drift over sustained soaks, with a zero-compute
gap model of the identical input shape as a transfer/dispatch control. A
stable gap around the onset, combined with an idle recovery, supports a
clock-side duty-cycle interpretation but does not measure temperature or
prove a thermal cause. No thermal sensor is exposed
(`MYRIAD_DEVICE_THERMAL_LEVEL` is NOT_IMPLEMENTED on both runtimes).

- **NCS2 + max-dense graph (0.342 GFLOP in 3.58 ms): no duty-cycle
  signature in 20 minutes** (steady p50 3.58 ms, p95 3.99–4.14 ms, throughput +2%).
  The transport-bound interpretation is described below.
- **NCS1 (MA2450, 12 SHAVEs) + the same dense graph (36.7 GFLOPS on the
  SHAVEs): a thermal duty cycle engages at ~minute 10** — median stays flat
  at 9.98 ms while p95 doubles to ~21.4 ms (bimodal, about half the runs
  slowed ~2.1×, interleaved), throughput −24%; the gap floor is ~3.74–3.75 ms around the transition (one later 7.04 ms
  reading at minute 14); after 5 minutes of idle the cold p50 is 13.59 ms
  versus 13.40 ms before the run.
- **NCS1 + MobileNetV2 (14.4 GFLOPS mixed): no throttling in 15 minutes**
  (p95 drift +1.3%). The threshold is utilization-and-time dependent, not a
  clock downgrade the moment the chip is warm.
- Bonnet cross-check (Dirk Eibach, no heatsink, ~65% SHAVE duty, 20 min):
  no signature (median 231 → 233 ms, p95 234 → 238 ms). "Not reached at
  this load" — the observed signature differs between the tested ~65%-duty bonnet workload
  and full-dense USB-stick workload; a shared threshold across devices is not
  established. Detect it from per-frame timing as a p95/p50 split; the median
  hides it (`kit/t_drift.py` in this repo automates that read).
  [Published timing and gap measurements](https://github.com/chadstthomas-svg/myriadforge/blob/a077ff81b128bdbd0d9bfd55dd35bbfbf80c29cb/tools/ncs1/measurements/thermal-drift.json).

## The NCE absorbs dense convolutions (transport-bound)

The same dense graph that saturates 12 Myriad-2 SHAVEs (9.98 ms compute)
runs in **3.58 ms on the NCS2 against a ~3.5 ms gap floor** — the compute
share is estimated at ~0.1–0.2 ms for 0.342 GFLOP (≈ **1.7 TFLOPS** at the
0.2 ms end of this estimate; not a separately measured compute throughput).
This dense-conv graph appears transport-bound on Myriad X; the result does
not establish that all image encoders are transport-bound or generate no heat.

## Mixed-generation MULTI

`MULTI:MYRIAD.1.1-ma2450,MYRIAD.1.2-ma2480` runs, but naive round-robin is
a trap: slow-device-first at depth 4 gives 46.2 inf/s — *worse than the
fast stick alone* (66.5). **Fast-device-first at depth 4 = 74.2 inf/s
(+12%)**; depth 8 recovers regardless of order (67.8).

## 2022.3.1 quirks (each cost us a session)

- `VPU_MYRIAD_FORCE_RESET` does not exist (the 2020.3 per-op reset trick is
  gone); isolation is subprocess-per-attempt plus settle pauses.
- **BOOL tensors are not supported** — transformers-5 exports carry
  IsNaN/Where/bool mask chains; bake the mask as a constant buffer, export
  with eager attention, then constant-fold and prune dead bool nodes.
- `GatherElements` has no reference implementation (constant propagation
  fails even on all-constant inputs) — fold those nodes on the host.
- `LayerNormalization` from torch-2.15 exports segfaults the MO frontend —
  lower it to ReduceMean/Sub/Mul/Add/Sqrt primitives.
- A scalar scaling op produced wrong values; explicit per-channel weights
  restore >0.999999 cosine. High token IDs in a Gather produced wrong
  vectors; a token-histogram formulation fixes it.
- Big transformer graphs can **hang the compiler** (a 617-node BERT at
  67 MB FP16: >40 min with no verdict) — run compiles under a subprocess
  timeout like the op-matrix sweep does.
- `MYRIAD.N` enumeration index order flips across rescans; resolve devices
  by chip suffix (`-ma2480`), never by index.
- Model Optimizer 2020.3 ignores opset-7 Gemm `transB=1` — store classifier
  weights pre-transposed.

## A working encoder datapoint

whisper-tiny encoder (8.2M params, 16.4 MB FP16 IR, 15 s window): compiles
and passes cosine ≥ 0.999 vs the same-IR CPU reference **on both
generations** — NCS1 cosine 0.999978 (6.8 s per window, first shot) and NCS2
cosine 0.999907 (**350 ms per 15 s of audio ≈ 43× real-time**). The 30 s
window drifts to 0.9975 on NCS2 (FP16 accumulation span) and wedges the
NCS1 infer queue; the window reduction fixes both. Full campaign, verdicts
and the export workaround tooling:
[docs/shave/VERIFY_2026_CAMPAIGN.md](https://github.com/chadstthomas-svg/myriadforge/blob/main/docs/shave/VERIFY_2026_CAMPAIGN.md).
