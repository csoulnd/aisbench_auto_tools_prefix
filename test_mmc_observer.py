import tempfile
from pathlib import Path
import unittest
import argparse
import ast
import os
import sys
from mmc_observer import COUNTERS, audit_window, compare, metrics_url


class ObserverTests(unittest.TestCase):
    def test_tool_only_observation_options(self):
        source = Path(__file__).with_name('aisbench_test.py').read_text(encoding='utf-8')
        tree = ast.parse(source)
        parser = next(n for n in tree.body if isinstance(n, ast.FunctionDef) and n.name == 'parse_arguments')
        namespace = dict(argparse=argparse, os=os)
        exec(compile(ast.Module(body=[parser], type_ignores=[]), 'parser', 'exec'), namespace)
        previous = sys.argv
        try:
            sys.argv = ['tool']
            args = namespace['parse_arguments']()
            self.assertFalse(args.observe_mmc)
            for name in ('replay_after_prefixes', 'dram_prefix_ratio', 'eviction_prefix_num', 'warmup_concurrency'):
                self.assertFalse(hasattr(args, name))
                self.assertNotIn('args.' + name, source)
            sys.argv += ['--observe_mmc', '--mmc_meta_config', '/tmp/meta.conf', '--prefix_test', '--dataset_type', 'prefix_cache']
            self.assertTrue(namespace['parse_arguments']().observe_mmc)
        finally:
            sys.argv = previous
        calls = [n for n in ast.walk(tree) if isinstance(n, ast.Call)
                 and isinstance(n.func, ast.Attribute) and n.func.attr == 'snapshot']
        self.assertEqual(len(calls), 2)

    def pair(self, **counts):
        return ({'time': 'start', 'counts': dict.fromkeys(COUNTERS, 0)},
                {'time': 'end', 'counts': dict.fromkeys(COUNTERS, 0) | counts})

    def test_distribution(self):
        result = compare(*self.pair(get=88416, dram=77364, ssd=11052))
        self.assertEqual(result['ssd_percent'], 12.5)
        self.assertEqual(result['dram_percent'], 87.5)

    def test_invalid(self):
        for counts in ({}, {'get': -1}, {'get': 2, 'dram': 2, 'ssd': 1},
                       {'get': 2, 'dram': 1, 'ssd': 1, 'rewarm_fail': 1},
                       {'get': 2, 'get_fail': 1}, {'get': 2, 'batch_get_fail': 1}):
            self.assertNotIn('ssd_percent', compare(*self.pair(**counts)))

    def test_audit(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / 'audit.log'
            path.write_text('2026-11-19 06:05:27.000000 Metrics summary: get_req=0 get_hit_dram=0 get_hit_ssd=0 get_fail=0 batch_get_fail=0 rewarm_fail=0\n'
                            '2026-11-19 06:05:57.000000 Metrics summary: get_req=8 get_hit_dram=7 get_hit_ssd=1 get_fail=0 batch_get_fail=0 rewarm_fail=0\n')
            result = audit_window(path, '2026-11-19 06:05:27', '2026-11-19 06:05:57')
            self.assertEqual(result['ssd_percent'], 12.5)
            with self.assertRaises(ValueError):
                audit_window(path, '2026-11-19 06:05:30', '2026-11-19 06:05:57')
            path.write_text(path.read_text().replace('06:05:57', '06:06:57'))
            with self.assertRaises(ValueError):
                audit_window(path, '2026-11-19 06:05:27', '2026-11-19 06:06:57')

    def test_config(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / 'meta.conf'
            path.write_text('ock.mmc.meta_service.metrics_url = http://localhost:18001\n')
            self.assertEqual(metrics_url(path), 'http://localhost:18001/metrics')


if __name__ == '__main__':
    unittest.main()
