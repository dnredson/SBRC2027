"""Planning criterion of PROTOCOL.md ("Critério de triagem exploratório"), applied literally to screen.py's output.
Registered before the collection; it only reads the summary and never changes screen.py's numbers.

Per block b (paired, complete triplets only):
  - reference margin m_b = max(3 ms, 5% of the best fixed route mean)          (screen.metrics 'margin_ms')
  - G_b >= m_b ?
  - strict mean winner in the 'low' and 'high' Pi regimes (unique argmin of the mean; a tie or a missing regime
    gives no winner), and whether it changes between low and high, as the ordered pair (winner_low, winner_high).
Recommendation to study a new calibration iff:
  - in >= 4 of the 6 blocks, G_b >= m_b AND the block shows the SAME ordered winner change (low -> high), and
  - no failure and no client overlap in any run of the campaign.
This is a planning rule, not a statistical test.  Blocks without a unique winner or without both regimes are
listed explicitly.
"""
import collections
import json
import sys

NODES = ('mist-ros', 'fog-jetson', 'cloud-luffyub')
MIN_BLOCKS = 4


def strict_winner(m):
    if not m:
        return None
    means = m['mean_ms']
    best = min(means.values())
    w = [n for n in NODES if means[n] == best]
    return w[0] if len(w) == 1 else None


def evaluate(summary):
    blocks = {}
    for b, g in sorted(summary['paired'].items()):
        a = g['all']
        wl, wh = strict_winner(g.get('low')), strict_winner(g.get('high'))
        blocks[b] = dict(G_ms=a['G_ms'], margin_ms=a['margin_ms'], G_meets_margin=a['G_ms'] >= a['margin_ms'],
                         winner_all=strict_winner(a), winner_low=wl, winner_high=wh,
                         n_low=(g.get('low') or {}).get('n', 0), n_high=(g.get('high') or {}).get('n', 0),
                         change=(wl, wh) if (wl and wh and wl != wh) else None,
                         missing_regime=not (g.get('low') and g.get('high')),
                         no_unique_winner=[k for k, w in (('low', wl), ('high', wh), ('all', strict_winner(a)))
                                           if w is None])
    qualifying = collections.Counter(tuple(v['change']) for v in blocks.values()
                                     if v['G_meets_margin'] and v['change'])
    pair, count = (qualifying.most_common(1)[0] if qualifying else (None, 0))
    failures = sum(r['failures'] for blk in summary['routes'].values() for r in blk.values())
    overlaps = sum(r['overlaps'] for blk in summary['routes'].values() for r in blk.values())
    recommend = bool(count >= MIN_BLOCKS and failures == 0 and overlaps == 0)
    return dict(blocks=blocks, qualifying_pairs={"%s->%s" % k: v for k, v in qualifying.items()},
                best_pair=("%s->%s" % pair) if pair else None, best_pair_blocks=count, min_blocks=MIN_BLOCKS,
                failures=failures, overlaps=overlaps,
                blocks_G_meets_margin=sum(v['G_meets_margin'] for v in blocks.values()),
                recommend_new_calibration=recommend,
                reading=("criterion met: study a separate calibration of the new demand" if recommend else
                         "criterion not met: report dominance or heterogeneity, no scenario adjustment"))


def main():
    s = json.load(open(sys.argv[1]))
    print(json.dumps(evaluate(s), indent=2, sort_keys=True))


if __name__ == '__main__':
    main()
