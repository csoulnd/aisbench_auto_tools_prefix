import json
import logging
import subprocess
from datetime import datetime
from pathlib import Path

import cache_metrics


def observe_run(command, pool_url, vllm_urls, stage, output_dir):
    if not pool_url:
        return subprocess.run(command, shell=True, executable='/bin/bash', check=True)

    def snapshot():
        urls = [pool_url] + list(dict.fromkeys(vllm_urls))
        return {url: cache_metrics.fetch(url) for url in urls}

    def encode(samples):
        return {url: [{'name': name, 'labels': labels, 'value': value}
                      for (name, labels), value in metrics.items()]
                for url, metrics in samples.items()}

    folder = Path(output_dir) / 'cache_metrics' / (datetime.now().strftime('%Y%m%d-%H%M%S-%f') + '-' + stage)
    folder.mkdir(parents=True)
    before = snapshot()
    (folder / 'before.json').write_text(json.dumps(encode(before), indent=2))
    result = subprocess.run('set -o pipefail; ' + command, shell=True, executable='/bin/bash')
    try:
        after = snapshot()
        (folder / 'after.json').write_text(json.dumps(encode(after), indent=2))
        deltas = {}
        invalid = []
        for url, samples in after.items():
            delta = {}
            for key in before[url].keys() | samples.keys():
                if not key[0].endswith('_total'):
                    continue
                if key not in before[url] or key not in samples or samples[key] < before[url][key]:
                    invalid.append([url, *key])
                    continue
                delta[key] = samples[key] - before[url][key]
            deltas[url] = delta
        pool = deltas[pool_url]
        def total(name):
            values = [v for (n, labels), v in pool.items() if n == name]
            return sum(values) if values else None
        dram = total('memcache_get_hits_dram_total')
        ssd = total('memcache_get_hits_ssd_total')
        valid = not invalid and result.returncode == 0
        count = (dram or 0) + (ssd or 0)
        report = {
            'stage': stage, 'command_returncode': result.returncode,
            'invalid_counter_series': invalid,
            'dram_get_hits': dram, 'ssd_get_hits': ssd,
            'dram_share': dram / count if valid and dram is not None and ssd is not None and count else None,
            'ssd_share': ssd / count if valid and dram is not None and ssd is not None and count else None,
            'scope': 'get-hit counters only; layerwise query/GVA reads may be uncovered; rewarm is not SSD hits',
            'counter_deltas': encode(deltas),
        }
        (folder / 'summary.json').write_text(json.dumps(report, indent=2))
        log_report(report, folder)
    except Exception as error:
        (folder / 'error.txt').write_text(str(error))
        raise
    result.check_returncode()
    return result


def log_report(report, folder):
    lines = ['', 'Cache media hit distribution (' + report['stage'] + ')',
             'Medium     Get-hit increment     Share of DRAM+SSD get hits']
    for name, key in [('DRAM', 'dram'), ('SSD', 'ssd')]:
        count = report[key + '_get_hits']
        share = report[key + '_share']
        count_text = 'N/A' if count is None else format(count, ',.0f')
        share_text = 'N/A' if share is None else format(share * 100, '.2f') + '%'
        lines.append(f'{name:<10} {count_text:>17}     {share_text}')
    lines.extend([
        'Scope: get-hit counts; layerwise query/GVA reads may be uncovered.',
        'Command return code: ' + str(report['command_returncode']),
        'Invalid counter series: ' + str(len(report['invalid_counter_series'])),
        'Raw snapshots and summary: ' + str(folder),
    ])
    logging.getLogger().info('\n'.join(lines))
