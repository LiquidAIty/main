# Building HVAC

Checks the packaged DX air loop, its served zone and sizing behavior against simulation results.

## Source

- [`agent-products/nrgsim/services/packaged_rooftop.py`](../../agent-products/nrgsim/services/packaged_rooftop.py)

  Validates one real packaged DX air loop and its served zone without implementing another HVAC recipe or compliance transformation.

- [`agent-products/nrgsim/services/verify_design_day_http.py`](../../agent-products/nrgsim/services/verify_design_day_http.py)

  Retains unchanged reference cases and proves inspector edits, native sizing environments, annual diagnostics and exact comparison identities.

- [`agent-products/nrgsim/services/verify_rooftop_http.py`](../../agent-products/nrgsim/services/verify_rooftop_http.py)

  Tests System 3 on a separately named shoebox copy and retains exact loaded-route, model and simulation evidence.

## Associated tests

- [`agent-products/nrgsim/services/test_packaged_rooftop.py`](../../agent-products/nrgsim/services/test_packaged_rooftop.py)
