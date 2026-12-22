"""Repair only changed machine versions. Refuse to overwrite any local edit."""
from indexer import *

def realign(c,r):
    k=r['id']
    saved=c.execute('select * from asset where k=?',(k,)).fetchone()
    if saved is None or saved['state']!='成功':return
    old={(x['start'],x['stop']) for x in c.execute('select start,stop from event where k=?',(k,))}
    ms=json.loads(saved['meta'])['ms']
    fixed={(round(x['start']*1000),min(ms,round(x['end']*1000))) for x in r['segments'] if x.get('checked') or x.get('manual')}
    if fixed<=old:return
    tic=time.perf_counter()
    new,meta=build(r)
    meta.update(time=round(time.perf_counter()-tic+json.loads(saved['meta'])['time'],4),cost=0)
    if not fixed<={(v[2],v[3]) for v in new}:raise ValueError('复核区间未对齐 '+k[:8])
    with c:
        c.execute('begin immediate')
        if c.execute('select 1 from event where k=? and rev>1',(k,)).fetchone():
            raise ValueError('已有人工更正，禁止覆盖')
        c.execute('delete from event where k=?',(k,))
        c.executemany('insert into event values(?,?,?,?,?,?,?,?,?,?,?)',new)
        c.execute('update asset set meta=? where k=?',(dump(meta),k))
    print('复核区间对齐',k[:8],len(fixed))
if __name__=='__main__':
    with closing(db()) as c:
        for r in manifest().values():
            if r.get('fixedTimeline'):realign(c,r)

