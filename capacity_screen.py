"""Screen candidate footage locally. Never confirm a match or add trial output to inventory."""
from collections import Counter
import csv
import json
from pathlib import Path
import sys
import time
import app
import engine
import library
import guanghe_review as review
import material_match as match
import admission
import clip_evidence
import smart_pick
import reel_guard


def csv_value(value):
    return "'" + value if isinstance(value, str) and value.lstrip().startswith(('=', '+', '-', '@')) else value


def screen(out):
    start = time.monotonic()
    items = [item for item in library.catalog() if item.get('video') and not item.get('archived')]
    links, held = match.edit_links(items)
    with review.database() as db:
        shop, = match.shops(db)
        data = match.scope(db, shop)
        rows = {k:json.loads(raw) for k,raw in db.execute(
            'SELECT asset,data FROM material_match WHERE shop=?', (shop,))}
    used = smart_pick.published_ranges(app.OUT)
    refs = reel_guard.references(app.OUT, {item['id'] for item in items})
    counts = Counter()
    records = []
    for item in items:
        key = item['id']
        row = rows.get(key, {})
        state = row.get('state', '未匹配')
        counts[state] += 1
        info = clip_evidence.cached(key)
        issue = admission.available(item)
        original = dict(item, confirmedItemId=links.get(key, ''))
        options = [c['id'] for c in row.get('choices', []) if not c['risk'] and c['id'] in data['items']]
        if state != '待复核' or key in held or key in links or row.get('conflict') or row.get('ids'):
            options = []
        record = dict(id=key, name=item['name'], category=item.get('category'), code=links.get(key),
                      state=state, held=key in held, options=options, seconds=item.get('seconds'),
                      pixels=[item.get('width'),item.get('height')])
        for ratio, target in [('3:4',engine.SIZES['3:4']), ('9:16',engine.SIZES['9:16']), ('原尺寸试算',(720,960))]:
            grade = admission.grade(original, info, target, used.get(key,()), refs.get(key,()), problem=issue)
            record[ratio] = grade
            if key in links:
                grade['points'] = smart_pick.assess(item, info, target, used.get(key, ()))
        records.append(record)
    print('全库', counts, '待核',len(held),flush=True)
    for r in records:
        if r['code']:
            print(r['name'],r['3:4'],r['原尺寸试算']['seconds'])
    for ratio in ['3:4','9:16','原尺寸试算']:
        available = [r for r in records if r[ratio]['seconds'] >= 1]
        choices = [r for r in available if r['options']]
        print(ratio,len(available),round(sum(r[ratio]['seconds'] for r in available),1),
              '有候选',len(choices),round(sum(r[ratio]['seconds'] for r in choices),1),
              Counter(r['category'] for r in choices).most_common(12),flush=True)
    report = dict(elapsed=round(time.monotonic()-start,2), shop=shop, products=data['items'],
                  counts=counts, records=records)
    (out/'素材筛查.json').write_text(json.dumps(report,ensure_ascii=False,indent=1),'utf8')
    with (out/'素材筛查.csv').open('w',encoding='utf-8-sig',newline='') as stream:
        writer = csv.writer(stream)
        writer.writerow(['原片','品类','本店匹配','已确认商品','原长秒','3比4连续可用秒','9比16连续可用秒','3比4筛查','待核候选数','标识'])
        for r in records:
            writer.writerow([csv_value(r['name']),csv_value(r['category']),r['state'],r['code'],r['seconds'],r['3:4']['seconds'],
                             r['9:16']['seconds'],r['3:4']['reason'],len(r['options']),r['id']])
    return report


if __name__ == '__main__':
    screen(Path(sys.argv[1]))
