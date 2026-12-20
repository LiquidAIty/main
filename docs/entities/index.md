# CodeGraph Entities

Each page describes one feature and links to its implementation or its contract tests. The source headers explain what each file contributes. The structural graph supplies callers and dependencies.

When a feature changes, check its sources, revise the page and keep links relative. Related pages share a tagged source file. An associated test is a place to investigate. Its current result comes from the test runner.

## A

- [Agent Builder](agent-builder.md) — Organizes the project workspace for editing Cards and navigating the deck.
- [Agent Canvas](agent-canvas.md) — Connects saved Cards with wires and supports selection, positioning and camera movement.
- [Agent Input](agent-input.md) — Shows clarification and approval requests in Main and returns the user’s answer to Hermes.
- [Agent Messaging](agent-messaging.md) — Determines which wired agents an orchestrator may contact and associates each request with its project and conversation.
- [AgentGraph](agentgraph.md) — Connects Card topology with observed runs, mission lineage, published work and evidence of each contribution.
- [Application Database](application-database.md) — Connects Python rails to PostgreSQL with application database credentials.
- [Application Observability](application-observability.md) — Controls Prisma warnings, errors and optional database query logging.
- [Application Shell](application-shell.md) — Routes users between workspaces and coordinates shared panels, resizing, glass and navigation.
- [Application Startup](application-startup.md) — Loads configuration, initializes services, mounts routes and exposes readiness and shutdown controls.
- [Application Transport](application-transport.md) — Carries browser requests to the backend and forwards typed requests to Python rails.
- [Authentication](authentication.md) — Verifies users, sessions and service identities, then checks access to projects, Cards and operations.
- [Automated Trading Bots](automated-trading-bots.md) — Defines trading strategies for daily evaluation, simulation and backtesting.

## B

- [Bollinger mean reversion](bollinger-mean-reversion.md) — Enters below the lower 20-period Bollinger band and exits above the 20-period moving average.
- [Builder Card](builder-card.md) — Configures Builder’s terminal, repository access and authority to create and wire workers.
- [Building Geometry](building-geometry.md) — Turns read-only OpenStudio geometry into selectable 3D surfaces and preserves accepted building shapes.
- [Building HVAC](building-hvac.md) — Checks the packaged DX air loop, its served zone and sizing behavior against simulation results.
- [Building Loads](building-loads.md) — Applies schedules, internal loads, construction inputs and weather to an OpenStudio candidate.
- [Building Modeling](building-modeling.md) — Connects the NRGSIM workspace and Inspector to project-authorized building modeling operations.
- [Building Modeling Verification](building-modeling-verification.md) — Configures which NRGSIM Inspector tests the client runner collects.
- [Building Results](building-results.md) — Compares measured simulation channels on a common timeline and distinguishes missing samples from zeros.
- [Building Simulation](building-simulation.md) — Submits OpenStudio workflows for EnergyPlus simulation and retains native results and input provenance.

## C

- [Card Profiles](card-profiles.md) — Binds Cards to Hermes profiles and manages saved model, reasoning, subagent, skill and tool selections.
- [Card Prompts](card-prompts.md) — Checks that six default Cards load their exact prompts from dedicated Markdown files.
- [Card Python](card-python.md) — Validates and executes an enabled Card recipe within its selected tool grants.
- [Card Scripts](card-scripts.md) — Edits, validates and versions a Card’s Python tool recipe within its grants.
- [Card Skills](card-skills.md) — Creates a starter skill when a saved profile lacks an editable skill.
- [Card Terminals](card-terminals.md) — Opens authenticated Card terminals and keeps Builder’s workspace attachments separate.
- [Card Topology](card-topology.md) — Saves and validates Card positions, connections, messaging reachability and Magnetic membership.
- [CodeGraph](codegraph.md) — Combines authored feature descriptions with CBM dependencies, source locations and coverage signals.
- [Confidence Count](confidence-count.md) — Weights qualified forecast votes and applies thresholds to simulated position sizing and adjustments.
- [Crash Diagnostics](crash-diagnostics.md) — Captures frontend failures and provides a copyable report with route, project and canvas context.
- [Creative Canvas](creative-canvas.md) — Organizes project presentations, reports, Wiki pages, media and charts on a spatial canvas.
- [Credentials](account-credentials.md) — Handles session tokens, internal service credentials and provider keys.

## D

- [Data Anchors](data-anchors.md) — Resolves an Entity by exact identity or unique canonical name and retrieves its neighborhood and evidence.
- [Development Harness](development-harness.md) — Connects the development harness to project tools, MCP services, Joomla and shared appearance settings.
- [Document Retrieval](document-retrieval.md) — Imports project documents and retrieves passages for inspection and citation.
- [Donchian breakout](donchian-breakout.md) — Enters above the prior 20-period high and exits below the prior 10-period low.

## E

- [EMA crossover](ema-crossover.md) — Uses crossings of 12-period and 26-period exponential moving averages to define entries and exits.

## F

- [FrogTrader](frogtrader.md) — Combines daily channel breakouts, volatility-based sizing, trend protection and Confidence Count adjustments.

## H

- [Hermes Plugin](hermes-plugin.md) — Connects Hermes lifecycle hooks, project context, task admission and execution observations.
- [Hermes Profiles](hermes-profiles.md) — Checks the Holographic memory dependency declared by Hermes profiles.
- [Hermes UI Integration](hermes-ui-integration.md) — Connects the signed-in workspace to the Hermes gateway, terminals and authenticated web requests.
- [Hermes Webapp Integration](hermes-webapp-integration.md) — Starts the native Hermes web host with the selected compiled renderer and refreshes changed plugins and idle Bot Chat tool schemas.

## I

- [IDD](idd.md) — Defines the Input Data Dictionary for Card templates, editor fields, model choices and runtime options.

## J

- [Jev Decisions](jev-decisions.md) — Classifies graph relationships, checks decision probabilities and preserves their provenance.

## K

- [KnowGraph](knowgraph.md) — Organizes sourced observations, citations, Entities and relationships in the project research graph.
- [Kronos](kronos.md) — Converts forecast paths into contributions to Confidence Count using measured accuracy by lead time.

## M

- [MACD crossover](macd-crossover.md) — Uses crossings of the MACD line and its signal line with 12, 26 and 9-period settings.
- [Magnetic](magnetic.md) — Defines the default orchestration Card, its prompt and saved runtime settings.
- [Magnetic Membership](magnetic-membership.md) — Determines which Cards can receive assignments through enabled blue connections.
- [Magnetic Tasks](magnetic-tasks.md) — Presents mission inputs, worker assignments, task history and attributed reports from execution records.
- [Main Attachments](main-attachments.md) — Validates images in Main and routes PDFs to document ingestion.
- [Main Chat](main-chat.md) — Presents native conversation history, live replies, agent addressing and navigable references.
- [Market Data](market-data.md) — Retrieves read-only prices, historical bars, provider readiness and SEC filing evidence.
- [MCP Host](mcp-host.md) — Publishes authorized tools and resources with authenticated transport, discovery and dispatch.

## N

- [Native Codex](native-codex.md) — Protects the reserved Codex Card and profile from Builder edits or rewiring.

## O

- [Oracle Deployment](oracle-deployment.md) — Builds application images and checks the packaged gateway and deployment prerequisites.

## P

- [Personal Context](personal-context.md) — Checks that private user context stays outside structured conversation extraction.
- [Portfolio](portfolio.md) — Shows positions, pending orders and exposure and opens saved analysis in the Options editor.
- [Project Knowledge Graph](project-knowledge-graph.md) — Brings project graph views, navigation, selection and evidence inspection together across providers.
- [Projects](projects.md) — Manages owned workspaces, project selection, starter decks, access boundaries and workspace settings.
- [Public Project Operator](public-project-operator.md) — Provides authenticated access to connected agent addresses, scoped research requests and receipts.
- [Python Rails](python-rails.md) — Marks the application packages for deterministic computation, data access and tool execution.

## R

- [Retired Runtime Fields](retired-runtime-fields.md) — Rejects obsolete model and tool selection fields when validating saved Card configuration.
- [RSI mean reversion](rsi-mean-reversion.md) — Evaluates a 14-period RSI strategy with entry below 30 and exit above 55.
- [Run Ledger](run-ledger.md) — Traces runs, assignments, task lineage, completion and artifact references.

## S

- [Saved Cards](saved-cards.md) — Creates, edits and resolves project-owned agent identities, configuration and canvas placement.
- [SMA crossover](sma-crossover.md) — Evaluates crossings of the 20-period and 50-period simple moving averages.

## T

- [TaskGraphs](taskgraphs.md) — Retrieves missions, worker dependencies, attempts and attributed results from Hermes.
- [Team](team.md) — Defines the Team Card, its connections and its identity during Magnetic assignments.
- [Test Infrastructure](test-infrastructure.md) — Configures test discovery, isolation, environments and timeouts for the backend contract suite.
- [ThinkGraph](thinkgraph.md) — Extracts reasoning from completed Main conversations and exposes Entities, relationships and excerpts.
- [Tool Catalog](tool-catalog.md) — Defines available agent operations and validates tool selections against permissions and schemas.
- [Trading](trading.md) — Connects market research, forecasting, strategy testing, portfolio analysis and authorized paper trading.
- [Trading Workbench](trading-workbench.md) — Opens trading analysis and strategy views from links in Main chat.
- [Turtle](turtle.md) — Implements the 20/10 channel breakout strategy with volatility-based sizing and position additions.

## V

- [Voice](voice.md) — Carries microphone input, draft text and attached images into the active conversation.
- [Volume trend](volume-trend.md) — Evaluates on-balance volume crossovers using a 20-period window.

## W

- [Worker Records](worker-records.md) — Stores versioned worker results and exposes source records and provenance to authorized users.
- [WorldSignals](worldsignals.md) — Packages observations with evidence, timestamps and location information, including SEC filing signals.
- [WorldView](worldview.md) — Presents selected data layers, geographic evidence and authorized agent actions on the shared globe.
