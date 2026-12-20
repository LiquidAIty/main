# Crash Diagnostics

Captures frontend failures and provides a copyable report with route, project and canvas context.

## Source

- [`client/src/components/diagnostics/FrontendCrashBoundary.tsx`](../../client/src/components/diagnostics/FrontendCrashBoundary.tsx)

  Catches root and Agent Builder render failures and presents the captured route, Project, canvas, stack, and recovery details as copyable diagnostics.

- [`client/src/lib/frontendCrashDiagnostics.ts`](../../client/src/lib/frontendCrashDiagnostics.ts)

  Captures React, window, and unhandled-promise failures with route and Project context for the visible copyable crash report.

## Associated tests

- [`client/src/components/diagnostics/FrontendCrashBoundary.spec.tsx`](../../client/src/components/diagnostics/FrontendCrashBoundary.spec.tsx)
