# Application Startup

Loads configuration, initializes services, mounts routes and exposes readiness and shutdown controls.

## Source

- [`apps/backend/src/config/env.ts`](../../apps/backend/src/config/env.ts)

  Loads the backend's one workspace-owned environment file and validates mandatory configuration without depending on the process working directory.

- [`apps/backend/src/main.ts`](../../apps/backend/src/main.ts)

  Boots the loopback backend, applies request boundaries, waits for required migrations, mounts the API, and closes supervised connections during shutdown.

- [`apps/backend/src/routes/health.routes.ts`](../../apps/backend/src/routes/health.routes.ts)

  Exposes the backend liveness endpoint consumed by dependent-service startup before the remaining application services launch.

## Associated tests

- [`apps/backend/src/config/env.spec.ts`](../../apps/backend/src/config/env.spec.ts)
- [`apps/backend/src/services/requestPayloadLimits.spec.ts`](../../apps/backend/src/services/requestPayloadLimits.spec.ts)
- [`apps/backend/src/services/workingDirectories.spec.ts`](../../apps/backend/src/services/workingDirectories.spec.ts)

## Additional implementation files

- [`apps/backend/src/routes/index.ts`](../../apps/backend/src/routes/index.ts)
- [`apps/backend/src/services/requestPayloadLimits.ts`](../../apps/backend/src/services/requestPayloadLimits.ts)
- [`apps/backend/src/services/workingDirectories.ts`](../../apps/backend/src/services/workingDirectories.ts)
- [`apps/python-models/app/main.py`](../../apps/python-models/app/main.py)
- [`client/src/main.tsx`](../../client/src/main.tsx)
- [`client/vite.config.ts`](../../client/vite.config.ts)
- [`scripts/start-dependent-services.ps1`](../../scripts/start-dependent-services.ps1)
- [`scripts/start-dev-services.ps1`](../../scripts/start-dev-services.ps1)

## Related Entities

- [WorldView](worldview.md) shares [`main.py`](../../apps/python-models/app/main.py).
- [Application Shell](application-shell.md) shares [`main.tsx`](../../client/src/main.tsx).
- [CodeGraph](codegraph.md) shares [`main.py`](../../apps/python-models/app/main.py).
- [Credentials](account-credentials.md) shares [`env.ts`](../../apps/backend/src/config/env.ts).
