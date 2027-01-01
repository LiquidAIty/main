/**
 * Entity: Trading
 * Relationship: Authenticates Project-scoped Trading, chart indicators, forecasts and market reads while Python rails retains domain authority.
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
      if (error instanceof PythonRailsHttpError) {
        const detail = error.responseDetail;
        if (detail && typeof detail === 'object' && 'status' in detail && detail.status === 'ERROR') {
          return res.status(error.status).json(detail);
        }
      }
      return res.status(error instanceof PythonRailsHttpError ? error.status : inputStatus(error))
        .json({ error: error instanceof Error ? error.message : 'portfolio_risk_failed' });
    }
  });

  router.post('/paper-orders/executions/close', async (req, res) => {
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
        .json({error:error instanceof Error ? error.message : 'paper_execution_update_failed'});
    }
  });

  router.get(['/paper-orders/opening/:requestId', '/paper-orders/executions/:executionId'], async (req,res) => {
    try {
      const scope = await requireOwnedProject(req,res,requiredText(req.query.projectId,'project_id_required'));
      if (!scope) return undefined;
      const query = new URLSearchParams({projectId:scope.projectId,deckId:requiredText(req.query.deckId,'deck_id_required'),
        cardId:requiredText(req.query.cardId,'card_id_required')});
      const path = req.params.executionId ? `/paper-orders/executions/${encodeURIComponent(req.params.executionId)}`
        : `/paper-orders/opening/${encodeURIComponent(req.params.requestId)}`;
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
      if (req.query.audit === 'true') params.set('audit', 'true');
      return res.json(await deps.requestRails('/trading/forecast/models?' + params, { method: 'GET' }));
    } catch (error) {
      return res.status(error instanceof PythonRailsHttpError ? error.status : inputStatus(error))
        .json({ error: error instanceof Error ? error.message : 'forecast_catalog_failed' });
    }
  });

  router.post(['/forecast', '/stock-picker'], async (req, res) => {
    try {
      const projectId = requiredText(req.body?.projectId, 'project_id_required');
      if (!await requireOwnedProject(req, res, projectId)) return undefined;
      return res.json(await deps.requestRails(`/trading${req.path}`, {
        method: 'POST', headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ ...req.body, projectId }),
      }, forecastTransport));
    } catch (error) {
      return res.status(error instanceof PythonRailsHttpError ? error.status : inputStatus(error))
        .json({ ok: false, error: error instanceof Error ? error.message : 'trading_forecast_failed' });
    }
  });

  router.get('/forecast/backtests', async (req, res) => {
    try {
      const projectId = requiredText(req.query.projectId, 'project_id_required');
      const scope = await requireOwnedProject(req, res, projectId);
      if (!scope) return undefined;
      const params = new URLSearchParams({ projectId: scope.projectId,
        deckId: requiredText(req.query.deckId,'deck_id_required'), cardId: requiredText(req.query.cardId,'card_id_required') });
      for (const key of ['runId', 'start', 'end', 'results', 'replayDate', 'botsOnly', 'marketSymbol']) {
        const value = optionalText(req.query[key]);
        if (value) params.set(key, value);
      }
      return res.json(await deps.requestRails(`/trading/forecast/backtests?${params}`, { method: 'GET' }));
    } catch (error) {
      return res.status(error instanceof PythonRailsHttpError ? error.status : inputStatus(error))
        .json({ error: error instanceof Error ? error.message : 'saved_backtests_read_failed' });
    }
  });

  router.get('/strategy-definitions', async (req, res) => {
    try {
      const projectId = requiredText(req.query.projectId, 'project_id_required');
      const scope = await requireOwnedProject(req, res, projectId);
      if (!scope) return undefined;
      const params = new URLSearchParams({ projectId: scope.projectId });
      const deckId = optionalText(req.query.deckId);
      if (deckId) params.set('deckId', deckId);
      return res.json(await deps.requestRails(`/trading/strategy-definitions?${params}`, { method: 'GET' }));
    } catch (error) {
      return res.status(error instanceof PythonRailsHttpError ? error.status : inputStatus(error))
        .json({ error: error instanceof Error ? error.message : 'strategy_definitions_read_failed' });
    }
  });

  router.post('/strategy-definitions', async (req, res) => {
    try {
      const projectId = requiredText(req.body?.projectId, 'project_id_required');
      const scope = await requireOwnedProject(req, res, projectId);
      if (!scope) return undefined;
      return res.json(await deps.requestRails('/trading/strategy-definitions', {
        method: 'POST', headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ projectId: scope.projectId, deckId: requiredText(req.body?.deckId, 'deck_id_required'),
          name: req.body?.name, rules: req.body?.rules }),
      }));
    } catch (error) {
      return res.status(error instanceof PythonRailsHttpError ? error.status : inputStatus(error))
        .json({ error: error instanceof Error ? error.message : 'strategy_definition_save_failed' });
    }
  });

  router.post('/forecast/optimization', async (req, res) => {
    try {
      const projectId = requiredText(req.body?.projectId, 'project_id_required');
      const scope = await requireOwnedProject(req, res, projectId);
      if (!scope) return undefined;
      return res.json(await deps.requestRails('/trading/forecast/optimization', {
        method: 'POST', headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ ...req.body, ...scope }),
      }));
    } catch (error) {
      return res.status(error instanceof PythonRailsHttpError ? error.status : inputStatus(error))
        .json({ error: error instanceof Error ? error.message : 'optimization_read_failed' });
    }
  });

  router.post('/forecast/workbench-runs', async (req, res) => {
    try {
      const reference = requiredText(req.body?.projectId, 'project_id_required');
      const scope = await requireOwnedProject(req,res,reference);
      if (!scope) return undefined;
      return res.json(await deps.requestRails('/trading/forecast/workbench-runs',{
        method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({...req.body,...scope}),
      },forecastTransport));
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

  router.get('/analyst-evidence', async (req, res) => {
    try {
      const projectId = requiredText(req.query.projectId, 'project_id_required');
      const scope = await requireOwnedProject(req, res, projectId);
      if (!scope) return;
      const params = new URLSearchParams({ projectId: scope.projectId });
      for (const field of ['deckId', 'cardId', 'section', 'query', 'marketSlug', 'marketScope', 'subject']) {
        const value = req.query[field];
        if (typeof value === 'string') params.set(field, value);
      }
      const section = params.get('section');
      return res.json(await deps.requestRails('/trading/analyst-evidence?' + params, { method: 'GET' }, {
        timeoutMs: section === 'sentiment' || section === 'instruments' ? 90000 : 30000,
      }));
    } catch (error) {
      return res.status(error instanceof PythonRailsHttpError ? error.status : inputStatus(error))
        .json({ error: error instanceof Error ? error.message : 'analyst_evidence_unavailable' });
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

  router.post('/forecast/indicators', async (req, res) => {
    try {
      const projectId = requiredText(req.body?.projectId, 'project_id_required');
      const scope = await requireOwnedProject(req, res, projectId);
      if (!scope) return undefined;
      const { deckId, cardId, history, lines, heikinAshi, paths } = req.body;
      return res.json(await deps.requestRails('/trading/forecast/indicators', {
        method: 'POST', headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ projectId: scope.projectId, deckId, cardId, history, lines, heikinAshi, paths }),
      }));
    } catch (error) {
      return res.status(error instanceof PythonRailsHttpError ? error.status : inputStatus(error))
        .json({ error: 'Chart indicator readings unavailable' });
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
      if (req.query.saved === 'true') params.set('saved', 'true');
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

  router.post('/options/scenarios', async (req, res) => {
    try {
      const projectId = requiredText(req.body?.projectId, 'project_id_required');
      if (!await requireOwnedProject(req, res, projectId)) return undefined;
      const path = '/trading/options/scenarios';
      return res.json(await deps.requestRails(path, {
        method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ ...req.body, projectId }),
      }));
    } catch (error) {
      return res.status(error instanceof PythonRailsHttpError ? error.status : inputStatus(error))
        .json({ error: error instanceof Error ? error.message : 'options_scenarios_failed' });
    }
  });

  router.get('/tickers', async (req, res) => {
    try {
      const projectId = requiredText(req.query.projectId, 'project_id_required');
      if (!await requireOwnedProject(req, res, projectId)) return undefined;
      const params = new URLSearchParams({projectId,deckId:requiredText(req.query.deckId,'deck_id_required'),
        cardId:requiredText(req.query.cardId,'card_id_required')});
      const symbol=optionalText(req.query.symbol);
      if (symbol) params.set('symbol',symbol);
      return res.json(await deps.requestRails('/trading/tickers?'+params,{method:'GET'}));
    } catch (error) {
      return res.status(error instanceof PythonRailsHttpError ? error.status : inputStatus(error))
        .json({error:error instanceof Error ? error.message : 'ticker_read_failed'});
    }
  });

  router.get('/automation', async (req, res) => {
    try {
      const projectId = requiredText(req.query.projectId, 'project_id_required');
      if (!await requireOwnedProject(req, res, projectId)) return undefined;
      const params = new URLSearchParams({ projectId, deckId: requiredText(req.query.deckId, 'deck_id_required'),
        cardId: requiredText(req.query.cardId, 'card_id_required') });
      const assignmentId = optionalText(req.query.assignmentId);
      if (assignmentId) params.set('assignmentId', assignmentId);
      return res.json(await deps.requestRails('/trading/automation?' + params, { method: 'GET' }));
    } catch (error) {
      return res.status(error instanceof PythonRailsHttpError ? error.status : inputStatus(error))
        .json({ error: error instanceof Error ? error.message : 'automation_read_failed' });
    }
  });

  router.post('/automation', async (req, res) => {
    try {
      const projectId = requiredText(req.body?.projectId, 'project_id_required');
      if (!await requireOwnedProject(req, res, projectId)) return undefined;
      if (typeof req.body?.running !== 'boolean') throw new Error('running_invalid');
      const assignmentIds: unknown = req.body.assignmentIds;
      if (assignmentIds !== undefined && (!Array.isArray(assignmentIds) || assignmentIds.length < 1 ||
          assignmentIds.length > 250 || assignmentIds.some(id => typeof id !== 'string'))) {
        return res.status(400).json({error: 'Choose between 1 and 250 assignments.'});
      }
      return res.json(await deps.requestRails('/trading/automation', {
        method: 'POST', headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ projectId, deckId: requiredText(req.body?.deckId, 'deck_id_required'),
          cardId: requiredText(req.body?.cardId, 'card_id_required'), running: req.body.running, assignmentIds }),
      }, { timeoutMs: 300_000 }));
    } catch (error) {
      return res.status(error instanceof PythonRailsHttpError ? error.status : inputStatus(error))
        .json({ error: error instanceof Error ? error.message : 'automation_change_failed' });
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
      if(req.path==='/options/chain')for(const key of ['saleTarget','maxRisk','wingWidth','longExpiry','fees']){
        if(typeof req.query[key]==='string')params.set(key,req.query[key] as string);
      }
      const forecastId = optionalText(req.query.forecastId);
      if (req.path === '/options/chain' && forecastId) params.set('forecastId', forecastId);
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
