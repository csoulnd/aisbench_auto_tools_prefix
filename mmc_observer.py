"""Read-only MMC GET observation. No inference requests or service changes."""
import argparse
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import re
import subprocess

COUNTERS = {
    'get': 'memcache_get_requests_total',
    'dram': 'memcache_get_hits_dram_total',
    'ssd': 'memcache_get_hits_ssd_total',
    'get_fail': 'memcache_get_failures_total',
    'batch_get_fail': 'memcache_batch_get_failures_total',
    'rewarm_fail': 'memcache_rewarm_failed_total',
}
OPTIONAL_COUNTERS = dict(evict='memcache_evict_operations_total',
                         flush_blobs='memcache_flush_blobs_total',
                         flush_bytes='memcache_flush_bytes_total',
                         rewarm='memcache_rewarm_total',
                         rewarm_bytes='memcache_rewarm_bytes_total')
AUDIT_OPTIONAL = dict(evict='evict', flush_blobs='flush_blobs', flush_bytes='flush_bytes',
                      rewarm='rewarm', rewarm_bytes='rewarm_bytes_total')
AUDIT_COUNTERS = dict(get='get_req', dram='get_hit_dram', ssd='get_hit_ssd',
                      get_fail='get_fail', batch_get_fail='batch_get_fail',
                      rewarm_fail='rewarm_fail')


def metrics_url(config_path):
    """Require the actual config file, never pass a symlink path to MMC."""
    if not config_path:
        raise ValueError('Specify --mmc_meta_config or MMC_META_CONFIG_PATH')
    path = Path(config_path).resolve(strict=True)
    for line in path.read_text().splitlines():
        key, _, value = line.partition('=')
        if key.strip() == 'ock.mmc.meta_service.metrics_url':
            return value.strip().rstrip('/') + '/metrics'
    raise ValueError(f'No metrics_url in {path}')


def snapshot(url):
    output = subprocess.check_output(
        ['curl', '--noproxy', '*', '-fsS', '--max-time', '5', url],
        text=True, timeout=6)
    values = dict(re.findall(r'^(memcache_\w+) ([0-9]+)$', output, re.MULTILINE))
    return {'time': datetime.now(timezone.utc).isoformat(),
            'counts': {name: int(values[key]) for name, key in COUNTERS.items()},
            'context': {name: int(values[key]) for name, key in OPTIONAL_COUNTERS.items() if key in values}}


def compare(before, after):
    delta = {key: after['counts'][key] - before['counts'][key] for key in COUNTERS}
    context_delta = {key: after['context'][key] - before['context'][key]
                     for key in before.get('context', {}) if key in after.get('context', {})}
    reason = None
    if any(value < 0 for value in list(delta.values()) + list(context_delta.values())):
        reason = 'counter reset'
    elif any(delta[key] for key in ('get_fail', 'batch_get_fail', 'rewarm_fail')):
        reason = 'backend failures/retries; successful media distribution is not established'
    elif delta['dram'] + delta['ssd'] > delta['get']:
        reason = 'inconsistent/overlapping counters'
    elif not delta['get']:
        reason = 'zero GETs'
    result = dict(window=[before['time'], after['time']], delta=delta,
                  status=reason or 'valid', unit='MMC GET operations (not tokens or client requests)')
    result['context_delta'] = context_delta
    result['scope'] = 'Meta-global counters; attribution requires exclusive traffic; valid counters do not exclude proxy retries'
    if reason is None:
        result['dram_percent'] = 100 * delta['dram'] / delta['get']
        result['ssd_percent'] = 100 * delta['ssd'] / delta['get']
        result['other_percent'] = 100 * (delta['get'] - delta['dram'] - delta['ssd']) / delta['get']
    return result


def format_observation(result):
    """Standalone readable observation, independent of the legacy MODE table."""
    lines = ['=' * 68, 'MMC GET media distribution (external pool)', '=' * 68]
    lines.append('Window (UTC for live metrics): ' + ' -> '.join(result.get('window', ['unavailable'])))
    lines.append('Unit: MMC GET operations; not tokens or client requests')
    lines.append('Status: ' + result['status'])
    counts = result.get('delta')
    if counts is not None:
        valid = result['status'] == 'valid'
        lines.extend([f"Total GETs: {counts['get']}",
                      f"{'Media':<12}{'GET count':>16}{'Share of GETs':>20}"])
        for name in ('dram', 'ssd', 'other'):
            count = (counts['get'] - counts['dram'] - counts['ssd']
                     if name == 'other' else counts[name])
            share = f"{result[name + '_percent']:.2f}%" if valid else 'N/A'
            lines.append(f'{name.upper():<12}{count:>16}{share:>20}')
        lines.append('Failures: GET={get_fail}, batch_GET={batch_get_fail}, rewarm={rewarm_fail}'.format(**counts))
        context = result.get('context_delta', {})
        if context:
            lines.append('Context deltas: ' + ', '.join(f'{key}={value}' for key, value in context.items()))
    else:
        lines.append('GET counts and shares: N/A (observation unavailable)')
    lines.extend(['Scope: Meta-global counters; requires exclusive traffic.',
                  'Valid counters do not exclude proxy retries.', '=' * 68])
    return '\n'.join(lines)


def audit_window(path, since, until):
    """Use only samples within explicit bounds; never extrapolate across phases."""
    start, end = datetime.fromisoformat(since), datetime.fromisoformat(until)
    if start >= end:
        raise ValueError('since must precede until')
    samples = []
    previous = None
    with open(path, encoding='utf-8') as source:
        for line in source:
            if 'Metrics summary:' not in line:
                continue
            stamp = datetime.fromisoformat(line[:26])
            if previous is not None and stamp < previous:
                raise ValueError('Audit timestamp order/reset detected')
            previous = stamp
            if start <= stamp <= end:
                values = dict(re.findall(r'(\w+)=(\d+)(?=\s|$)', line))
                samples.append({'time': stamp.isoformat(),
                                'counts': {key: int(values[name]) for key, name in AUDIT_COUNTERS.items()},
                                'context': {key: int(values[name]) for key, name in AUDIT_OPTIONAL.items() if name in values}})
    if len(samples) < 2:
        raise ValueError('Need two complete audit samples; missing/stale/rotated window')
    for before, after in zip(samples, samples[1:]):
        gap = datetime.fromisoformat(after['time']) - datetime.fromisoformat(before['time'])
        if gap.total_seconds() > 45 or any(after['counts'][k] < before['counts'][k] for k in COUNTERS):
            raise ValueError('Audit gap/reset; window cannot be verified')
    result = compare(samples[0], samples[-1])
    result['scope'] += '; actual audit sample window only, not necessarily the formal test window'
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--audit')
    parser.add_argument('--since')
    parser.add_argument('--until')
    parser.add_argument('--mmc_meta_config', default=os.environ.get('MMC_META_CONFIG_PATH'))
    args = parser.parse_args()
    if args.audit:
        if not args.since or not args.until:
            parser.error('--audit requires --since and --until (native audit time)')
        result = audit_window(args.audit, args.since, args.until)
    else:
        result = snapshot(metrics_url(args.mmc_meta_config))
    print(json.dumps(result, ensure_ascii=False))


if __name__ == '__main__':
    main()
