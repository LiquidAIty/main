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
    version integer NOT NULL DEFAULT 1,
    prior_versions jsonb NOT NULL DEFAULT '[]'::jsonb,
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


def settings_variant(payload):
    """Return the settings payload for a copied settings-driven template, else None."""
    if isinstance(payload, dict) and payload.get('kind') == 'settings' and isinstance(payload.get('settings'), dict):
        return payload
    return None


def saved_contract(row):
    """Return the executable parameter contract for a saved definition row."""
    from app.python_models.indicator_bot_rules import parameter_contract
    payload = row['rules']
    variant = settings_variant(payload)
    return parameter_contract(variant['baseBot']) if variant else parameter_contract(row['bot_id'], payload)


def template_entry(row):
    variant = settings_variant(row['rules'])
    if variant:
        return {
            'botId': row['bot_id'], 'name': row['name'],
            'implementation': 'PineWASM daily template copy',
            'symbols': 'One US stock/ETF.',
            'rules': f"Saved parameter copy of {variant['baseBot']}.",
            'saved': True, 'baseBot': variant['baseBot'], 'settings': variant['settings'],
            'version': row.get('version', 1),
            'savedAt': row['updated_at'].isoformat() if row.get('updated_at') else None,
        }
    return {
        'botId': row['bot_id'],
        'name': row['name'],
        'implementation': 'PineWASM daily indicator strategy',
        'symbols': 'One US stock/ETF.',
        'rules': 'Saved Project strategy rules. Entry and exit groups evaluate on completed daily bars.',
        'template': row['rules'],
        'saved': True,
        'version': row.get('version',1),
        'savedAt': row['updated_at'].isoformat() if row.get('updated_at') else None,
    }


def _version_definition(version):
    payload = version.get('rules')
    variant = settings_variant(payload)
    return {
        'version': version.get('version'), 'name': version.get('name'), 'updatedAt': version.get('updatedAt'),
        **({'baseBot': variant['baseBot'], 'settings': variant['settings']} if variant else {'rules': payload}),
    }


def public_definition(row):
    variant = settings_variant(row['rules'])
    return {
        'botId': row['bot_id'], 'name': row['name'],
        **({'baseBot': variant['baseBot'], 'settings': variant['settings']} if variant else {'rules': row['rules']}),
        'createdBy': row.get('created_by'),
        'createdAt': row['created_at'].isoformat() if row.get('created_at') else None,
        'updatedAt': row['updated_at'].isoformat() if row.get('updated_at') else None,
        'version': row.get('version',1),
        'previousVersions': [_version_definition(version) for version in (row.get('prior_versions') or [])],
    }


def save_template_copy(project, deck, name, base_bot, settings, *, created_by=None):
    """Persist one named parameter copy of a settings-driven template."""
    from app.python_models.indicator_bot_rules import (
        default_parameter_values, parameter_contract, validate_template_parameters,
    )
    try:
        contract = parameter_contract(base_bot)
    except Exception:
        raise ApplicationToolError('strategy_template_not_found') from None
    if not contract['fields'] or any(field['targets'][0][0] != 'settings' for field in contract['fields']):
        raise ApplicationToolError('strategy_template_not_copyable')
    values = default_parameter_values(base_bot)
    if not isinstance(settings, dict):
        raise ApplicationToolError('strategy_settings_invalid')
    for key, value in settings.items():
        if key not in values:
            raise ApplicationToolError('strategy_parameter_unknown:' + str(key))
        spec = next(field for field in contract['fields'] if field['key'] == key)
        if isinstance(value, bool) or not isinstance(value, (int, float)):
            raise ApplicationToolError('strategy_parameter_invalid:' + key)
        if spec['type'] == 'integer' and float(value) != int(value):
            raise ApplicationToolError('strategy_parameter_invalid:' + key)
        values[key] = int(value) if spec['type'] == 'integer' else float(value)
    reason = validate_template_parameters(base_bot, values)
    if reason:
        raise ApplicationToolError('strategy_parameter_invalid:' + reason)
    payload = {'kind': 'settings', 'baseBot': base_bot, 'settings': values}
    bot_id = strategy_bot_id(name)
    if bot_id in TEMPLATES:
        raise ApplicationToolError('strategy_id_conflicts_with_registered_bot')
    title = ' '.join(str(name).split())
    with connect_postgres() as connection, connection.cursor(row_factory=dict_row) as cursor:
        with connection.transaction():
            cursor.execute("SELECT pg_advisory_xact_lock(hashtext('trading-strategy-definition-schema'))")
            cursor.execute(_RULES_DDL)
            cursor.execute("""ALTER TABLE ag_catalog.trading_strategy_definitions
                ADD COLUMN IF NOT EXISTS version integer NOT NULL DEFAULT 1,
                ADD COLUMN IF NOT EXISTS prior_versions jsonb NOT NULL DEFAULT '[]'::jsonb""")
            return _write_definition(cursor, project, deck, bot_id, title, payload, created_by)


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
        with connection.transaction():
            cursor.execute("SELECT pg_advisory_xact_lock(hashtext('trading-strategy-definition-schema'))")
            cursor.execute(_RULES_DDL)
            cursor.execute("""ALTER TABLE ag_catalog.trading_strategy_definitions
                ADD COLUMN IF NOT EXISTS version integer NOT NULL DEFAULT 1,
                ADD COLUMN IF NOT EXISTS prior_versions jsonb NOT NULL DEFAULT '[]'::jsonb""")
            return _write_definition(cursor, project, deck, bot_id, title, payload, created_by)


def _write_definition(cursor, project, deck, bot_id, title, payload, created_by):
        cursor.execute(
            """INSERT INTO ag_catalog.trading_strategy_definitions AS saved
                   (project_id, deck_id, bot_id, name, rules, created_by)
               VALUES (%s, %s, %s, %s, %s, %s)
               ON CONFLICT (project_id, deck_id, bot_id) DO UPDATE
               SET name=EXCLUDED.name, rules=EXCLUDED.rules,
                   version=saved.version + CASE WHEN (saved.name,saved.rules) IS DISTINCT FROM
                       (EXCLUDED.name,EXCLUDED.rules) THEN 1 ELSE 0 END,
                   prior_versions=CASE WHEN (saved.name,saved.rules) IS DISTINCT FROM (EXCLUDED.name,EXCLUDED.rules)
                       THEN saved.prior_versions || jsonb_build_array(jsonb_build_object('version',saved.version,
                           'name',saved.name,'rules',saved.rules,'updatedAt',saved.updated_at)) ELSE saved.prior_versions END,
                   updated_at=CASE WHEN (saved.name,saved.rules) IS DISTINCT FROM (EXCLUDED.name,EXCLUDED.rules)
                       THEN now() ELSE saved.updated_at END
               RETURNING bot_id, name, rules, created_by, created_at, updated_at, version, prior_versions""",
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
        cursor.execute("SELECT to_regclass('ag_catalog.trading_strategy_definitions') IS NOT NULL AS present")
        if not cursor.fetchone()['present']:
            return []
        version_fields = "COALESCE((to_jsonb(s)->>'version')::int,1) AS version, to_jsonb(s)->'prior_versions' AS prior_versions"
        if deck is None:
            cursor.execute(
                f"""SELECT bot_id, name, rules, created_by, created_at, updated_at,{version_fields}
                     FROM ag_catalog.trading_strategy_definitions s
                    WHERE project_id=%s ORDER BY bot_id""",
                (project,),
            )
        else:
            cursor.execute(
                f"""SELECT bot_id, name, rules, created_by, created_at, updated_at,{version_fields}
                     FROM ag_catalog.trading_strategy_definitions s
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
