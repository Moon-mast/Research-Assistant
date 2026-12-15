"""Run research regressions with a disposable store and a loopback-only Python test process."""
from __future__ import annotations

import argparse
import importlib
import os
from pathlib import Path
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
SUITES = ('paper_workspace', 'paper_navigation', 'ocr', 'research_workspace', 'research_quality',
          'research_checkpoint', 'multi_graph', 'paper_download', 'translation_alignment',
          'model_reliability', 'connection_recovery', 'structured_output', 'conversations',
          'saved_removal', 'stream_access_cleanup', 'paper_reading', 'reader_transport',
          'parallel_reader', 'hybrid_retrieval', 'research_verification', 'reader_layout',
          'research_agents', 'research_qa', 'chart_versions', 'research_radar',
          'reference_tools', 'formula_recognition')


def loopback_only(event, args):
    if event == 'socket.connect':
        address = args[1]
        if isinstance(address, tuple) and address[0] not in ('127.0.0.1', '::1', 'localhost'):
            raise PermissionError('Offline research checks allow only loopback connections')


def tests(suite):
    for case in suite:
        if isinstance(case, unittest.TestSuite):
            yield from tests(case)
        else:
            yield case


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--samples', type=Path, help='Optional read-only contest PDF directory')
    parser.add_argument('-v', '--verbose', action='store_true')
    args = parser.parse_args()
    if args.samples and not args.samples.is_dir():
        parser.error('The supplied sample directory is not readable')
    sys.path[:0] = [str(ROOT), str(ROOT/'examples')]
    sys.path.append(str(ROOT/'.venv/Lib/site-packages'))
    sys.addaudithook(loopback_only)
    (ROOT/'build').mkdir(exist_ok=True)
    with tempfile.TemporaryDirectory(dir=ROOT/'build') as tmp:
        for name in ('LLM_API_KEY','LLM_BASE_URL','LLM_MODEL','OPENAI_API_KEY','OPENAI_BASE_URL','DEEPSEEK_API_KEY'):
            os.environ.pop(name,None)
        os.environ.update(HARNESS_DESKTOP_HOME=str(Path(tmp)/'isolated-home'),
                          HARNESS_ENV_FILE=str(Path(tmp)/'empty-environment'))
        unique = {}
        for name in SUITES:
            module = importlib.import_module(name+'_check')
            if hasattr(module, 'SAMPLES'):
                module.SAMPLES = args.samples
            for case in tests(unittest.defaultTestLoader.loadTestsFromModule(module)):
                # Many suites import or inherit the same TestCase. Run each test method once.
                method = getattr(type(case), case._testMethodName)
                unique.setdefault((method.__module__, method.__qualname__), case)
        print(f'{len(unique)} distinct checks in {len(SUITES)} modules', flush=True)
        report=unittest.TextTestRunner(verbosity=2 if args.verbose else 1).run(unittest.TestSuite(unique.values()))
        return 0 if report.wasSuccessful() else 1


if __name__ == '__main__':
    raise SystemExit(main())
