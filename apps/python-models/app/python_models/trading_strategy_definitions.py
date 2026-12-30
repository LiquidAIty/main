"""Saved Project strategy definitions for rule-composite swing bots."""

# Entity: Automated Trading Bots
# Relationship: Stores validated StrategyRules definitions per Project and resolves them as named bots for the registry, backtests and the native signal lane.

import re

from psycopg.rows import dict_row
from psycopg.types.json import Jsonb

from app.application_tool_error import ApplicationToolError
from app.python_models.indicator_bot_rules import (
    INDICATORS,
    TEMPLATES,
    StrategyRules,
    archived_daily_strategy,
)
from app.python_models.postgres import connect_postgres

SAVED_BOT_PREFIX = 'custom_'
_NAME_LIMIT = 80
_RULES_DDL = """CREATE TABLE IF NOT EXISTS ag_catalog.trading_strategy_definitions (
    project_id uuid NOT NULL,
    deck_id text NOT NULL,
    bot_id text NOT NULL,
    name text NOT NULL,
    rules jsonb NOT NULL,
    created_by text,
    created_at timestamptz NOT NULL DEFAULT now(),
    updated_at timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (project_id, deck_id, bot_id))"""


def _supported_indicators():
    from app.python_models.daily_strategy_rules import DAILY_RULES
    from app.python_models.indicator_bot_rules import discover_indicators
    return set(INDICATORS) | set(DAILY_RULES) | set(discover_indicators())


def strategy_bot_id(name):
    """Return the stable saved-bot identifier for one strategy name."""
    collapsed = ' '.join(str(name or '').split())
    if not collapsed or len(collapsed) > _NAME_LIMIT:
        raise ApplicationToolError('strategy_name_invalid')
    slug = re.sub(r'[^a-z0-9]+', '_', collapsed.lower()).strip('_')[:40]
    if len(slug) < 2:
        raise ApplicationToolError('strategy_name_needs_letters_or_digits')
    return SAVED_BOT_PREFIX + slug


def validate_strategy_rules(rules):
    """Validate and return a StrategyRules payload safe for the daily rule engine."""
    try:
        payload = StrategyRules.model_validate(rules).model_dump(mode='json')
    except Exception:
        raise ApplicationToolError('strategy_rules_invalid') from None
    if not payload['entry']['rules']:
        raise ApplicationToolError('strategy_rules_require_entry_rule')
    if payload['short']['rules']:
        raise ApplicationToolError('strategy_rules_short_unsupported')
    supported = _supported_indicators()
    checked = [*payload['entry']['rules'], *payload['exit']['rules'], *payload['indicators']]
    if any(rule['indicator'] not in supported for rule in checked):
        raise ApplicationToolError('strategy_rules_indicator_unknown')
    return payload


def template_entry(row):
    return {
        'botId': row['bot_id'],
        'name': row['name'],
        'implementation': 'PineWASM daily indicator strategy',
        'symbols': 'One US stock/ETF.',
        'rules': 'Saved Project strategy rules. Entry and exit groups evaluate on completed daily bars.',
        'template': row['rules'],
        'saved': True,
        'savedAt': row['updated_at'].isoformat() if row.get('updated_at') else None,
    }


def public_definition(row):
    return {
        'botId': row['bot_id'], 'name': row['name'], 'rules': row['rules'],
        'createdBy': row.get('created_by'),
        'createdAt': row['created_at'].isoformat() if row.get('created_at') else None,
        'updatedAt': row['updated_at'].isoformat() if row.get('updated_at') else None,
    }


def save_strategy_definition(project, deck, name, rules, *, created_by=None):
    """Create or update one named Project strategy definition and return it."""
    bot_id = strategy_bot_id(name)
    if bot_id in TEMPLATES:
        raise ApplicationToolError('strategy_id_conflicts_with_registered_bot')
    payload = validate_strategy_rules(rules)
    if archived_daily_strategy(bot_id, payload):
        raise ApplicationToolError('backtest_strategy_archived')
    title = ' '.join(str(name).split())
    with connect_postgres() as connection, connection.cursor(row_factory=dict_row) as cursor:
        cursor.execute(_RULES_DDL)
        cursor.execute(
            """INSERT INTO ag_catalog.trading_strategy_definitions
                   (project_id, deck_id, bot_id, name, rules, created_by)
               VALUES (%s, %s, %s, %s, %s, %s)
               ON CONFLICT (project_id, deck_id, bot_id) DO UPDATE
               SET name=EXCLUDED.name, rules=EXCLUDED.rules, created_by=EXCLUDED.created_by,
                   updated_at=now()
               RETURNING bot_id, name, rules, created_by, created_at, updated_at""",
            (project, deck, bot_id, title, Jsonb(payload), created_by),
        )
        return public_definition(cursor.fetchone())


_UUID = re.compile(r'^[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}$')


def saved_strategy_rows(project, deck=None):
    """Return saved strategy rows for one Project, scoped to a deck when supplied.

    Saved definitions are an additive layer over the registered templates: a non-Project
    identifier or unavailable storage yields no saved bots instead of hiding builtin ones."""
    if not project or not _UUID.match(str(project)):
        return []
    try:
        return _read_saved_rows(project, deck)
    except Exception:
        return []


def _read_saved_rows(project, deck=None):
    with connect_postgres() as connection, connection.cursor(row_factory=dict_row) as cursor:
        cursor.execute(_RULES_DDL)
        if deck is None:
            cursor.execute(
                """SELECT bot_id, name, rules, created_by, created_at, updated_at
                     FROM ag_catalog.trading_strategy_definitions
                    WHERE project_id=%s ORDER BY bot_id""",
                (project,),
            )
        else:
            cursor.execute(
                """SELECT bot_id, name, rules, created_by, created_at, updated_at
                     FROM ag_catalog.trading_strategy_definitions
                    WHERE project_id=%s AND deck_id=%s ORDER BY bot_id""",
                (project, deck),
            )
        return cursor.fetchall()


def saved_strategy_definitions(project, deck=None):
    """Return saved definitions keyed by saved bot id."""
    return {row['bot_id']: row for row in saved_strategy_rows(project, deck)}


def saved_bot_ids(project=None, deck=None):
    """Return saved bot ids available to a Project."""
    return tuple(saved_strategy_definitions(project, deck)) if project else ()


def resolve_bot(bot, project=None, deck=None):
    """Resolve a registered template bot or a saved Project strategy definition."""
    if bot in TEMPLATES:
        return dict(TEMPLATES[bot])
    if isinstance(bot, str) and bot.startswith(SAVED_BOT_PREFIX):
        row = saved_strategy_definitions(project, deck).get(bot) if project else None
        if row:
            return template_entry(row)
    return None


def resolve_templates(project=None, deck=None):
    """Return TEMPLATES merged with saved Project strategy definitions."""
    merged = {key: dict(value) for key, value in TEMPLATES.items()}
    if project:
        for bot_id, row in saved_strategy_definitions(project, deck).items():
            merged[bot_id] = template_entry(row)
    return merged