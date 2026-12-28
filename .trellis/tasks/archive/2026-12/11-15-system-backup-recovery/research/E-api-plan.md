# E — administrator recovery API

Status: 2026-12-25, first version of the API and the panel written in private copies. Nothing is accepted. Follows [design §5, §6, §10](../design.md) and the [host matrix](E-host-acceptance-matrix.md). Starts in a private copy; it enters the tree only after B-final is accepted.

## Routes

Prefix `/api/admin/system-recovery`. Same guards as the C7 routes: current browser administrator, closed body and query, no duplicate keys, bounded size, `no-store`, fixed error details.

| Route | Result |
| --- | --- |
| `GET /capability` | Whether a restore can start now, and one closed reason code if not. No paths. |
| `GET /protections` | Eligible protections from `list_protection_sources`. Added to the design's list, because a protection can be a target and nothing else lists them. |
| `POST /preview` | Runs `create_review`. Returns the review id, token, expiry, bound target fields and impact summary. |
| `DELETE /reviews/{review_id}` | Runs `cancel_review`. Releases only that review's pin. |
| `POST /confirm` | `202` for a newly accepted request, `200` for an exact replay. |
| `GET /requests`, `GET /requests/{request_id}` | Read-only outcomes for any current administrator. |

## Rules

- The server computes both digests. The compatibility digest covers the app version, the live schema fingerprint, the storage paths and the reserved login name; the contract digest covers a fixed version of the safety rules. Confirm recomputes them and refuses a change.
- Confirm receives the bound target fields back from the client. `accept_request` compares them with the review, so no new control method is needed.
- The password goes only to `create_review`. It is never logged, stored or echoed, also not in validation errors.
- Confirm accepts durably first, then calls `RecoveryCoordinator.start`. If the thread does not start, the request is ended as `aborted_before_switch` and the client gets an error. If that also fails, the outcome is reported as unknown.
- Acceptance and start happen under one lock. The same confirmation starts a request only if it is still `accepted` and no thread runs it, so an unowned request can be picked up again. The coordinator is created and the administrator is read again before the acceptance.
- An accepted request without a thread is reported as `restart_required`.
- A failure after a possible acceptance is reported as unknown. A confirmation is refused while a preview runs.
- Bodies are limited to 64 KiB. `GET` and `DELETE` accept no body fields. The access log drops the query of these routes.
- A storage path or reserved login name changed since the start refuses a preview and a confirm until a restart.
- `main.py` creates the coordinator with the running event loop, only for a `normal` session. In `recovery_audit` mode the capability route reports that a restart is needed.
- Preview discloses: all users, accounts and files go back to the backup time; everyone signs in again; Agent credentials are revoked; whether automatic snapshots and single-project restores stay paused; whether automatic recycle-bin cleanup is on; the smallest free space of the volumes used; the later repair of the reserved administrator at an ordinary start; retained pairs used out of four; what stays unchanged.

## Tests first

- Non-administrator, Agent token and changed administrator on every route; unknown and duplicate keys; body and query limits.
- Wrong password, attempt limit, and no password in the response or log.
- Full preview, confirm and completed restore through HTTP, then the old token refused and a new login accepted.
- Same confirm sent twice, also concurrently: one request, one thread.
- Thread start failure, uncertain control commit, expired and cancelled review, changed digest.
- From the B-final notes: `create_review` with an uncertain commit and with a failing `source.close()`.

## Not decided here

How protection slots are freed is an open user decision. Until then, four retained pairs refuse a new restore and the capability route says so.
