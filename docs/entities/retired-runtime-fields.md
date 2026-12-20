# Retired Runtime Fields

Rejects obsolete model and tool selection fields when validating saved Card configuration.

## Source

- [`apps/python-models/app/python_models/card_configuration_contracts.py`](../../apps/python-models/app/python_models/card_configuration_contracts.py)

  Rejects removed automatic model and tool selectors instead of silently accepting a second runtime policy.

## Associated tests

- [`apps/python-models/app/python_models/test_saved_card_contract.py`](../../apps/python-models/app/python_models/test_saved_card_contract.py)
- [`apps/python-models/app/python_models/test_idd.py`](../../apps/python-models/app/python_models/test_idd.py)

## Related Entities

- [Agent Messaging](agent-messaging.md) shares [`card_configuration_contracts.py`](../../apps/python-models/app/python_models/card_configuration_contracts.py).
- [Card Profiles](card-profiles.md) shares [`card_configuration_contracts.py`](../../apps/python-models/app/python_models/card_configuration_contracts.py).
- [Saved Cards](saved-cards.md) shares [`card_configuration_contracts.py`](../../apps/python-models/app/python_models/card_configuration_contracts.py).
- [Tool Catalog](tool-catalog.md) shares [`card_configuration_contracts.py`](../../apps/python-models/app/python_models/card_configuration_contracts.py).
