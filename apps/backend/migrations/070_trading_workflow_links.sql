-- Connect new, broker-backed stage records while leaving all existing research and broker rows intact.
BEGIN;

ALTER TABLE ag_catalog.trading_forecasts
  ADD CONSTRAINT trading_forecasts_scope_id UNIQUE(project_id, deck_id, forecast_id);

ALTER TABLE ag_catalog.trading_proposals
  ADD COLUMN workflow_id UUID,
  ADD COLUMN work_stage TEXT,
  ADD COLUMN analyst_forecast_id UUID,
  ADD COLUMN opportunity_id UUID,
  ADD COLUMN opportunity_symbol TEXT,
  ADD COLUMN designer_contribution_id UUID,
  ADD CONSTRAINT trading_proposals_workflow_id UNIQUE(project_id, deck_id, workflow_id, proposal_id),
  ADD CONSTRAINT trading_proposals_analyst_book FOREIGN KEY(project_id, deck_id, analyst_forecast_id)
    REFERENCES ag_catalog.trading_forecasts(project_id, deck_id, forecast_id),
  ADD CONSTRAINT trading_proposals_designer_contribution FOREIGN KEY(project_id, deck_id, workflow_id, designer_contribution_id)
    REFERENCES ag_catalog.trading_proposals(project_id, deck_id, workflow_id, proposal_id),
  ADD CONSTRAINT trading_proposals_work_stage CHECK (
    (workflow_id IS NULL AND work_stage IS NULL AND analyst_forecast_id IS NULL AND opportunity_id IS NULL
      AND opportunity_symbol IS NULL AND designer_contribution_id IS NULL)
    OR (workflow_id IS NOT NULL AND work_stage IN ('designer', 'hedger') AND work_stage IS NOT NULL
      AND analyst_forecast_id IS NOT NULL AND opportunity_id IS NOT NULL
      AND NULLIF(opportunity_symbol, '') IS NOT NULL AND inversion_type = 'original'
      AND (designer_contribution_id IS NOT NULL) = (work_stage = 'hedger'))
  );
CREATE INDEX trading_proposals_opportunity_workflow
  ON ag_catalog.trading_proposals(project_id, deck_id, opportunity_id, created_at DESC)
  WHERE workflow_id IS NOT NULL;

ALTER TABLE ag_catalog.trading_assessments
  ADD COLUMN workflow_id UUID,
  ADD COLUMN designer_contribution_id UUID,
  ADD COLUMN hedger_contribution_id UUID,
  ADD COLUMN selected_contribution_id UUID,
  ADD COLUMN selected_quantity NUMERIC(18,6),
  ADD COLUMN allocation_usd NUMERIC(18,2),
  ADD COLUMN risk_budget_usd NUMERIC(18,2),
  ADD COLUMN count_cutoff TIMESTAMPTZ,
  ADD COLUMN signed_count INTEGER,
  ADD COLUMN count_snapshot JSONB CHECK (count_snapshot IS NULL OR jsonb_typeof(count_snapshot) = 'object'),
  ADD CONSTRAINT trading_assessments_count_origin CHECK (
    (count_snapshot IS NOT NULL OR (count_cutoff IS NULL AND signed_count IS NULL))
    AND (signed_count IS NULL OR count_cutoff IS NOT NULL)),
  ADD CONSTRAINT trading_assessments_workflow_id UNIQUE(project_id, deck_id, workflow_id, assessment_id),
  ADD CONSTRAINT trading_assessments_designer_contribution FOREIGN KEY(project_id, deck_id, workflow_id, designer_contribution_id)
    REFERENCES ag_catalog.trading_proposals(project_id, deck_id, workflow_id, proposal_id),
  ADD CONSTRAINT trading_assessments_hedger_contribution FOREIGN KEY(project_id, deck_id, workflow_id, hedger_contribution_id)
    REFERENCES ag_catalog.trading_proposals(project_id, deck_id, workflow_id, proposal_id),
  ADD CONSTRAINT trading_assessments_selected_contribution FOREIGN KEY(project_id, deck_id, workflow_id, selected_contribution_id)
    REFERENCES ag_catalog.trading_proposals(project_id, deck_id, workflow_id, proposal_id),
  ADD CONSTRAINT trading_assessments_work_stage CHECK (
    (workflow_id IS NULL AND designer_contribution_id IS NULL AND hedger_contribution_id IS NULL
      AND selected_contribution_id IS NULL AND selected_quantity IS NULL AND allocation_usd IS NULL AND risk_budget_usd IS NULL)
    OR (workflow_id IS NOT NULL AND kind = 'quant_comparison' AND designer_contribution_id IS NOT NULL
      AND hedger_contribution_id IS NOT NULL AND designer_contribution_id <> hedger_contribution_id
      AND selected_contribution_id IS NOT NULL AND selected_contribution_id IN (designer_contribution_id, hedger_contribution_id)
      AND selected_quantity IS NOT NULL AND selected_quantity > 0 AND allocation_usd IS NOT NULL AND allocation_usd > 0
      AND risk_budget_usd IS NOT NULL AND risk_budget_usd > 0)
  );

ALTER TABLE ag_catalog.trading_lifecycle_runs
  ADD COLUMN workflow_id UUID,
  ADD COLUMN quant_evaluation_id UUID,
  ADD COLUMN broker_order_id UUID,
  ADD COLUMN broker_submitted_at TIMESTAMPTZ,
  ADD COLUMN broker_instrument TEXT,
  ADD COLUMN broker_side TEXT,
  ADD COLUMN broker_quantity NUMERIC(18,6),
  ADD COLUMN broker_limit_price NUMERIC(18,4),
  ADD CONSTRAINT trading_lifecycle_quant_evaluation FOREIGN KEY(project_id, deck_id, workflow_id, quant_evaluation_id)
    REFERENCES ag_catalog.trading_assessments(project_id, deck_id, workflow_id, assessment_id),
  ADD CONSTRAINT trading_lifecycle_workflow_entry CHECK (
    (workflow_id IS NULL AND quant_evaluation_id IS NULL AND broker_order_id IS NULL AND broker_submitted_at IS NULL
      AND broker_instrument IS NULL AND broker_side IS NULL AND broker_quantity IS NULL AND broker_limit_price IS NULL)
    OR (workflow_id IS NOT NULL AND mode = 'broker_paper' AND quant_evaluation_id IS NOT NULL
      AND broker_order_id IS NOT NULL AND source_execution->>'entryOrderId' = broker_order_id::text
      AND broker_submitted_at IS NOT NULL AND NULLIF(broker_instrument, '') IS NOT NULL
      AND broker_side IN ('buy','sell') AND broker_side IS NOT NULL
      AND broker_quantity IS NOT NULL AND broker_quantity > 0 AND broker_limit_price IS NOT NULL AND broker_limit_price <> 0)
  );
CREATE UNIQUE INDEX trading_lifecycle_exact_broker_order
  ON ag_catalog.trading_lifecycle_runs(project_id, deck_id, broker_order_id) WHERE broker_order_id IS NOT NULL;
CREATE UNIQUE INDEX trading_lifecycle_exact_quant_order
  ON ag_catalog.trading_lifecycle_runs(project_id, deck_id, workflow_id, quant_evaluation_id) WHERE workflow_id IS NOT NULL;

COMMIT;
