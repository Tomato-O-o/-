"""Check current vs frozen data; do not rewrite any historic review or original."""
from base import *
from contextlib import closing
import indexer, semantics, scan
from collections import Counter

def validate(c,records, deep=False):
    invalid=[];totals=Counter();details=[]
    if c.execute('pragma integrity_check').fetchone()[0]!='ok':raise ValueError('数据库损坏')
    if c.execute('pragma foreign_key_check').fetchall():raise ValueError('孤立片段')
    for k,r in records.items():
        try:
            asset=c.execute('select * from asset where k=?',(k,)).fetchone()
            if not asset or asset['state'] not in ('成功','不适用'):raise ValueError('处理未完成')
            m=json.loads(asset['meta'])
            p=media_path(r)
            if p.stat().st_mtime_ns!=m['mtime'] or p.stat().st_size!=r['bytes'] or (deep and sha(p)!=k):
                raise ValueError('原件变动')
            if m['version']!=indexer.VERSION or m['cuts'][0]!=0 or m['cuts'][-1]!=m['ms']:
                raise ValueError('版本不一致')
            info=read(HOME/'文字'/(k+'.json'))
            if info['id']!=k or m['channels']!=semantics.channels(info):raise ValueError('视听索引不一致')
            rows=c.execute('select * from event where k=? order by start',(k,)).fetchall()
            if len(rows)!=m['count']:raise ValueError('片段数量不一致')
            intervals=[(v[0],v[1]) for v in m['skips']]
            for row in rows:
                e=json.loads(row['record'])
                a,b=e['start'],e['end']
                if not (0<=a<=e['at']<b<=m['ms'] and row['start']==a and row['stop']==b
                        and row['id']==e['id']==f'{k}-{a}-{b}' and e['k']==k and b-a==e['duration']):
                    raise ValueError('时间轴或关联 ID 错位')
                if not all(a<=u<v<=b for u,v in e['safe']):raise ValueError('可剪区间越界')
                intervals.append((a,b))
                for key in ('vis','txt'):
                    indexer.unpack(row[key])
                if len(row['sig'])!=900:raise ValueError('时序签名无效')
                totals['vectors']+=1
                if e['objects'] or e['actions'] or e['speech'] or e['ocr']:
                    totals['text']+=1
                else:totals['empty']+=1
                totals['usable']+=int(e['usable'] and not row['conflict'])
                totals['action']+=int(bool(e['actions']))
                totals['object']+=int(bool(e['objects']))
                totals['both']+=int(bool(e['actions'] and e['objects']))
                totals['confirmed']+=int(e['complete'])
                totals['conflict']+=row['conflict']
            last=0
            for a,b in sorted(intervals):
                if a!=last or b<=a:raise ValueError('时间轴存在缺口或重叠')
                last=b
            if last!=m['ms']:raise ValueError('视频尾部未覆盖')
            totals['physical']+=len(m['cuts'])-1
            totals['skips']+=len(m['skips'])
            totals['verified']+=1
        except Exception as exc:
            invalid.append([k,str(exc)[:160]])
    for q in read(SNAP/'旧区间差异.json'):
        s=q['old'];a,b=round(s['start']*1000),round(s['end']*1000)
        row=c.execute('select record from event where k=? and start=? and stop=?',(q['id'],a,b)).fetchone()
        e=json.loads(row[0]) if row else {}
        ok=e.get('rawObjects')==s['objects'] and e.get('rawActions')==s['actions'] and a<=e.get('at',-1)<b
        details.append([q['name'],a,b,s['objects'],s['actions'],e.get('id'),e.get('at'),e.get('method'),ok])
    return dict(counts=dict(totals),bad=invalid,mapped=details)

if __name__=='__main__':
    with closing(db()) as c:
        result=validate(c,manifest(),'--deep' in sys.argv)
        save(HOME/'一致性.json',result)
        print(result['counts'],len(result['bad']),result['bad'][:2])
        if result['bad'] or not all(t[-1] for t in result['mapped']):raise SystemExit(1)
