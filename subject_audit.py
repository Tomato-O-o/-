"""Read-only triage of visually supported product terms, separate from seller item IDs."""
import csv
from collections import Counter
from pathlib import Path
import json
import library
import product_evidence as evidence
from engine import np
import clip_evidence


def category_review(row, prediction, words, names):
    term, clear, hits, supported = prediction
    original = row.get('category','')
    if not clear and original in supported:
        term = original
    elif not clear:
        return '', '画面线索不足'
    if original not in ('', None,'待确认','其他') and term not in original and original not in term:
        if any(original in s for s in words) and any(original in n for n in names):
            return term, '品名与商品标题一致，画面可能是配料，须逐镜核对主商品'
        return term, '画面和标签有分歧'
    if not any(term in s for s in words):
        return term, '画面候选待核对'
    if any(term in n for n in names):
        return term,'画面、文字及候选标题同品类'
    return term,'画面与原片文字同品类'


def audit(scan, folder):
    from capacity_screen import csv_value
    stamp = evidence.stamp(library.BASE)
    if not stamp:
        return {}
    vectors,refs = evidence.load(library.BASE/evidence.VERSION, stamp)
    indexed, features = library.indexed()
    if features is None:
        return {}
    positions = {k:i for i,k in enumerate(indexed)}
    records = [r for r in scan['records'] if r['id'] in vectors and r['id'] in positions
               and indexed[r['id']].get('samples',0)>=4]
    if not records:
        return {}
    decisions = evidence.classify(np.stack([vectors[r['id']] for r in records]),
                                  features[[positions[r['id']] for r in records]],refs)
    counts = Counter()
    with (folder/'实物初筛.csv').open('w',encoding='utf-8-sig',newline='') as f:
        writer = csv.writer(f)
        writer.writerow(['文件','原品名','视觉候选','交叉核查','已登记商品','素材标识'])
        for r, decision in zip(records,decisions,strict=True):
            info = clip_evidence.cached(r['id'])
            words = [clip_evidence.transcript(info),clip_evidence.screen_text(info)] if clip_evidence.ready(info) else []
            ids = [r['code']] if r['code'] else r['options']
            names = [scan['products'][k]['name'] for k in ids if k in scan['products']]
            term, result = category_review(r, decision, words, names)
            counts[result] += 1
            writer.writerow([csv_value(r['name']),csv_value(r['category']),term,result,r['code'],r['id']])
    (folder/'实物初筛.json').write_text(json.dumps(counts,ensure_ascii=False,indent=2),'utf8')
    return counts
