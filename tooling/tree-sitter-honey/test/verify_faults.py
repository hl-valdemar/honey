#!/usr/bin/env python3
"""Inject discrepancies in a disposable copy, then require the CI command to reject them."""

import argparse
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile

from verify_ci import run


ROOT = Path(__file__).resolve().parents[1]
HONEY = ROOT.parents[1]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    compiler_input = parser.add_mutually_exclusive_group(required=True)
    compiler_input.add_argument("--bootstrap", type=Path)
    compiler_input.add_argument("--compiler", type=Path)
    args = parser.parse_args()
    compiler = (args.bootstrap or args.compiler).resolve()
    compiler_option = "--bootstrap" if args.bootstrap else "--compiler"
    evidence_root = HONEY / "build/verification/tree-sitter-honey"
    evidence_root.mkdir(parents=True, exist_ok=True)
    evidence = Path(tempfile.mkdtemp(prefix="faults-", dir=evidence_root))
    with tempfile.TemporaryDirectory(prefix="honey-compatibility-faults-") as temp:
        checkout = Path(temp)
        os.environ["TREE_SITTER_LIBDIR"] = str(checkout / "control-cache")
        work = checkout / "tooling/tree-sitter-honey"
        shutil.copytree(ROOT, work, ignore=shutil.ignore_patterns("build", "node_modules", "__pycache__", ".honey-*"))
        shutil.copy2(HONEY / "build.hon", checkout / "build.hon")
        for name in ("source", "std", "ffi", "programs", "tests"):
            (checkout / name).symlink_to(HONEY / name, target_is_directory=True)
        command = [sys.executable, str(work / "test/verify_ci.py"), compiler_option, str(compiler)]

        def expect_failure(name, command, *diagnostics):
            result = subprocess.run(command, cwd=work, text=True, stdout=subprocess.PIPE,
                                    stderr=subprocess.STDOUT)
            print(result.stdout, end="", flush=True)
            if result.returncode != 1 or any(text not in result.stdout for text in diagnostics):
                raise SystemExit(f"{name}: expected failure with {diagnostics}, got status {result.returncode}")
            print(f"detected: {name}", flush=True)

        generated = work / "src/parser.c"
        size = generated.stat().st_size
        with generated.open("ab") as output:
            output.write(b"\n/* stale generated parser */\n")
        expect_failure("stale parser", command, "stale generated file: src/parser.c")
        with generated.open("r+b") as output:
            output.truncate(size)

        queries = (work / "queries/highlights.scm", work / "editors/zed/languages/honey/highlights.scm")
        original_queries = {query: query.read_text() for query in queries}
        adapter = queries[1]
        adapter.write_text(original_queries[adapter] + "\n; stale editor query\n")
        expect_failure("stale editor query", command, "editor highlights differ")
        adapter.write_text(original_queries[adapter])
        for query, source in original_queries.items():
            query.write_text(source.replace("(integer_literal) @number", "(integer_literal) @string"))
        expect_failure("wrong highlight capture", command, "'123': expected number, got string")
        for query, source in original_queries.items():
            query.write_text(source)

        grammar = work / "grammar.js"
        original_grammar = grammar.read_text()
        grammar.write_text(original_grammar.replace('yield_statement: ($) => prec.right(seq("yield"',
                                                  'yield_statement: ($) => prec.right(seq("yeeld"'))
        run(evidence, "missing-yield-generation", "tree-sitter", "generate", cwd=work)
        expect_failure("missing yield syntax", command, "yield_statement")
        grammar.write_text(original_grammar)
        shutil.copytree(ROOT / "src", work / "src", dirs_exist_ok=True)

        oracle = work / "test/reference/parse.hon"
        original_oracle = oracle.read_text()
        oracle.write_text(original_oracle.replace('"value :: -Point{x = 1}",',
                                                '`value :: -Point{x = 1}\n        ,', 1))
        run(evidence, "restored-parser", "tree-sitter", "parse", "--rebuild", "--quiet", work / "test/reference/highlights.hon", cwd=work)
        reference = [sys.executable, str(work / "test/verify_reference.py"), str(checkout)]
        expect_failure("unrecognized oracle entry", reference, "Unsupported compiler oracle syntax in sources")
        oracle.write_text(original_oracle)

        subprocess.run(command, cwd=work, check=True)
        print("discrepancies rejected; corrected checkout passed", flush=True)


if __name__ == "__main__":
    main()
