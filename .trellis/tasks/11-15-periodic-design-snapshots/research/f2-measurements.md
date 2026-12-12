# C6 S1a F2 — Physical Component Evidence

## Verdict / Authority

**Final v6 cleared the literal component stops only under this WSL2 host's warm-cache-biased test conditions, not S2/job/restore/production acceptance.** Main independently re-parsed the stdout JSON:3 profiles,36 baseline/history operations, all observer gaps≤100ms, no observer errors and competing UPDATE readiness before every writer operation. Independent Fable static review found0 blocking production issues, conditional on accurate disclosures. Across all valid runs v4–v6, paired export increment reached3.9835s; minimum-baseline sensitivity reaches4.4730s, leaving only0.5270s to the5s stop. Do not interpret one faster final run as capacity assurance. No storage/export rewrite, timeout/limit change, default-on capture or S2 authorization follows.

Fable's bounded judgment permits policy-free production primitives plus existing export/purge callers. It supplies no artifact-removal permission. Generated DBs/scenario copies/exports are outside the repository and pytest cleanup, but **not protected from OS temp cleanup**. Installed `/usr/lib/tmpfiles.d/tmp.conf:11` is `D /tmp 1777 root root 30d`; the installed setup unit runs `--create --remove --boot`, and the clean unit/timer configure age-based daily cleanup. Service activation was not queried; PID1 executable inspection was denied, so no claim is made that every WSL restart necessarily executes those units. The verified configuration is sufficient to reject any promise of durable `/tmp` retention. Small evidence backup and the roughly69GiB of DBs require a separate retention decision; none were copied/deleted. Earlier logs/roots remain listed in `s1a-progress.md`:v1/v2 failed validity, v3's false pytest pass was rejected, v4/v5 cleared their recorded warm component stops, and v6 adds explicit UPDATE readiness.

## Actual Command / Provenance

```bash
cd /home/decade/crf-editor-c6-s1a/backend
CRF_C6_F2_SCALE=1 bash /tmp/crf-c6-s1a-pytest-20261129.sh tests/test_design_quick_scale.py -q -s --tb=short
```

The temporary invocation wrapper clears proxy variables without displaying values and execs the existing `/home/decade/.venvs/crf-editor/bin/python` in this worktree. It is not a repository runner. Final result: **1 passed,1 existing Starlette deprecation warning,121.49s**. Default execution skips scale; skip is never acceptance.

- Full stdout JSON: `/tmp/crf-c6-s1a-f2-v6-20261130.log`, one `C6_F2_RESULT=` document; SHA256 `66c97f86bed73e23c799f174bb5920fd89c7c364bec5447ee1fde59e973dc895`.
- Final generated DB/copy root: `/tmp/crf-c6-f2-2yg_ll1v`; each returned export path is named in JSON. Previous roots are listed in `s1a-progress.md`. Do not delete without authorization.
- Measured scale-module SHA256: `a752cc6d4787e8bb27c035422866becebdae3b24d7a3a4aab50d87c7c7a53fe8`.
- Measured storage-helper SHA256: `c9fd34af7c7bb04d76812aca0cd826791212ed9e4dc3271499ec17b3f2b16247`.
- Probe-readiness regression first failed1/12 on the absent handshake. Its fix plus storage/observer selection passed37 cases/3.55s before v6, with no production edit. Normal observer tests exercise validity/deadline starvation/exact risk boundaries; they are not performance measurements.

## Environment / Observation Validity

Python3.10.21 / SQLAlchemy2.0.54 / SQLite3.53.1, WSL2 Linux development host. Per-profile engines match a hermetic production-factory connection on all recorded PRAGMAs: `foreign_keys=1`, `journal_mode=wal`, `busy_timeout=5000`, `synchronous=1` (NORMAL), `secure_delete=0`, `temp_store=0`, `page_size=4096`. No real runtime DB/config or production singleton was repointed.

Existing export connections remain unchanged: initial fresh-copy mode `delete`, backed-up/reopened-copy mode `wal`, initial FK0 and synchronous2; busy_timeout5000, secure_delete0, temp_store0, page_size4096. Effective user/project prune connections additionally record FK1 after the existing PRAGMA. Results do not transfer to unrecorded settings/hosts.

Each profile contains a small active owned project plus a recycled owned project retaining2016 scheduled rows and one maximum valid protection row. Baseline was seeded once with identical product/C2 data and copied **before** quick insertion, never obtained by deleting history; no residual quick pages. Setup is checkpointed, and C2 data stays on the nonpurged project. Schema-valid synthetic text is chosen to meet stored-size targets, not sampled from private projects or credentials. These are not real-data compression ratios.

A spawned observer independent of the measured process's GIL samples all distinct DB/tempfile/SQLite-temp devices every requested10ms, tracks copy/journal/WAL and the measured parent's unlinked SQLite-temp FDs. Actual maximum gaps11.429/19.934/20.338ms by profile. Fixed deadlines are not postponed by phase messages. Both baseline and history are validity-gated. Free-space deltas are **whole-volume observations and may include unrelated activity**. JSON retains absolute/sampled-per-phase file/volume peaks and unlinked-temp bytes; a sub-interval phase may be absent, not asserted to use zero space.

Every profile passed free-space preflight covering source, four destructive-scenario copies, export/WAL headroom and reserve on every observed device. Conservative requirements by target:3223959552 /11287959552 /21367959552B; exact available bytes are in JSON. Insufficient space fails before seeding, never skips/fills a profile. No automatic removal.

## Sizes / Codec Components

MB targets are decimal; actual byte counts drive accounting.

| Target stored bytes/row | Actual stored / expanded bytes | Scheduled rows | Retained stored bytes incl. maximum protection | Live DB bytes | Baseline DB bytes |
|---:|---:|---:|---:|---:|---:|
|100000|100005 /132026|2016|227026842|232476672|344064|
|500000|499982 /660088|2016|1033380474|1036193792|344064|
|1000000|999996 /1320109|2016|2041408698|2045001728|344064|

The maximum-expanded valid row reaches **33554432B (32MiB) expanded**, stored **25416762B**; it is not a maximum-stored-size/compression worst case. Preparation3.3022–3.4071s means synthetic fixture generation, C2 decoding and the calibration encode, not S2 design capture. Encode2.7776–2.9104s and decode+verify1.7417–1.8609s were timed with `tracemalloc` active and include tracing overhead; they are not uninstrumented algorithm latency. Their `tracemalloc` peak is394522788–394522972B; process `ru_maxrss`541880–633028KiB is cumulative process high-water, not an operation increment or combined observer/process total. The per-byte depth scan is included, not independently profiled. All preparation/compress/decode is outside this writer; S2 must measure its complete unit and actual latest-verification placement.

## M1 / M2 — Writer Storage Components

Hold runs from the production `begin_snapshot(write=True)` successful IMMEDIATE return through COMMIT return. The real second connection uses5000ms busy timeout. SQLite trace signals when its UPDATE has actually begun; the writer waits for that signal before executing the component. Every result asserts `ready_before_measured_operation=true`, completed probe and no SQLITE_BUSY. Probe time includes its own commit. This does not measure future S2 eligibility/recheck/status or round costs.

| Target | Prefix delete rows / stored bytes | M1 maximum insert + delete hold / probe s | M2 delete-only hold / probe s | M1 WAL peak / residual bytes | M2 WAL peak / residual bytes |
|---:|---:|---:|---:|---:|---:|
|100000|500 /50002500|0.2025 /0.2010|0.0204 /0.0419|25923072 /25923072|313152 /313152|
|500000|134 /66997588|0.1406 /0.1337|0.0192 /0.0220|25984872 /25984872|379072 /379072|
|1000000|67 /66999732|0.2740 /0.2275|0.0237 /0.0536|25881872 /25881872|276072 /276072|

Prefixes stop before either500 rows or67108864 stored bytes, never skip a large next row, and assert actual deleted counts/bytes. Metadata selection/preparation is outside these writer components. WAL residual is before engine disposal, not immediate disk reclamation.

## M4 — Both Existing Final-Purge Callers

The actual admin handler runs through TestClient with synthetic principal and profile-session overrides, no credentials/lifespan startup. The actual scheduled-recycle caller is `run_recycle_bin_cleanup`. Each operates on a fresh scenario copy. The harness supplies an IMMEDIATE **before** the existing caller to produce a conservative common writer component: not native-route admission/authorization/HTTP timing. DB CASCADE removes C6 rows without Project ORM payload relationships. Assertions remove only the recycled target and preserve the other project; functional suites separately cover leases, rollback, recycle retention and sealed-file isolation.

| Target | Admin baseline hold/probe s | Admin history hold/probe s | Scheduled baseline hold/probe s | Scheduled history hold/probe s |
|---:|---:|---:|---:|---:|
|100000|0.0173 /0.0256|0.0510 /0.0583|0.0343 /0.0363|0.0789 /0.0824|
|500000|0.0112 /0.0215|0.2103 /0.2612|0.0554 /0.0626|0.2317 /0.2679|
|1000000|0.0293 /0.0433|0.3526 /0.4680|0.0543 /0.0761|0.3686 /0.4464|

Baseline WAL peak/residual16512B; history527392 /2690392 /2315472B by profile, equal sampled peak/residual. No C6 policy/job/restore is executed.

## M5 — Three Existing Product Exports

Unmodified full/user/project functions still backup the whole DB, strip only the copy and VACUUM; user/project retain the second prune+VACUUM. Outputs assert no history tables and zero freelist. Baseline peak/live ratios are disclosed, never used as the withdrawn2× stop. Complete connection and sampled phase-file states are in JSON.

| Target | Export | Baseline / history wall s | Increment s | Baseline / history peak temp bytes | Increment bytes | Increment / retained stored |
|---:|---|---:|---:|---:|---:|---:|
|100000|full|0.0828 /0.5177|0.4349|704512 /233021440|232316928|1.0233×|
|100000|user|0.1013 /0.5049|0.4037|663552 /233091072|232427520|1.0238×|
|100000|project|0.0928 /0.5049|0.4122|733184 /233091072|232357888|1.0235×|
|500000|full|0.2791 /1.9622|1.6831|700416 /1037606912|1036906496|1.0034×|
|500000|user|0.7681 /1.9962|1.2282|733184 /1037574144|1036840960|1.0033×|
|500000|project|0.0998 /1.8948|1.7950|667648 /1037606912|1036939264|1.0034×|
|1000000|full|0.5755 /3.1610|2.5855|733184 /2047410176|2046676992|1.0026×|
|1000000|user|0.3901 /4.1304|3.7403|700416 /2047410176|2046709760|1.0026×|
|1000000|project|1.0083 /2.8923|1.8840|733184 /2047455232|2046722048|1.0026×|

Baseline peak/live ratios1.9286–2.1310× illustrate why2×live-DB was withdrawn. The valid stop remains incremental temp>1.5× retained quick stored bytes. A single DB-sized copy is only a lower bound, never a peak-space guarantee.

## Cross-Run Sensitivity / Cold-I/O Limits

Do not cherry-pick v6 or v5. Across valid v4–v6, maximum hold0.565556s, probe0.484790s and paired export increment3.983488s. Baseline databases are all344064B yet their measured wall times vary substantially. Single-pair subtraction can therefore flatter an increment; noise/load/cache effects are not isolated, and no causal claim that another process caused them is proven.

A sensitivity check subtracts the minimum observed baseline for each export kind across all valid runs:full0.082800s/user0.095787s/project0.092770s. This is not a replacement for the frozen paired gate or a new performance pass:

| Valid run | Largest paired increment s | Largest minimum-baseline sensitivity increment s |
|---|---:|---:|
|v4|3.9835|4.4730|
|v5|2.8998|3.2649|
|v6|3.7403|4.0346|

The conservative observed sensitivity leaves approximately0.527s to5s. Every source/copy was just generated or copied, with no explicit cache eviction: treat all results as **warm-cache-biased, not controlled cold reads**. No concurrent test suite was started by this session during these measurements, but host-wide competing work/load was not measured or excluded. Whole-volume baseline subtraction can also mask space growth; reported stable small baselines are observations, not proof of exclusive disk access. Future acceptance should include attributable-file checks/quiet-host evidence rather than infer cold capacity from these runs.

For scale intuition only, if the~2.041GB retained bytes had to be read as *additional serial cold I/O*, `bytes/(5-warm_seconds)` implies~0.46GB/s for purge,~2GB/s using the paired export margin and~3.9GB/s using the conservative sensitivity margin. These are assumption-dependent arithmetic, **not measured throughput requirements or guarantees**; CPU/I/O overlap, cache layers and real graphs differ. Slow/cold disks could trip the existing export or purge-lock stop. WSL ext4 `statvfs` also does not establish Windows-host free space or actual VHDX growth; neither was measured. Large future runs/copies need host-space checks too.

## Stops / Reuse / Limits

No literal hold/probe≥5s, export failure, paired increment≥5s or temp increment>1.5× occurred in the recorded warm runs. V6 maximum hold/probe0.3686/0.4680s, paired increment3.7403s, gap20.338ms; cross-run maxima/sensitivity above govern the risk discussion. Invalid observations remain rejected. Human confirmation2026-11-30 requires cold-read/production-like evidence to meet unchanged stops **before S2 implementation**. Only small logs/coverage/manifests/diff are authorized for persistent local backup; the~69GiB DBs are neither copied nor deleted. These choices do not authorize S2, production access or cache clearing.

S2 must still measure coherent current read/canonicalization, actual latest verification, eligibility/pins/status/rechecks, multi-project rounds, busy/changed races, drain/shutdown under its own authorization. S3b must measure real restore with5000 proposals. This does not cover restore, real traffic beyond one probe, production host/disk, real compression ratios, HTTP/proxy streaming or capacity guarantees. Do not enable default-on capture, advance slices or perform Git/deployment/removal automatically.
