# Entity: TaskGraphs
# Relationship: Verifies Team and Magnetic admission preserves Hermes's bound turn identity and idempotency key.
"""Run with Hermes's Python runtime, without starting a Kanban worker."""

import importlib.util
import json
from pathlib import Path
from types import SimpleNamespace
import unittest
from unittest.mock import Mock

from tools.approval_context import (
    reset_current_observability_context,
    set_current_observability_context,
)

spec = importlib.util.spec_from_file_location(
    "taskgraph_runtime_under_test", Path(__file__).parents[1] / "taskgraph_runtime.py"
)
module = importlib.util.module_from_spec(spec)
spec.loader.exec_module(module)


class TaskgraphRuntimeTests(unittest.TestCase):
    def test_mission_title_leaves_original_assignment_and_admission_identity_intact(self):
        dispatch = Mock(return_value='{"ok":true,"task_id":"root-one"}')
        ctx = SimpleNamespace(profile_name="card_magentic", get_config=lambda *_: "magnetic", dispatch_tool=dispatch)
        original = "Review the retained Rocket Lab filing.\n\nPreserve the evidence passage."
        result = module.execute_taskgraph(ctx, {"mission": original, "title": "Rocket Lab retained evidence"},
                                          session_id="session", turn_id="turn", tool_call_id="call")
        sent = dispatch.call_args.args[1]
        self.assertEqual(sent["body"], original)
        self.assertEqual(sent["title"], "Rocket Lab retained evidence")
        self.assertEqual(result["title"], sent["title"])
        identity = sent["idempotency_key"]
        module.execute_taskgraph(ctx, {"mission": original}, session_id="session", turn_id="turn", tool_call_id="call")
        self.assertEqual(dispatch.call_args.args[1]["idempotency_key"], identity)

    def test_registry_session_keyword_uses_hermes_bound_turn_and_call(self):
        for mode, profile in (("team", "team"), ("magnetic", "card_magentic")):
            with self.subTest(mode=mode):
                dispatch = Mock(return_value='{"ok":true,"task_id":"root-one"}')
                ctx = SimpleNamespace(profile_name=profile, get_config=lambda *_: mode, dispatch_tool=dispatch)
                handler = module.build_handler(ctx)
                tokens = set_current_observability_context(
                    session_id="bot-session", turn_id="native-turn", tool_call_id="native-call"
                )
                try:
                    result = json.loads(handler({"mission": "Verify one research claim."}, session_id="bot-session"))
                    handler({"mission": "Verify one research claim."}, session_id="bot-session")
                finally:
                    reset_current_observability_context(tokens)

                self.assertEqual(result["rootTaskId"], "root-one")
                self.assertEqual(result["mode"], mode)
                self.assertEqual(dispatch.call_count, 2)
                first, second = dispatch.call_args_list
                self.assertEqual(first, second)
                self.assertEqual(first.args[0], "kanban_create")
                self.assertEqual(first.args[1]["assignee"], profile)
                self.assertTrue(first.args[1]["idempotency_key"].startswith("liquidaity-taskgraph:"))
                self.assertEqual(first.kwargs, {
                    "session_id": "bot-session", "turn_id": "native-turn", "tool_call_id": "native-call"
                })

    def test_missing_or_conflicting_identity_still_fails_before_kanban(self):
        dispatch = Mock()
        ctx = SimpleNamespace(profile_name="team", get_config=lambda *_: "team", dispatch_tool=dispatch)
        handler = module.build_handler(ctx)
        mission = {"mission": "Verify one research claim."}
        with self.assertRaisesRegex(ValueError, "liquidaity_taskgraph_turn_identity_required"):
            handler(mission, session_id="bot-session")

        tokens = set_current_observability_context(
            session_id="other-session", turn_id="native-turn", tool_call_id="native-call"
        )
        try:
            with self.assertRaisesRegex(ValueError, "liquidaity_taskgraph_turn_identity_required"):
                handler(mission, session_id="bot-session")
        finally:
            reset_current_observability_context(tokens)
        dispatch.assert_not_called()
