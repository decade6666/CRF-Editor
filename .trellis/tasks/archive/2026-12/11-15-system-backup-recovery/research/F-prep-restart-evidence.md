# Restart evidence — isolated first installation, not F acceptance

## Three actual process interruptions (2026-12-22)

Execution `task/system-backup-recovery-exec`, `e32c4663fa4a67aa47ffec4a5641d6b1f20d679d`, 104 dirty entries / 661 verified inputs before J1. Separate temporary test during the J1 window; no dependency on its host edits. Backend `system_recovery_generation.py:676–709`, `system_recovery_control.py:2614,2690`, `system_recovery_bootstrap.py:876,965–1009`. Real bootstrap **only**: not FastAPI lifespan, a real service, or a recovery request. One synthetic SQLite file per case, explicit isolated paths, fresh child environment with jobs disabled. No change to product code or existing tests for this evidence.

The test observes Python function entry/return and uses immediate child exit, without unwinding the child's cleanup handlers. The parent requires the exact injected exit code, checks the external control file and marker presence, and starts **two new processes in succession** over the same fixture. Both must exit 0 with unchanged business DB and marker bytes/presence. No access to actual configuration, users, database or services.

| Interruption | Required exit | Result on both fresh boots |
| --- | ---: | --- |
| Prepared installation transaction returned; before marker write | 71 | PASS: no marker created; inspection blocked, no business admission, no engine, ordinary shutdown disallowed. |
| Marker writer returned; before initialization commit | 72 | PASS: retained marker, same blocked checks. A marker alone did not authorize startup. |
| Initialization commit returned a snapshot; before provider handoff | 73 | PASS: normal bootstrap, same snapshot as the initialized installation on disk. This is a pre-existing synthetic DB, not the missing-DB case. |

M = `/tmp/crf-c8-exec-8J0sYD/host-boundary-oA22nON4/`. `test_initial_boot.py` SHA-256 `b12ad41fdb069b4742172ee09f20b7b475859b7eb70f89cc644a3564f3856440`. From execution backend, with M set to that directory, `CRF_DISABLE_BACKGROUND_JOBS=1 PYTHONDONTWRITEBYTECODE=1 bash /tmp/crf-a1-pytest.sh -c pytest.ini -p no:cacheprovider -q --tb=short --basetemp="$M/boot-base" --junitxml="$M/boot.xml" tests/test_test_environment_isolation.py "$M/test_initial_boot.py"` → `boot.log`, **original exit 0, 8 passed** (5 isolation guards + 3 process cases), 1 existing dependency warning. Never reuse basetemp. No coverage measurement, no power-cut/physical-durability inference. No real credentials. No cleanup.

## Remaining restart checks — BLOCKED / NOT RUN in this probe

The following are future acceptance obligations from [design §§6,8,11](../design.md) and the approved implementation archive §§3–4. Test names are pointers to existing lower-level cases, **not** evidence of an actual interruption at those boundaries. No stopped operation may be reissued to fill these rows.

| Boundary | Check after an actual restart | Existing distinction |
| --- | --- | --- |
| Before/after admission close, quiescence, protection and staging | Only proven pre-fence state may abort to the previous installation. No bootstrap mutation, account healing or early jobs. Incomplete proof stays blocked. | `test_system_recovery_lifecycle_bootstrap.py:509,657,1399` checks callback requirements, audit-only lifespan and held work; missing real callbacks still block. |
| Fence advance before first switch intent | Never ordinary abort once the matching marker/fence advanced. Reopen only after verified rollback activation, not a restored old session. | `test_system_recovery_switch.py:677,1806` distinguishes fence and marker cases in process. |
| Each intent, old/target move, directory sync and recorded result | Validate database, journal companions and all managed namespaces against the fixed plan. Preserve all uncertain resources; never serve a mixed generation. | `test_system_recovery_switch.py:738,2054,2115` tests partial switch and companion reconciliation. |
| Activation batches, single commit, readiness and receipt | No partial transform, fresh increments or repeated activation. The actual direction determines the administrator readiness check. Loss of a response does not authorize submission. | `test_system_recovery_switch.py:266,1056,1138,1172` covers transaction, finalization and outcome cases. |
| Failure within each rollback attempt and restart after exhaustion | One attempt per process, two durable attempts per request, 600 s cooperative limit each. A further process stays blocked without mutation. | `test_system_recovery_switch.py:829,1508,2686` is not a sequence of independently killed application processes. |

Before crediting any row, capture the exact injected boundary, process status, next-boot controller/admission and job state, durable attempt and receipt result, DB/file consistency and preserved control/protection evidence. Process exit is not host power loss. [Operator draft](F-prep-operator-runbook-draft.md) remains unpublished. No F, B-final, C5 or whole-system acceptance.
