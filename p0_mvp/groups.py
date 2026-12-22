"""Visual candidate retrieval followed by ordered, three-frame confirmation."""
from base import *
from contextlib import closing

def near(a,b,da,db):
    if min(da,db)<500 or min(da,db)/max(da,db)<.77:return False
    diff=np.abs(np.frombuffer(a,np.uint8).astype(np.int16)-np.frombuffer(b,np.uint8)).reshape(3,-1)
    return bool(diff.mean()<8 and diff.mean(axis=1).max()<14)

def group(c,records,subset=None):
    rows=[r for r in c.execute('select id,k,start,stop,sig,vis from event order by id')
          if subset is None or r['k'] in subset]
    if not rows:return []
    from indexer import unpack
    matrix=np.stack([unpack(r['vis']) for r in rows])
    parent=list(range(len(rows)))
    def root(i):
        while parent[i]!=i:
            parent[i]=parent[parent[i]]
            i=parent[i]
        return i
    pairs=[]
    for pos in range(0,len(rows),256):
        mat=matrix[pos:pos+256]@matrix[:pos+256].T
        for x,y in zip(*np.where(mat>.91)):
            i=pos+int(x);j=int(y)
            if i<=j:continue
            a,b=rows[i],rows[j]
            if not near(a['sig'],b['sig'],a['stop']-a['start'],b['stop']-b['start']):continue
            parent[root(i)]=root(j)
            pairs.append([a['id'],b['id'],round(float(mat[x,y]),5)])
    sets={}
    for i,r in enumerate(rows):sets.setdefault(root(i),[]).append(r)
    changes=[]
    for i,items in sets.items():
        group_id=rows[i]['id'] if len(items)>1 else ''
        labels={records[r['k']]['category'] for r in items if records[r['k']].get('category') not in ('待确认',None,'')}
        changes.extend((group_id,int(len(labels)>1),r['id']) for r in items)
    with c:
        c.executemany('update event set grp=?,conflict=? where id=?',changes)
        c.execute("insert or replace into config values('grouped',?)",(str(len(rows)),))
    return pairs

if __name__=='__main__':
    with closing(db()) as c:
        pairs=group(c,manifest())
        save(HOME/'疑似重复.json',pairs)
        print(len(pairs))

