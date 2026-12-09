"""Report large production functions and prevent new or growing oversized functions."""
from __future__ import annotations

import argparse
import ast
import difflib
from pathlib import Path
import subprocess

LIMIT = 120
# A renamed function counts as the same debt when its body is this similar.
RENAME_SIMILARITY = 0.8
ROOT = Path(__file__).resolve().parents[1]


class FunctionInventory(ast.NodeVisitor):
    def __init__(self, filename: str, source: str = "") -> None:
        self.filename = filename
        self.source = source
        self.scope: list[str] = []
        self.functions: dict[str, int] = {}
        self.bodies: dict[str, list[str]] = {}

    def visit_ClassDef(self, node: ast.ClassDef) -> None:
        self.scope.append(node.name)
        self.generic_visit(node)
        self.scope.pop()

    def visit_FunctionDef(self, node: ast.FunctionDef | ast.AsyncFunctionDef) -> None:
        self.scope.append(node.name)
        name = f"{self.filename}:{'.'.join(self.scope)}"
        # Duplicate definitions must not conceal the larger implementation.
        size = node.end_lineno - node.lineno + 1
        if size > self.functions.get(name, 0) and size > LIMIT and self.source:
            # Body without the signature line, for rename matching.
            lines = self.source.splitlines()[node.lineno:node.end_lineno]
            self.bodies[name] = [line.strip() for line in lines]
        self.functions[name] = max(size, self.functions.get(name, 0))
        self.generic_visit(node)
        self.scope.pop()

    visit_AsyncFunctionDef = visit_FunctionDef


def inventory(filename: str, source: str) -> dict[str, int]:
    visitor = FunctionInventory(filename)
    visitor.visit(ast.parse(source, filename=filename))
    return visitor.functions


def oversized_bodies(filename: str, source: str) -> dict[str, list[str]]:
    visitor = FunctionInventory(filename, source)
    visitor.visit(ast.parse(source, filename=filename))
    return visitor.bodies


def carry_renames(before: dict[str, int], before_bodies: dict[str, list[str]],
                  after: dict[str, int], after_bodies: dict[str, list[str]],
                  moved_files: dict[str, str]) -> dict[str, int]:
    """Re-key existing debt through file moves and function renames.

    A moved file keeps its functions' allowances. A new oversized function
    inherits the allowance of a vanished oversized function in the same file
    whose body is nearly identical, the way git detects renames. Any growth
    beyond that allowance is still a violation.
    """
    def moved(name: str) -> str:
        filename, _, qualified = name.partition(":")
        return f"{moved_files.get(filename, filename)}:{qualified}"
    carried = {moved(name): size for name, size in before.items()}
    bodies = {moved(name): body for name, body in before_bodies.items()}
    vanished = {name for name in carried if name not in after}
    for name, size in sorted(after.items()):
        if name in carried or size <= LIMIT or name not in after_bodies:
            continue
        filename = name.partition(":")[0]
        best, score = None, RENAME_SIMILARITY
        for old in sorted(vanished):
            if old.partition(":")[0] != filename or old not in bodies:
                continue
            ratio = difflib.SequenceMatcher(
                None, bodies[old], after_bodies[name], autojunk=False).ratio()
            if ratio >= score:
                best, score = old, ratio
        if best is not None:
            carried[name] = carried[best]
            vanished.discard(best)
    return carried


def violations(before: dict[str, int], after: dict[str, int]) -> list[str]:
    """Permit existing debt, but prohibit enlarging it or creating new debt."""
    errors = []
    for name, size in sorted(after.items()):
        previous = before.get(name, 0)
        if size > max(LIMIT, previous):
            errors.append(f"{name}: {previous} -> {size} lines (allowed {max(LIMIT, previous)})")
    return errors


def git(*args: str) -> str:
    return subprocess.check_output(
        ["git", *args], cwd=ROOT, encoding="utf-8"
    )


def resolve(revision: str) -> str:
    # Resolve the revision first; never interpret a user-supplied option as a ref.
    return git("rev-parse", "--verify", "--end-of-options", revision + "^{commit}").strip()


def revision_inventory(revision: str) -> dict[str, int]:
    return revision_functions(revision)[0]


def revision_functions(revision: str) -> tuple[dict[str, int], dict[str, list[str]]]:
    sha = resolve(revision)
    sizes: dict[str, int] = {}
    bodies: dict[str, list[str]] = {}
    files = git("ls-tree", "-r", "--name-only", sha, "--", "src/wotlkbuddy")
    for filename in files.splitlines():
        if filename.endswith(".py"):
            source = git("show", f"{sha}:{filename}")
            sizes.update(inventory(filename, source))
            bodies.update(oversized_bodies(filename, source))
    return sizes, bodies


def moved_files(base: str, head: str) -> dict[str, str]:
    """Old path -> new path for Python files git sees as renamed."""
    moves = {}
    output = git("diff", "--name-status", "-M", resolve(base), resolve(head),
                 "--", "src/wotlkbuddy")
    for line in output.splitlines():
        status, *paths = line.split("\t")
        if status.startswith("R") and len(paths) == 2 and paths[1].endswith(".py"):
            moves[paths[0]] = paths[1]
    return moves


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--base", required=True, help="Git revision to compare against")
    parser.add_argument("--head", default="HEAD")
    args = parser.parse_args()
    before, before_bodies = revision_functions(args.base)
    after, after_bodies = revision_functions(args.head)
    before = carry_renames(before, before_bodies, after, after_bodies,
                           moved_files(args.base, args.head))
    print(f"Production functions: {len(after)}; over {LIMIT} lines: "
          f"{sum(size > LIMIT for size in after.values())}")
    print("Largest functions:")
    for name, size in sorted(after.items(), key=lambda pair: (-pair[1], pair[0]))[:15]:
        print(f"{size:5}  {name}")
    errors = violations(before, after)
    if errors:
        print("\nFunction-size regressions:")
        print("\n".join(errors))
        return 1
    print("\nFunction-size ratchet passed.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
