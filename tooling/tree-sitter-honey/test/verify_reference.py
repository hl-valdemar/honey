#!/usr/bin/env python3
"""Check maintained Honey sources; optionally run the compiler AST oracle."""

import argparse
import json
from pathlib import Path
import re
import shutil
import signal
import subprocess
import tempfile
import xml.etree.ElementTree as ET
from verify_ci import interrupted


ROOT = Path(__file__).resolve().parents[1]


def verify_sources(honey):
    groups = {
        "compiler": sorted((honey / "source").rglob("*.hon")),
        "standard library": sorted((honey / "std").rglob("*.hon")),
        "programs": sorted((honey / "programs").glob("*.hon")),
        "test hosts and on-disk fixtures": sorted((honey / "tests").rglob("*.hon")),
    }
    paths = [path for group in groups.values() for path in group]
    if any(not group for group in groups.values()):
        raise SystemExit(f"Missing reference source group under {honey}")
    with tempfile.TemporaryDirectory(prefix=".honey-reference-", dir=ROOT) as temp:
        work = Path(temp)
        examples = []
        fixture_pattern = re.compile(
            r'try support\.check_text\(&context,\s*"([^"]+)",\s*'
            r'((?:[ \t]*`[^\n]*\n)+)\s*, support\.Expected\{([^}]*?)\}',
        )
        for name in ("fallbacks", "labels", "grouped_fields", "quoted_identifiers"):
            host = honey / f"tests/native/{name}.test.hon"
            selected = 0
            for match in fixture_pattern.finditer(host.read_text()):
                if not re.fullmatch(r'\s*(?:stdout\s*=\s*"(?:[^"\\]|\\.)*"\s*)?', match[3]):
                    continue
                source = "\n".join(line.split("`", 1)[1] for line in match[2].splitlines())
                path = work / f"{name}-{match[1]}.hon"
                path.write_text(source)
                examples.append(path)
                selected += 1
            if not selected:
                raise SystemExit(f"No valid embedded programs selected from {host}")
        host = honey / "tests/native/for_capture_parentheses.test.hon"
        fixture = re.search(r'    source ::\s*\n((?:[ \t]*`[^\n]*\n)+)', host.read_text())
        if fixture is None:
            raise SystemExit(f"No named source fixture in {host}")
        path = work / "for_capture_parentheses.hon"
        path.write_text("\n".join(line.split("`", 1)[1] for line in fixture[1].splitlines()))
        examples.append(path)
        groups["selected valid embedded programs"] = examples
        paths.extend(examples)
        manifest = Path(temp) / "paths.txt"
        manifest.write_text("\n".join(map(str, paths)) + "\n")
        result = subprocess.run(
            ["tree-sitter", "parse", "--quiet", "--json-summary", "--paths", str(manifest)],
            cwd=ROOT, capture_output=True, text=True, check=False,
        )
    # The CLI prefixes JSON with human-readable diagnostics when a parse fails.
    start = result.stdout.find('{\n  "parse_summaries"')
    if start < 0:
        raise SystemExit(result.stdout + result.stderr)
    summary = json.loads(result.stdout[start:])
    failures = [item["file"] for item in summary["parse_summaries"] if not item["successful"]]
    if len(summary["parse_summaries"]) != len(paths):
        raise SystemExit("The parser did not report every reference file")
    for name, group in groups.items():
        failed = sum(str(path) in failures for path in group)
        print(f"{name}: {len(group) - failed}/{len(group)} clean")
    if failures or result.returncode:
        raise SystemExit("ERROR or missing nodes in:\n" + "\n".join(failures))


def verify_examples():
    oracle = (ROOT / "test/reference/parse.hon").read_text()
    examples = {}
    pattern = r'"(?:[^"\\]|\\.)*"'
    for name in ("sources", "invalid"):
        block = oracle.split(f"    {name} :: [", 1)[1].split("\n    ]", 1)[0]
        if re.sub(pattern, "", block).strip(" \t\r\n,"):
            raise SystemExit(f"Unsupported compiler oracle syntax in {name}; use double-quoted strings")
        examples[name] = [json.loads(text) for text in re.findall(pattern, block)]
        if not examples[name]:
            raise SystemExit(f"No compiler oracle examples in {name}")
    sources = examples["invalid"]
    overruns = []
    with tempfile.TemporaryDirectory(prefix=".honey-examples-", dir=ROOT) as temp:
        for index, source in enumerate(examples["sources"]):
            path = Path(temp) / f"valid-{index}.hon"
            path.write_text(source)
            result = subprocess.run(["tree-sitter", "parse", "--quiet", str(path)],
                                    cwd=ROOT, capture_output=True, text=True, check=False)
            if result.returncode:
                raise SystemExit(f"Compiler-valid syntax rejected: {source!r}\n{result.stdout}{result.stderr}")
        for index, source in enumerate(sources):
            path = Path(temp) / f"invalid-{index}.hon"
            path.write_text(source + "\nrecovered :: 1\n")
            result = subprocess.run(["tree-sitter", "parse", "--xml", str(path)],
                                    cwd=ROOT, capture_output=True, text=True, check=False)
            end = result.stdout.find(">", result.stdout.rfind("</")) + 1
            tree = ET.fromstring(result.stdout[:end])
            if result.returncode == 0:
                raise SystemExit(f"Malformed source silently accepted: {source}")
            siblings = [node for node in tree.findall("./source/source_file/declaration/binding_declaration")
                        if node.find("identifier") is not None
                        and node.find("identifier").text == "recovered"]
            if len(siblings) != 1 or siblings[0].find("integer_literal") is None:
                overruns.append(source)
    print(f"compiler-valid examples: {len(examples['sources'])}/{len(examples['sources'])} clean")
    print(f"malformed inputs: {len(sources)}/{len(sources)} rejected; "
          f"{len(sources) - len(overruns)}/{len(sources)} preserve the next declaration")
    for source in overruns:
        print(f"recovery limitation: next declaration absorbed after {source!r}")


def verify_compiler(honey):
    binary = honey / "build/honey"
    with tempfile.TemporaryDirectory(prefix=".honey-oracle-", dir=ROOT) as temp:
        work = Path(temp)
        (work / "build.hon").write_text("")
        for name in ("source", "std", "ffi"):
            (work / name).symlink_to(honey / name, target_is_directory=True)
        source = work / "parse.hon"
        shutil.copyfile(ROOT / "test/reference/parse.hon", source)
        llvm = work / "oracle.ll"
        with llvm.open("w") as output:
            subprocess.run([str(binary), "emit-llvm", str(source)], cwd=ROOT, stdout=output, check=True)
        executable = work / "oracle"
        subprocess.run(["cc", "-Wno-override-module", str(llvm), "-o", str(executable)], check=True)
        subprocess.run([str(executable)], check=True)
    print("compiler AST oracle: passed")


def main():
    signal.signal(signal.SIGTERM, interrupted)
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("honey", nargs="?", type=Path, default=ROOT.parents[1])
    parser.add_argument("--compiler", action="store_true", help="Compile and run focused assertions using the reference parser")
    args = parser.parse_args()
    honey = args.honey.resolve()
    verify_sources(honey)
    verify_examples()
    if args.compiler:
        verify_compiler(honey)


if __name__ == "__main__":
    main()
