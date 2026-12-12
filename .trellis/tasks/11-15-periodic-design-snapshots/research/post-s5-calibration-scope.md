# H0 Calibration Envelope — Authorized Single Run, Stopped

## Authority / Purpose

- Formal human authorization through AskUserQuestion: **授权有限基线校准（推荐）**. This permits one run within the resource/operation bounds below, not implementation, production access or threshold changes.
- Run roots: tools `/tmp/crf-c6-h0-tools-0ie4Do`; synthetic source/artifacts `/tmp/crf-c6-h0-run-9xORQR`. Python 3.10.21 in the existing backend venv; initial `/tmp` free space about 196 GiB, above 5 GiB. HEAD/main unchanged `ef40884`.
- Isolation refinement: copy only source `.py` and the two needed test helpers, byte-identically, into the generated root before import. This makes `config.py`'s module-level path resolution point to a nonexistent synthetic config, avoiding even metadata access to the real config. Do not load pytest conftest/lifespan or generate credentials. Fixture users have no passwords/tokens and are not login accounts.

Active task: `.trellis/tasks/11-15-periodic-design-snapshots`. Initially planning-only; the separate formal choice above authorizes exactly one calibration run within this envelope. Implementation, production access and threshold changes remain unauthorized.

Goal: collect a small, isolated baseline for selecting conservative purge work envelopes and manual-admission expectations. Do not guess production quota values. Existing backend code is used unchanged; this cannot prove the cost of future accounting guards, final safe thresholds, cold-host performance or deployed capacity. Re-measure affected paths after implementation and keep all previously unclosed gates explicit.

## Authorized Resources / Operations (one run only)

- Existing C6 worktree and `~/.venvs/crf-editor/bin/python`; existing pytest fixture/helper code. Temporary test scripts/logs only, outside tracked project files; no dependency, build-script, CI or persistent runner change.
- One fresh isolated `/tmp` root; generated synthetic designs/databases only. Never reuse the retained test DB, restore evidence from trash, copy real config/database/uploads or read credential values.
- At most **2 GiB of newly allocated test artifacts at any time** (DB + WAL + temporary copies). Check the actual target filesystem has at least **5 GiB free** before starting and before each larger case; stop before the artifact envelope or 1 GiB floor is breached. Reaching a resource ceiling is not a pass and does not authorize expanding it automatically.
- One calibration run, sequential profiles, at most three samples per profile; no parallel full suites, server, browser, login, random account/JWT/Agent credentials or HTTP restore/policy/delete requests. A two-connection SQLite contention probe is permitted only inside the generated DB if the human chooses this envelope.
- Keep logs/metadata (no payload dump, token or connection string). Apply the standing authorized recoverable-trash cleanup rule to generated DBs/sidecars, keeping at most the newest test DB, never emptying trash or claiming disk space was reclaimed.

## Baseline Profiles

| Question | Synthetic baseline | Bound / interpretation |
| --- | --- | --- |
| Existing final-purge payload cost | Metadata and valid quick payloads in small/medium/large candidates: 8, 32, 64 and 128 MiB stored total; every row within current codec limits | Exercise current manual/scheduled shared purge service with isolated sessions, no external API. This only rejects unsafe candidates; passing is not a final threshold |
| Row-count/cascade cost | Many small snapshots plus bounded reviews/receipts; candidate metadata counts 100, 500 and 2000 | Reuse valid helper shapes; count actual stored bytes/rows. If row construction or cascade would exceed the resource envelope, report not run, never truncate while claiming full shape |
| Concurrent writer impact | A second file-backed SQLite connection probes during each selected current purge | Measure successful-BEGIN→COMMIT hold and competing wait separately; any ≥5 s STOP, no retries to erase a failure. Existing runtime busy timeout unchanged |
| Manual opportunity between projects | Two or three synthetic eligible projects using the current capture unit/loop admission, latest-payload decode and the existing nonblocking slot | Record current busy/refusal opportunities and unit completion boundaries only. Do not implement priority/wait queues or assert a hard fairness guarantee |
| Largest per-record decode / validation | One valid near-current-limit design, if it fits the same resource envelope | No weakening 50,000-row/32 MiB bounds or corrupt-latest verification. Warm-cache diagnostic only |

Some payload/count combinations need only representative boundary cases, not an exhaustive Cartesian product; record the exact finite schedule before execution. Maximum **12 distinct profiles × 3 samples**, with early STOP ending the run. Do not synthesize large histories just to chase a passing number.

## Frozen Finite Schedule (before execution)

- Profiles 1–8: nominal stored quick history 8/32/64/128 MiB × current manual/scheduled caller; three fresh synthetic DB samples each. Exact stored bytes and rows are reported, not assumed equal to nominal sizes.
- Profiles 9–11: 100/500/2000 small snapshots, with the same number of expired reviews and compact synthetic receipt rows; caller manual/scheduled/manual, three samples each. Receipt payload is a small valid storage-level fixture, not an executed restore result; this does not cover maximal 4 KiB receipts.
- Profile 12: valid near-32 MiB expanded design, direct decode and current unchanged-project unit; one synthetic manual slot attempt during the unit plus one explicitly between it and a second project's unit. Three samples. This tests boundary opportunities, not a new fairness mechanism or concurrent fairness guarantee.
- Current manual route function is called directly with an isolated Session and a passwordless synthetic User object, no HTTP/auth boundary. Scheduled cleanup uses its existing service. Both receive a test-owned IMMEDIATE transaction before invocation; hold includes preflight reads and the probe handshake, not native HTTP admission timing.
- Temporary script: `/tmp/crf-c6-h0-tools-0ie4Do/calibrate.py`. It freezes this 12-profile schedule in the generated `report.json` before measured work. No pytest conftest/app lifespan. No future accounting guards or mitigation prototype are installed.

## Evidence / Stops

- Record Python/SQLite version, PRAGMAs, page sizes, database/WAL sizes and per-operation metadata counts. File-system queries are limited to generated roots and their volume's free space, never production paths.
- Record warmed/unknown cache state honestly. No global cache clear, per-file cache eviction/cold-read experiment, host/restart/clock adjustment, affinity change, proxy/provider configuration or use of systemd/8888.
- ≥5 s writer hold or competing wait is STOP under the unchanged rule; unexpected graph/counter/FK loss, disk/resource ceiling, export/cleanup failure or an invalid fixture also stops that profile/run. Preserve failure evidence; no new threshold or retry-until-green.
- No production/time guarantee from a passing baseline. New accounting-trigger overhead, confirmed deletion semantics and priority behavior must be verified on their final code before any H3/H4 acceptance; existing guest-only/cold-evidence limits remain.
- Report run, failed, skipped/blocked and not-run separately, with commands and the exact synthetic schedule. Do not label a missing near-max or receipt-heavy case as covered by a smaller profile.

## Not Included

No product code/schema/API/default implementation, normative PRD/AC or five-second-gate rewrite, real data, database compaction/VACUUM, trash restoration/permanent deletion, credentials, production deployment, Git lifecycle, C5/C7 start or automatic continuation into H1.

## Actual Outcome / Next Gate

- The single authorized run ended with exit **1**: profiles 1–11 completed **33** samples; profile 12 sample 1 failed because the temporary runner omitted the required `policy` argument. It has no valid recorded sample; samples 2–3 were not run. No script repair or retry occurred. Full results, evidence hashes and limits: [post-s5-calibration-results.md](post-s5-calibration-results.md).
- Completed samples stayed below the unchanged five-second hold/wait stops and the observed resource envelope. This is a partial baseline, not completed H0, a selected safe threshold or fairness acceptance.
- Recoverable cleanup moved 34 older DB paths, keeping only the newest failed-profile diagnostic DB; the raw report, failed script and logs remain. Cleanup details and manifest are in the results record.
- This original single-run authorization is consumed. The human subsequently granted a separate bounded profile-12 continuation on2026-12-06; it completed three new samples without replaying the33 purge samples or changing this failed run. See [post-s5-calibration-continuation.md](post-s5-calibration-continuation.md) for that authority, evidence and current cleanup state. No further measurement, resource/gate expansion or implementation follows automatically; final implementation remains separately authorized.
