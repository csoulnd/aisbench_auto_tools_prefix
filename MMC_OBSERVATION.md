# MMC GET media observation

The test tool keeps its original dataset generation, all-prefix warmup, formal AISBench execution, performance calculations and CSV format. Experimental replay, cold/hot preparation, pressure prefixes and interactive SSD confirmation have been removed.

Append these options to an existing generated-prefix test command:

```bash
--observe_mmc --mmc_meta_config /path/to/mmc/meta.conf
```

Observation requires `--dataset_type prefix_cache --prefix_test` without accuracy mode. The existing `MMC_META_CONFIG_PATH` can supply the config path instead. The config is read locally; HTTP counters are sampled only immediately before and after formal AISBench, never during warmup. No new options means no MMC observation. Do not run against a Meta service shared by concurrent experiments if per-test attribution is required.

The independent table after the original prefix-hit table displays total MMC GET operations, DRAM/SSD/OTHER counts and percentages (two decimals), UTC window, failure counts and eviction/flush/rewarm deltas. These are operations, not tokens, client requests or a guaranteed prefix ratio. OTHER is the remainder of total GETs after the two medium counters. Counter resets, overlapping counts, GET/batch-GET/rewarm failures or zero GETs suppress percentages and show the reason. A valid counter window does not rule out proxy retries; use original service logs to investigate them. This display does not depend on MODE/GROUP.

The original prefix/token table and CSV are unchanged. Missing before-test counters stop observation-enabled execution before formal requests; missing after-test counters display an unavailable result. No service cache policy, deployment, model parameters or request contents are modified.

Read-only native audit comparison (timestamps use the native audit clock):

```bash
python3 mmc_observer.py \
  --audit /var/log/memcache_hybrid/logs/mmc-meta-audit.log \
  --since '2026-11-19 06:05:27' --until '2026-11-19 06:06:58'
```

Audit summaries occur approximately every 30 seconds. The command reports actual included sample boundaries, not an invented exact formal-test window; it rejects insufficient samples, gaps and resets. The existing user audit example yields GET 88416, DRAM 77364, SSD 11052 (12.50%), failures zero. It is historical evidence, not a newly executed test.

Read-only current counters:

```bash
python3 mmc_observer.py --mmc_meta_config /path/to/mmc/meta.conf
python3 -m unittest test_mmc_observer.py
```

Native MMC audit logs remain in `/var/log/memcache_hybrid/logs`; observation uses the existing test console logging and creates no separate evidence/archive hierarchy. Existing experiment logs and results are preserved.
