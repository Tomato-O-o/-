"""Verify the final dataset only after both local workers have completed."""
from base import *
from contextlib import closing
import deliver, replay
if __name__=='__main__':
    for attempt in range(150):
        with closing(db()) as c:
            count=c.execute("select count(*) from asset where state in ('等待','处理中')").fetchone()[0]
        if count==0:break
        time.sleep(2)
    else:raise SystemExit('仍有未完成原片')
    deliver.main()
    replay.run()
