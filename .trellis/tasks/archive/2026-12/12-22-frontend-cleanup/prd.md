# 前端死代码与重复逻辑清理

Parent: `12-22-code-slimming` (ownership map and session rules).

## Goal

Less frontend code, one implementation of each shared behavior, and no visible change.

## Requirements

1. Remove the 28 custom properties in `styles/main.css` that nothing reads, in both light and dark blocks: `--color-accent-{hover,subtle}`, `--color-info{,-bg,-border,-text}`, `--color-primary-light`, `--color-{success,warning}-{bg,border,text}`, `--font-xs`, `--indigo-{50,400,500,600}`, `--radius-xl`, `--shadow-{md,lg,page}`, `--space-{xs,sm,md,lg,xl,2xl}`. Re-check each for `var()` use first, including inside other properties.
2. One shared helper for "session expired or token replaced in another tab", used by `useQuickHistoryControls.js`, `useDesignBaselines.js`, `useQuickHistorySafety.js`, `useDesignBaselineComparison.js` and `useSystemBackups.js`. Each caller keeps its own reset steps and their order, and still unsubscribes on dispose. `App.vue` stays as is.
3. One definition each for request-ID generation (`newRequestId` / `newBackupRequestId`), `failureText`, and the backup download size cap (`useApi.js` / `useSystemBackups.js`). Existing exported names that tests import stay available.
4. Approved 2026-12-28, including only corresponding assertions in mixed tests: remove `candidateDisplayText`, `DB_TYPE_OTHER`, `buildFinalProjectDeleteConfirmMessage`, `readRowHeightOverrides` and `samePolicyBody`, which only tests use. Preserve live row-height clamping coverage.

## Acceptance criteria

- [x] For each of the five composables, a test shows state is cleared on `crf:auth-expired` and on a `crf_token` storage change, is not cleared for other storage keys, and nothing fires after dispose.
- [x] `npm test`, `npm run lint` (no new problems) and `npm run build` pass.
- [x] Light and dark themes look unchanged on the designer, admin and backup pages in a browser, or this is reported as not run.

## Out of scope

- `ACRF_ANNOTATION_BORDER_COLOR` and `ACRF_ANNOTATION_TEXT_COLOR`: they document the shared annotation contract.
- The strict response validators in `useSystemBackups.js`; splitting large components.
- `is-bordered`, `session-timer--*` and `sortable-*` styles: these class names are set at runtime.

## Handoff

Verification: [integrated evidence and scope](../12-22-code-slimming/implement.md).
