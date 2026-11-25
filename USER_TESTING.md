# Test LiquidAIty through Trading

Open the [Trading Project](http://127.0.0.1:9120/agentbuilder?projectId=cc1deb71-d059-46b8-975d-e2473dacf132). Use the existing Hermes Webapp sign-in link if Preview asks you to sign in. The Trading rail opens Portfolio and the Quant rail opens the forecast workbench.

An already-open Preview keeps its loaded chat code after an update. Finish or copy your unsent draft before refreshing the tab. If you see **A direct message is still in progress**, reload the tab to pick up the chat fix.

## Start with Main

- Ask a plain question such as “Compare a paper limit entry for the company I named with one alternative. Use this Project’s evidence. Show me the two ideas and the numerical comparison.” Main acknowledges a queued assignment. Look for the later worker result before treating the task as complete.
- For a paper execution test, explicitly include paper order placement in the request. Quant chooses the entry, quantity, limit and duration. Trader takes over the accepted order. Existing holdings and working orders are part of the check.
- Start a message with `@Quant`, `@Trader` or another connected Card name for a bounded direct question. The Card receives the text you send. You can keep sending to Main or other connected Cards while a reply is pending. Hermes handles ordering for a busy Card.
- Ask `@ThinkGraph` to inspect an existing Entity and reopen the Thinks supporting its relationships. Selecting an existing Entity in the graph lets you inspect that neighborhood visually as well.

## Inspect evidence in Quant

- Open **Quant → Candles**, enter a ticker, choose a timeframe and horizon, and select a model under **Forecast Models**. Under **Run operations**, select **Forecast** and click **Run**. Enable **Backtest** when you want a measured strategy or historical comparison. Keep the first check small.
- Read **Forecast run status** and **Backtest run status** for the actual result or error. **Forecast qualification** shows how much evidence was available. **Trade Count** shows contributing and excluded models for the selected trade and cutoff. An unavailable Count leaves room for a strategy decision based on other evidence.

## Inspect the broker result

- Open **Trading → Portfolio**. The exposure map separates held positions from pending entries. **Working orders** shows actual status, quantity, limit and fills. Use **Refresh portfolio** to update it. **Read [symbol] order** opens the exact receipt for an execution linked to Trader.
- Ask `@Trader` to reconcile the paper account and report current managed orders and fills. Trader can discover the order through its own account reader. **Accepted, 0 filled** means a pending order. A partial or complete fill shows the executed quantity. A rejected, canceled, or expired order can leave the Working orders list. Use its receipt or ask Trader for its exact status.
- A broker rejection has an actual Alpaca response or broker error. A missing tool, disconnected service, or uncompleted forecast is an application or data failure. Read the named Card’s result and the actual error before retrying a send that may have reached Alpaca.

## What has been exercised

Main acknowledged a real Bot Mode handoff. Hermes accepted separate Main and Trader deliveries during an active ThinkGraph read. The First Solar TaskGraph run delivered Analyst’s saved book to Designer and Hedger, then ran Quant’s forecasts and comparisons. A separate direct Quant turn produced an accepted Alpaca PAPER limit. Trader used its broker readers to discover the execution and Portfolio displayed it pending. Live coverage of every model, strategy, and broker terminal state remains open. The current Portfolio and broker receipt report the actual state at the time of the read.
