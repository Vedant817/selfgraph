import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

import selfgraph

PROBE = """
import json, re, sys
original = re.compile
large = []
def counting(pattern, flags=0):
    if len(pattern) > 2000:
        large.append(len(pattern))
    return original(pattern, flags)
re.compile = counting
import {module}
basic = "selfgraph.extraction.basic" in sys.modules
import selfgraph
from selfgraph.extraction import NERExtractor
from selfgraph.extraction.basic import NERExtractor as Basic
ner = selfgraph.NERExtractor is NERExtractor is Basic and "NERExtractor" in dir(selfgraph) and "NERExtractor" in dir(selfgraph.extraction)
print(json.dumps({{"basic": basic, "large": large, "ner": ner}}))
"""


def _probe(module: str) -> dict:
    """Import a module in a fresh interpreter and report what the import loaded and compiled.

    @param module (str): the module to import.
    @return (dict): whether extraction.basic loaded, the lengths of the large patterns compiled, and whether
        NERExtractor still resolves to one class afterwards.
    """
    src = str(Path(selfgraph.__file__).resolve().parents[1])
    env = {**os.environ, "PYTHONPATH": os.pathsep.join([src, os.environ.get("PYTHONPATH", "")])}
    out = subprocess.run(
        [sys.executable, "-c", PROBE.format(module=module)], env=env, capture_output=True, text=True, check=True
    )
    return json.loads(out.stdout.strip().splitlines()[-1])


@pytest.mark.parametrize("module", ["selfgraph", "selfgraph.cli"])
def test_import_compiles_no_unicode_class_regex_and_skips_ner_extraction(module):
    assert _probe(module) == {"basic": False, "large": [], "ner": True}
