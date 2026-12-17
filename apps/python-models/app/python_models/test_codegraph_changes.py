# Entity: CodeGraph
# Relationship: Exercises native checkout changes through the scoped view notification path without modifying an index or a saved Card.

import asyncio
from types import SimpleNamespace

from app.python_models import codegraph_changes as changes, project_entity_map as maps


def test_source_events_coalesce_and_refresh_only_loaded_views(tmp_path, monkeypatch):
    root = tmp_path.resolve()
    monkeypatch.setattr(changes.repository, "_LOCAL_PROJECT_CODE_ROOT", root / "unassigned")
    (root / ".git").mkdir()
    source = root / "client"
    source.mkdir()
    original = source / "worker.ts"
    original.write_text("// Entity: Example\n// Relationship: Renders a view.\n", encoding="utf-8")
    reader = changes.reader
    monkeypatch.setattr(reader, "_REPO_ROOT", root)
    # Exercise the real checkout listing, stream and source readers. Only the
    # external Git index and the outgoing network boundary are replaced.
    cached = "client/worker.ts"
    def listing(*_args, **_kwargs):
        names = {cached, *(p.relative_to(root).as_posix() for p in source.iterdir())}
        return SimpleNamespace(stdout="\0".join(sorted(names)).encode("utf8"))
    monkeypatch.setattr(reader, "subprocess", SimpleNamespace(run=listing, PIPE=-1, DEVNULL=-3))
    monkeypatch.setattr(maps, "_VISIBLE_MAPS", {})
    maps.configure_project_code_selection("one", {"categories": []})
    maps.configure_project_code_selection("two", {"visible": False})
    monkeypatch.setattr(changes, "project_principal", lambda p: {"id": "owner-" + p})
    native = changes.awatch

    async def exercise():
        started = asyncio.Event()
        events = asyncio.Queue()
        loop = asyncio.get_running_loop()

        async def ready(*paths, **options):
            async for batch in native(*paths, yield_on_timeout=True, rust_timeout=100, **options):
                started.set()
                if batch:
                    yield batch

        def receive(*args):
            names = sorted(reader._checkout_source_paths())
            entries, errors = reader._feature_contributions(names)
            loop.call_soon_threadsafe(events.put_nowait, (args, names, entries, errors))

        monkeypatch.setattr(changes, "awatch", ready)
        monkeypatch.setattr(changes, "notify_graph_changed", receive)
        task = asyncio.create_task(changes.watch_code_sources())

        async def expect_change(paths, categories):
            args, names, entries, errors = await asyncio.wait_for(events.get(), 5)
            assert args == ("one", "owner-one", "codegraph") and not errors
            assert names == paths and [entry["feature"] for entry in entries] == categories

        try:
            await asyncio.wait_for(started.wait(), 5)
            other = source / "new.ts"
            other.write_text("// Entity: Example\n// Relationship: Adds a caller.\n", encoding="utf8")
            await expect_change(["client/new.ts", cached], ["Example", "Example"])
            for i in range(5):
                other.write_text(f"// Entity: Revised\n// Relationship: Changes a caller.\nexport const n = {i}\n",
                                 encoding="utf8")
            await expect_change(["client/new.ts", cached], ["Revised", "Example"])
            other.write_text("// Entity: Revised\n// Relationship: Changes a caller.\nexport const n = 456\n", encoding="utf8")
            await expect_change(["client/new.ts", cached], ["Revised", "Example"])
            renamed = source / "moved.ts"
            original.rename(renamed)
            await expect_change(["client/moved.ts", "client/new.ts"], ["Example", "Revised"])
            other.unlink()
            await expect_change(["client/moved.ts"], ["Example"])
            (source / "unrelated.txt").write_text("unrelated", encoding="utf8")
            await asyncio.sleep(.5)
            assert events.empty()
        finally:
            task.cancel()
            await asyncio.gather(task, return_exceptions=True)
    asyncio.run(exercise())
