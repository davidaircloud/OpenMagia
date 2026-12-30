"""Shared source-time speed ramp, sampled into deterministic short segments.

Ramp anchors remain absolute source times across trims and splits. All rates
are positive; source media and authored in/out points are never rewritten.
"""
import math


def segments(clip):
    low, high = float(clip['in']), float(clip['out'])
    if not all(math.isfinite(x) for x in (low, high)) or low < 0 or high <= low:
        raise ValueError('Trim out must follow trim in')
    speed = clip.get('speed') or {}
    a, b = float(speed.get('start', 1)), float(speed.get('end', speed.get('start', 1)))
    left, right = float(speed.get('from', low)), float(speed.get('to', high))
    if not all(math.isfinite(x) for x in (a, b, left, right)) or not .125 <= a <= 8 or not .125 <= b <= 8 or right <= left:
        raise ValueError('Speed must be between 0.125× and 8× with valid anchors')
    boundaries = sorted(set([low, high] + [left + (right-left)*i/48 for i in range(49) if low < left+(right-left)*i/48 < high])) if a != b else [low, high]
    result, timeline = [], 0.
    for x, y in zip(boundaries, boundaries[1:]):
        position = ((x+y)/2-left)/(right-left)
        sample = (math.floor(position*48)+.5)/48 if 0 < position < 1 else max(0,min(1,position))
        rate = a + (b-a)*sample
        length = (y-x)/rate
        result.append((x, y, rate, timeline, length))
        timeline += length
    return result


def duration(clip):
    return sum(s[4] for s in segments(clip))


def source_time(clip, timeline):
    parts = segments(clip)
    for x, y, rate, start, length in parts:
        if timeline <= start+length:
            return max(x, min(y, x+(timeline-start)*rate))
    return parts[-1][1]


def timeline_time(clip, source):
    for x, y, rate, start, length in segments(clip):
        if source <= y:
            return start + max(0, source-x)/rate
    return duration(clip)


def video_filter(clip):
    parts = segments(clip)
    expression = f'{duration(clip):.12f}'
    low = float(clip['in'])
    for x, y, rate, start, length in reversed(parts):
        expression = f'if(lt(T,{y-low:.12f}),{start:.12f}+(T-{x-low:.12f})/{rate:.12f},{expression})'
    return "setpts='(" + expression + ")/TB'"


def tempo(rate):
    """Pitch-preserving speed change. Normal speed must stay untouched: atempo=1 still
    splices the sound, which doubles and blurs a voice."""
    if abs(rate - 1) < 1e-9:
        return 'anull'
    filters = []
    while rate < .5:
        filters.append('atempo=0.5'); rate /= .5
    while rate > 2:
        filters.append('atempo=2'); rate /= 2
    return ','.join(filters+[f'atempo={rate:.12f}'])
