BEGIN;

-- Keep historical action values readable and admit the current position vocabulary.
ALTER TABLE ag_catalog.trading_decisions
  DROP CONSTRAINT trading_decisions_action_check,
  ADD CONSTRAINT trading_decisions_action_check CHECK (
    action IN ('WAIT', 'ENTER', 'HOLD', 'REDUCE', 'EXIT', 'PAUSE', 'FAIL_SAFE', 'OPEN', 'ADD', 'CLOSE')
  );

COMMIT;
