/**
 * Entity: Trading
 * Relationship: Authenticates Project-scoped Trading state, fixed-profile forecasts, comparisons, option-chain reads and readiness while Python rails retains domain authority.
 */
import { Router } from 'express';
import { Agent } from 'undici';

import { PythonRailsHttpError, requestPythonRailsJson } from '../services/pythonRailsClient';
import { requireOwnedProject } from './projectAccess';

type Dependencies = {
  requestRails: typeof requestPythonRailsJson;
};

const TRADING_TIMEFRAMES = new Set(['1Min', '5Min', '15Min', '1Hour', '1Day']);
// One explicit evaluation runs a fixed model profile and historical receipt checks.
const forecastTransport = { timeoutMs: 300_000, dispatcher: new Agent({ headersTimeout: 300_000, bodyTimeout: 300_000 }) };

function requiredText(value: unknown, error: string): string {
  const text = String(value || '').trim();
  if (!text) throw new Error(error);
  return text;
}

function inputStatus(error: unknown): number {
  return error instanceof Error
    && (error.message.endsWith('_required') || error.message.endsWith('_invalid'))
    ? 400
    : 502;
}

function optionalText(value: unknown): string | null {
  const text = String(value || '').trim();
  return text || null;
}

function statePath(query: Record<string, unknown>): string {
  const timeframe = optionalText(query.timeframe) || '5Min';
  if (!TRADING_TIMEFRAMES.has(timeframe)) {
    throw new Error('trading_timeframe_invalid');
  }
  const params = new URLSearchParams({
    projectId: requiredText(query.projectId, 'project_id_required'),
    deckId: requiredText(query.deckId, 'deck_id_required'),
    cardId: requiredText(query.cardId, 'card_id_required'),
    timeframe,
  });
  const selectedJobId = optionalText(query.selectedJobId);
  if (selectedJobId) params.set('selectedJobId', selectedJobId);
  return `/trading/state?${params.toString()}`;
}

export function createTradingRouter(deps: Dependencies = {
  requestRails: requestPythonRailsJson,
}) {
  const router = Router();

  router.get('/portfolio/risk-proposals', async (req, res) => {
    try {
      const scope = await requireOwnedProject(req, res, requiredText(req.query.projectId, 'project_id_required'));
      if (!scope) return undefined;
      const query = new URLSearchParams({ projectId: scope.projectId,
        deckId: requiredText(req.query.deckId, 'deck_id_required'), cardId: requiredText(req.query.cardId, 'card_id_required') });
      return res.json(await deps.requestRails('/trading/portfolio/risk-proposals?' + query, { method: 'GET' }));
    } catch (error) {
      return res.status(error instanceof PythonRailsHttpError ? error.status : inputStatus(error))
        .json({ error: error instanceof Error ? error.message : 'portfolio_risk_proposals_failed' });
    }
  });

  router.post('/portfolio/risk', async (req, res) => {
    try {
      const scope = await requireOwnedProject(req, res, requiredText(req.body?.projectId, 'project_id_required'));
      if (!scope) return undefined;
      return res.json(await deps.requestRails('/trading/portfolio/risk', {
        method: 'POST', headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ ...req.body, projectId: scope.projectId }),
      }, forecastTransport));
    } catch (error) {
      return res.status(error instanceof PythonRailsHttpError ? error.status : inputStatus(error))
        .json({ error: error instanceof Error ? error.message : 'portfolio_risk_failed' });
    }
  });

  router.get('/portfolio/plans', async (req, res) => {
    try {
      const scope = await requireOwnedProject(req, res, requiredText(req.query.projectId, 'project_id_required'));
      if (!scope) return undefined;
      const query = new URLSearchParams({ projectId: scope.projectId,
        deckId: requiredText(req.query.deckId, 'deck_id_required'), cardId: requiredText(req.query.cardId, 'card_id_required') });
      const reader = optionalText(req.query.readerCardId);
      if (reader) query.set('readerCardId', reader);
      return res.json(await deps.requestRails('/trading/portfolio/plans?' + query, { method: 'GET' }));
    } catch (error) {
      return res.status(error instanceof PythonRailsHttpError ? error.status : inputStatus(error))
        .json({ error: error instanceof Error ? error.message : 'portfolio_plan_read_failed' });
    }
  });


  router.post(['/paper-orders/opening', '/paper-orders/portfolio'], async (req, res) => {
    try {
      const scope = await requireOwnedProject(req,res,requiredText(req.body?.projectId,'project_id_required'));
      if (!scope) return undefined;
      return res.json(await deps.requestRails(`/trading${req.path}`, {
        method:'POST',headers:{'Content-Type':'application/json',
          'X-LiquidAIty-Internal-MCP-Secret': String(process.env.LIQUIDAITY_INTERNAL_MCP_SECRET || '').trim()},
        body:JSON.stringify({...req.body,projectId:scope.projectId}),
      },forecastTransport));
    } catch(error) {
      return res.status(error instanceof PythonRailsHttpError ? error.status : inputStatus(error))
        .json({error:error instanceof Error ? error.message : 'paper_opening_order_failed'});
    }
  });

  router.get(['/paper-orders/opening/:requestId', '/paper-orders/portfolio/:planId/:revision'], async (req,res) => {
    try {
      const scope = await requireOwnedProject(req,res,requiredText(req.query.projectId,'project_id_required'));
      if (!scope) return undefined;
      const query = new URLSearchParams({projectId:scope.projectId,deckId:requiredText(req.query.deckId,'deck_id_required'),
        cardId:requiredText(req.query.cardId,'card_id_required')});
      const path = req.params.requestId ? `/paper-orders/opening/${encodeURIComponent(req.params.requestId)}`
        : `/paper-orders/portfolio/${encodeURIComponent(req.params.planId)}/${encodeURIComponent(req.params.revision)}`;
      return res.json(await deps.requestRails(`/trading${path}?${query}`,{method:'GET',headers:{
        'X-LiquidAIty-Internal-MCP-Secret': String(process.env.LIQUIDAITY_INTERNAL_MCP_SECRET || '').trim()}},forecastTransport));
    } catch(error) {
      return res.status(error instanceof PythonRailsHttpError ? error.status : inputStatus(error))
        .json({error:error instanceof Error ? error.message : 'paper_opening_read_failed'});
    }
  });

  router.get('/forecast/models', async (req, res) => {
    try {
      const projectId = requiredText(req.query.projectId, 'project_id_required');
      if (!await requireOwnedProject(req, res, projectId)) return undefined;
      const params = new URLSearchParams({ projectId, deckId: requiredText(req.query.deckId, 'deck_id_required'),
        cardId: requiredText(req.query.cardId, 'card_id_required') });
      return res.json(await deps.requestRails('/trading/forecast/models?' + params, { method: 'GET' }));
    } catch (error) {
      return res.status(error instanceof PythonRailsHttpError ? error.status : inputStatus(error))
        .json({ error: error instanceof Error ? error.message : 'forecast_catalog_failed' });
    }
  });

  router.post('/forecast', async (req, res) => {
    try {
      const projectId = requiredText(req.body?.projectId, 'project_id_required');
      if (!await requireOwnedProject(req, res, projectId)) return undefined;
      return res.json(await deps.requestRails('/trading/forecast', {
        method: 'POST', headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ ...req.body, projectId }),
      }, forecastTransport));
    } catch (error) {
      return res.status(error instanceof PythonRailsHttpError ? error.status : inputStatus(error))
        .json({ ok: false, error: error instanceof Error ? error.message : 'trading_forecast_failed' });
    }
  });

  router.post('/forecast/workbench-runs', async (req, res) => {
    try {
      const reference = requiredText(req.body?.projectId, 'project_id_required');
      const scope = await requireOwnedProject(req,res,reference);
      if (!scope) return undefined;
      return res.json(await deps.requestRails('/trading/forecast/workbench-runs',{
        method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({...req.body,...scope}),
      }));
    } catch(error) {
      return res.status(error instanceof PythonRailsHttpError ? error.status : inputStatus(error))
        .json({error:error instanceof Error ? error.message : 'workbench_run_create_failed'});
    }
  });

  router.get('/forecast/workbench-runs/:runId', async (req,res) => {
    try {
      const reference = requiredText(req.query.projectId, 'project_id_required');
      const scope = await requireOwnedProject(req,res,reference);
      if (!scope) return undefined;
      const params = new URLSearchParams({projectId:scope.projectId,deckId:requiredText(req.query.deckId,'deck_id_required'),
        cardId:requiredText(req.query.cardId,'card_id_required')});
      if (req.query.summary === 'true') params.set('summary', 'true');
      return res.json(await deps.requestRails('/trading/forecast/workbench-runs/'+encodeURIComponent(req.params.runId)+'?'+params,{method:'GET'}));
    } catch(error) {
      return res.status(error instanceof PythonRailsHttpError ? error.status : inputStatus(error))
        .json({error:error instanceof Error ? error.message : 'workbench_run_read_failed'});
    }
  });

  router.post('/forecast/current-count', async (req, res) => {
    try {
      const reference = requiredText(req.body?.projectId, 'project_id_required');
      const scope = await requireOwnedProject(req,res,reference);
      if (!scope) return undefined;
      return res.json(await deps.requestRails('/trading/forecast/current-count',{
        method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({...req.body,projectId:scope.projectId}),
      }));
    } catch(error) {
      return res.status(error instanceof PythonRailsHttpError ? error.status : inputStatus(error))
        .json({error:error instanceof Error ? error.message : 'current_count_read_failed'});
    }
  });

  router.post('/forecast/workbench-runs/:runId/count', async (req, res) => {
    try {
      const projectId = requiredText(req.body?.projectId, 'project_id_required');
      const scope = await requireOwnedProject(req, res, projectId);
      if (!scope) return undefined;
      return res.json(await deps.requestRails('/trading/forecast/workbench-runs/'+encodeURIComponent(req.params.runId)+'/count', {
        method:'POST', headers:{'Content-Type':'application/json'}, body:JSON.stringify({...req.body,projectId:scope.projectId}),
      }));
    } catch (error) {
      return res.status(error instanceof PythonRailsHttpError ? error.status : inputStatus(error))
        .json({error:error instanceof Error ? error.message : 'count_preview_failed'});
    }
  });

  router.post('/forecast/bot-backtest', async (req, res) => {
    try {
      const projectId = requiredText(req.body?.projectId,'project_id_required');
      if (!await requireOwnedProject(req,res,projectId)) return undefined;
      return res.json(await deps.requestRails('/trading/forecast/bot-backtest',{
        method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({...req.body,projectId}),
      },forecastTransport));
    } catch(error) {
      return res.status(error instanceof PythonRailsHttpError ? error.status : inputStatus(error))
        .json({error:error instanceof Error ? error.message : 'bot_backtest_failed'});
    }
  });

  router.post('/forecasts/compare', async (req, res) => {
    try {
      const projectId = requiredText(req.body?.projectId, 'project_id_required');
      if (!await requireOwnedProject(req, res, projectId)) return undefined;
      const body = { projectId,
        deckId: requiredText(req.body?.deckId, 'deck_id_required'),
        cardId: requiredText(req.body?.cardId, 'card_id_required'),
        forecastId: requiredText(req.body?.forecastId, 'forecast_id_required'),
      };
      return res.json(await deps.requestRails('/trading/forecasts/compare', {
        method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body),
      }));
    } catch (error) {
      return res.status(error instanceof PythonRailsHttpError ? error.status : inputStatus(error))
        .json({ ok: false, error: error instanceof Error ? error.message : 'trading_forecast_compare_failed' });
    }
  });

  router.get('/forecasts', async (req, res) => {
    try {
      const projectId = requiredText(req.query.projectId, 'project_id_required');
      if (!await requireOwnedProject(req, res, projectId)) return undefined;
      const params = new URLSearchParams({ projectId,
        deckId: requiredText(req.query.deckId, 'deck_id_required'),
        cardId: requiredText(req.query.cardId, 'card_id_required'),
      });
      if (req.query.forecastId) params.set('forecastId', String(req.query.forecastId));
      for (const key of ['neutralReturnPercent', 'directionSharePercent', 'kind', 'limit', 'offset', 'symbol', 'timeframe'] as const) {
        if (req.query[key] != null) params.set(key, String(req.query[key]));
      }
      if (req.query.compare === 'true') params.set('compare', 'true');
      return res.json(await deps.requestRails('/trading/forecasts?' + params, { method: 'GET' }));
    } catch (error) {
      return res.status(error instanceof PythonRailsHttpError ? error.status : inputStatus(error))
        .json({ ok: false, error: error instanceof Error ? error.message : 'trading_forecast_read_failed' });
    }
  });

  router.get('/forecast/history', async (req, res) => {
    try {
      const projectId = requiredText(req.query.projectId, 'project_id_required');
      if (!await requireOwnedProject(req, res, projectId)) return undefined;
      const params = new URLSearchParams({ projectId,
        deckId: requiredText(req.query.deckId, 'deck_id_required'),
        cardId: requiredText(req.query.cardId, 'card_id_required'),
        symbol: requiredText(req.query.symbol, 'symbol_required'),
        timeframe: requiredText(req.query.timeframe, 'timeframe_required'),
      });
      if (req.query.end) params.set('end', String(req.query.end));
      if (req.query.context === 'true') params.set('context', 'true');
      for (const key of ['currentWindow', 'higherWindow', 'profileWindow'] as const) {
        if (req.query[key] != null) params.set(key, String(req.query[key]));
      }
      if (req.query.forecastId) params.set('forecastId', String(req.query.forecastId));
      return res.json(await deps.requestRails('/trading/forecast/history?' + params, { method: 'GET' }));
    } catch (error) {
      return res.status(error instanceof PythonRailsHttpError ? error.status : inputStatus(error))
        .json({ ok: false, error: error instanceof Error ? error.message : 'forecast_history_failed' });
    }
  });

  router.get('/forecast/market-evidence', async (req,res) => {
    try {
      const projectId = requiredText(req.query.projectId,'project_id_required');
      if (!await requireOwnedProject(req,res,projectId)) return undefined;
      const params = new URLSearchParams({projectId});
      for (const field of ['deckId','cardId','symbol','timeframe','end'] as const) {
        params.set(field,requiredText(req.query[field],field+'_required'));
      }
      for (const field of ['options','tape'] as const) {
        if (req.query[field]==='true') params.set(field,'true');
      }
      return res.json(await deps.requestRails('/trading/forecast/market-evidence?'+params,{method:'GET'},forecastTransport));
    } catch (error) {
      return res.status(error instanceof PythonRailsHttpError ? error.status : inputStatus(error))
        .json({error:error instanceof Error ? error.message : 'chart_market_evidence_failed'});
    }
  });

  router.post(['/options/scenarios', '/options/review'], async (req, res) => {
    try {
      const projectId = requiredText(req.body?.projectId, 'project_id_required');
      if (!await requireOwnedProject(req, res, projectId)) return undefined;
      const path = req.path === '/options/review' ? '/trading/options/review' : '/trading/options/scenarios';
      return res.json(await deps.requestRails(path, {
        method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ ...req.body, projectId }),
      }));
    } catch (error) {
      return res.status(error instanceof PythonRailsHttpError ? error.status : inputStatus(error))
        .json({ error: error instanceof Error ? error.message : 'options_scenarios_failed' });
    }
  });

  router.get(['/options/chain', '/options/ideas'], async (req, res) => {
    try {
      const projectId = requiredText(req.query.projectId, 'project_id_required');
      if (!await requireOwnedProject(req, res, projectId)) return undefined;
      const params = new URLSearchParams({ projectId,
        deckId: requiredText(req.query.deckId, 'deck_id_required'),
        cardId: requiredText(req.query.cardId, 'card_id_required'),
        symbol: requiredText(req.query.symbol, 'symbol_required'),
      });
      const expiry = optionalText(req.query.expiry);
      if (req.path === '/options/chain' && expiry) params.set('expiry', expiry);
      const path = req.path === '/options/ideas' ? '/trading/options/ideas' : '/trading/options/chain';
      return res.json(await deps.requestRails(path + '?' + params, { method: 'GET' }));
    } catch (error) {
      return res.status(error instanceof PythonRailsHttpError ? error.status : inputStatus(error))
        .json({ error: error instanceof Error ? error.message : 'options_read_failed' });
    }
  });

  router.get('/readiness', async (_req, res) => {
    try {
      return res.json(await deps.requestRails('/trading/readiness', { method: 'GET' }));
    } catch (error) {
      return res.status(502).json({
        ok: false,
        error: error instanceof Error ? error.message : 'trading_readiness_failed',
      });
    }
  });

  router.get('/state', async (req, res) => {
    try {
      const projectId = requiredText(req.query.projectId, 'project_id_required');
      if (!await requireOwnedProject(req, res, projectId)) return undefined;
      return res.json(await deps.requestRails(statePath(req.query), {
        method: 'GET',
      }));
    } catch (error) {
      return res.status(inputStatus(error)).json({
        ok: false,
        error: error instanceof Error ? error.message : 'trading_state_failed',
      });
    }
  });

  return router;
}

export default createTradingRouter();
