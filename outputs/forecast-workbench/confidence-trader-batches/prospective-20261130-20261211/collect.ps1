Set-Location -LiteralPath 'C:\Projects\LiquidAIty\main'
$env:PYTHONDONTWRITEBYTECODE = "1"
& 'C:\Projects\LiquidAIty\main\apps\python-models\.venv\Scripts\python.exe' -u 'C:\Projects\LiquidAIty\main\scripts\confidence_trader_forward.py' collect 'C:\Projects\LiquidAIty\main\outputs\forecast-workbench\confidence-trader-batches\prospective-20261130-20261211' *>> 'C:\Projects\LiquidAIty\main\outputs\forecast-workbench\confidence-trader-batches\prospective-20261130-20261211/scheduled.log'
exit $LASTEXITCODE
