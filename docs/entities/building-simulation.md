# Building Simulation

Submits OpenStudio workflows for EnergyPlus simulation and retains native results and input provenance.

## Source

- [`agent-products/nrgsim/services/run_solar_shoebox.py`](../../agent-products/nrgsim/services/run_solar_shoebox.py)

  Prepares one explicit candidate, submits it to upstream MCP, and retains native EnergyPlus results and input provenance.

- [`agent-products/nrgsim/services/verify_weather_sizing_http.py`](../../agent-products/nrgsim/services/verify_weather_sizing_http.py)

  Exercises the real inspector transaction and MCP OSW run with EPW-defined sizing periods and actual node/coil diagnostic requests.

- [`agent-products/nrgsim/services/weather_sizing_measure.py`](../../agent-products/nrgsim/services/weather_sizing_measure.py)

  Adds the exact frozen OSM sizing-period fields to the translated IDF before EnergyPlus. It does not choose or synthesize weather.

## Associated tests

- [`agent-products/nrgsim/services/test_sizing_controls.py`](../../agent-products/nrgsim/services/test_sizing_controls.py)
