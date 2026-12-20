# Building Results

Compares measured simulation channels on a common timeline and distinguishes missing samples from zeros.

## Source

- [`agent-products/nrgsim/client/src/components/energy/ResultComparison.tsx`](../../agent-products/nrgsim/client/src/components/energy/ResultComparison.tsx)

  Draws real case channels on one time axis and shared quantity scale. Null samples break lines instead of becoming zeros.

- [`agent-products/nrgsim/services/output_controls.py`](../../agent-products/nrgsim/services/output_controls.py)

  Separates requested variables from recorded SQL channels and retains dictionary provenance.

- [`agent-products/nrgsim/services/results.py`](../../agent-products/nrgsim/services/results.py)

  Projects saved case outputs into aligned, unit-preserving comparisons for the modeling workspace.

## Associated tests

- [`agent-products/nrgsim/services/test_results.py`](../../agent-products/nrgsim/services/test_results.py)
- [`agent-products/nrgsim/tests/ResultComparison.spec.tsx`](../../agent-products/nrgsim/tests/ResultComparison.spec.tsx)

## Additional implementation files

- [`agent-products/nrgsim/services/verify_study_http.py`](../../agent-products/nrgsim/services/verify_study_http.py)
