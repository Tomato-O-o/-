import tempfile
from engine import ROOT, DEMO, DEMO_PROMPT, render
from pathlib import Path
from planner import Request, parse
if __name__ == '__main__':
    spec = parse(Request(prompt=DEMO_PROMPT, names=DEMO))['edit']
    with tempfile.TemporaryDirectory(dir=ROOT) as work:
        render(spec, [ROOT/'demo'/name for name in DEMO], Path(work),
               ROOT/'demo'/'随行杯样片.mp4', lambda *a: print(*a,flush=True))
