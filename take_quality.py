"""Small, bounded multi-frame checks for footage selection, before rendering."""
from collections import defaultdict
import engine
from engine import np, cv2


def preview(samples, size, target, box):
    """Estimate the visible centre after cover. The renderer can re-centre on action."""
    x, y = size
    left, top = box.get('left', 0), box.get('top', 0)
    right, bottom = box.get('right', 1), box.get('bottom', 1)
    width, height = x * (right - left), y * (bottom - top)
    scale = max(target[0] / width, target[1] / height)
    dx, dy = (width - target[0] / scale) / (2 * x), (height - target[1] / scale) / (2 * y)
    a, b = round(224 * (top + dy)), round(224 * (bottom - dy))
    c, d = round(224 * (left + dx)), round(224 * (right - dx))
    return np.stack([cv2.resize(g[a:b,c:d], (224,224)) for g in samples])


def measure(samples, border_check):
    core = samples[:, 30:184, 24:200]
    sharp = [float(abs(cv2.Laplacian(g, cv2.CV_32F)).mean()) for g in core]
    motion = np.abs(np.diff(core.astype(np.float32), axis=0)).mean(axis=(1,2))
    floor, typical = min(sharp), float(np.median(sharp))
    return dict(low=round(floor, 2), median=round(typical, 2),
                still=bool(max(motion) < 1.3), unstable=bool(floor < .38 * typical),
                border=border_check(samples), change=round(float(np.median(motion)), 2))


def trim_title(row, path):
    """Catch short title cards that fall between the library's OCR samples."""
    import clip_evidence
    span = row.get('allowed') or row
    start = max(row['start'], span['start'])
    end = min(row['end'], span['end'])
    if start > .1 or end > 600 or row.get('verified'):
        return
    box = row.get('crop') or {}
    def overlaps(at):
        return any(line['bottom'] > box.get('top',0)+.012 and line['top'] < box.get('bottom',1)-.012
                   and len(line['text'].strip())>=2 for line in clip_evidence.read_frame(path,at))
    if not overlaps(start+.07):
        return
    for at in (.55, .85, 1.25):
        if at > row['anchor'] or end-at < 1:
            break
        if not overlaps(at-.06) and not overlaps(at):
            row.update(trimOnly=not row.get('allowed'),allowed=dict(start=at,end=end),
                       length=round(end-at,3),titleTrim=at)
            return
    row['overlay'] = max(1,row.get('overlay',0))
    row['titleRisk'] = True


def still_run(samples):
    changes = np.abs(np.diff(samples[:,32:180,28:196].astype(np.float32), axis=0)).mean(axis=(1,2))
    longest = streak = 0
    for change in changes:
        streak = streak+1 if change < 1.25 else 0
        longest = max(longest, streak)
    return round(longest/6, 2)


def orange_share(view):
    """Support a colour observation on an already matched persimmon close-up only."""
    def share(g):
        h,s,v = cv2.split(cv2.cvtColor(g[36:185,25:199],cv2.COLOR_BGR2HSV))
        return round(float(((h>=4)&(h<=24)&(s>155)&(v>118)).mean()),3)
    return [share(g) for g in view]


def annotate(pool, files, sizes, target, border_check):
    if not target:
        return
    groups = defaultdict(list)
    for row in pool:
        if row.get('visualProof') and row.get('anchor') is not None and row['source'] in sizes:
            groups[row['source']].append(row)
    for slot, rows in groups.items():
        # Seek separate chunks for long files, keeping memory bounded even on long recordings.
        chunks = defaultdict(list)
        for row in rows:
            trim_title(row, files[slot])
            chunks[int(row['anchor'] // 30)].append(row)
        for chunk, group in chunks.items():
            origin = max(0, chunk * 30 - 2)
            length = min(34, max(r['anchor'] for r in group) + 1.5 - origin)
            colour = any(r.get('proof',{}).get('focus')=='柿饼' for r in group)
            fmt = 'bgr24' if colour else 'gray'
            raw = engine.ff('-ss', str(origin), *engine.source(files[slot]), '-t', str(length),
                            '-an', '-vf', 'fps=6,scale=224:224,format='+fmt, '-f', 'rawvideo', 'pipe:1')
            if colour:
                rgb = np.frombuffer(raw,np.uint8).reshape(-1,224,224,3)
                if not len(rgb):
                    continue
                frames = np.stack([cv2.cvtColor(g,cv2.COLOR_BGR2GRAY) for g in rgb])
            else:
                frames = np.frombuffer(raw, np.uint8).reshape(-1,224,224)
            for row in group:
                span = row.get('allowed') or row
                start = max(row['start'], span['start'], row['anchor'] - 1)
                end = min(row['end'], span['end'], row['anchor'] + 1)
                indices = [int((start + f * (end-start) - origin) * 6) for f in (.15,.5,.85)]
                if len(set(indices)) < 3 or indices[0] < 0 or indices[-1] >= len(frames):
                    continue
                view = preview(frames[indices], sizes[slot], target, row.get('crop') or {})
                sequence = frames[round((start-origin)*6):round((end-origin)*6)]
                hold = still_run(preview(sequence, sizes[slot], target, row.get('crop') or {}))
                row['takeQuality'] = dict(measure(view, border_check),
                                          hold=hold,
                                          times=[round(origin + (idx+.5)/6, 3) for idx in indices])
                if colour and row.get('proof',{}).get('focus')=='柿饼':
                    patch = preview(rgb[indices], sizes[slot], target, row.get('crop') or {})
                    row['takeQuality']['orange'] = orange_share(patch)


def bonus(row):
    q = row.get('takeQuality')
    if not q:
        return 0
    return (min(14, q['low']) * .32 + min(18, q['median']) * .12
            - 7 * q['unstable'] - 12 * q['still'] - 20 * bool(q['border'])
            - 4 * max(0, row.get('coverZoom',1) - 1.55)
            - 6 * max(0, 1.65 - row['length']) - 20 * bool(row.get('titleRisk'))
            - 10 * min(1, q.get('hold',0)))
