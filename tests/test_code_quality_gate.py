"""Regression tests for the repository function-size ratchet."""
from pathlib import Path
import runpy

CHECKER = runpy.run_path(
    str(Path(__file__).resolve().parents[1] / "tools" / "code_quality.py")
)
inventory = CHECKER["inventory"]
violations = CHECKER["violations"]
limit = CHECKER["LIMIT"]


def test_inventory_identifies_qualified_nested_and_async_functions():
    source = (
        "class Controller:\n"
        "    async def run(self):\n"
        "        def step():\n"
        "            return 1\n"
        "        return step()\n"
    )
    assert inventory("controller.py", source) == {
        "controller.py:Controller.run": 4,
        "controller.py:Controller.run.step": 2,
    }


def test_existing_debt_may_shrink_but_not_grow():
    assert not violations({"old": 200}, {"old": 199})
    assert not violations({"old": 200}, {"old": 200})
    assert violations({"old": 200}, {"old": 201})


def test_new_and_previously_small_functions_cannot_exceed_limit():
    assert not violations({}, {"new": limit})
    assert violations({}, {"new": limit + 1})
    assert violations({"old": 10}, {"old": limit + 1})


def test_duplicate_definition_cannot_hide_larger_span():
    source = "def f():\n    x = 1\n    return x\ndef f():\n    pass\n"
    assert inventory("module.py", source) == {"module.py:f": 3}


carry_renames = CHECKER["carry_renames"]
oversized_bodies = CHECKER["oversized_bodies"]


def big_function(name, extra=0, word="step"):
    lines = [f"    {word}_{i} = {i}" for i in range(limit + extra)]
    return f"def {name}():\n" + "\n".join(lines) + "\n"


def test_moved_file_keeps_its_allowance_but_still_cannot_grow():
    old = big_function("run")
    before = inventory("old/mod.py", old)
    bodies = oversized_bodies("old/mod.py", old)
    for extra, allowed in ((0, True), (1, False)):
        new = big_function("run", extra)
        after = inventory("new/mod.py", new)
        carried = carry_renames(before, bodies, after, oversized_bodies("new/mod.py", new),
                                {"old/mod.py": "new/mod.py"})
        assert (not violations(carried, after)) is allowed


def test_renamed_function_with_same_body_keeps_its_allowance():
    old, new = big_function("horde_run"), big_function("run")
    before, after = inventory("m.py", old), inventory("m.py", new)
    carried = carry_renames(before, oversized_bodies("m.py", old),
                            after, oversized_bodies("m.py", new), {})
    assert not violations(carried, after)


def test_unrelated_new_function_does_not_inherit_removed_debt():
    old, new = big_function("old_run"), big_function("other", word="different")
    before, after = inventory("m.py", old), inventory("m.py", new)
    carried = carry_renames(before, oversized_bodies("m.py", old),
                            after, oversized_bodies("m.py", new), {})
    assert violations(carried, after)
