"""Recalculate the December trial results without a database."""
from pathlib import Path
import json
import math
from statistics import median

def main():
    root = Path(__file__).resolve().parents[1]
    labels = {'MG', 'J0', 'MGT'}
    ops = {'insert', 'update_citations', 'update_other', 'replace'}
    count = 0
    report = (root/'report/body.tex').read_text(encoding='utf8')
    for i in range(1, 4):
        data = json.loads((root/f'results/stability/block{i}.json').read_text())
        rows = data['rounds']
        assert len(rows) == 11
        for row in rows:
            assert set(row) == labels
            for values in row.values():
                assert set(values) == ops and all(math.isfinite(x) and x > 0 for x in values.values())
                count += len(values)
        times = {key:sum(median(row[key][op] for row in rows) for op in ops) for key in labels}
        ratios = {key:value/times['J0'] for key,value in times.items()}
        for key in labels:
            assert math.isclose(times[key], data['ms'][key])
            assert math.isclose(ratios[key], data['ratios'][key])
        numbers = [times['J0'], times['MG'], times['MGT'], ratios['MG'], ratios['MGT']]
        line = ' & '.join([str(i)] + [f'{v:.3f}'.replace('.', ',') for v in numbers])
        assert line in report, line
        print(line)
    print(f'{count} observations verified')

if __name__ == '__main__':
    main()
