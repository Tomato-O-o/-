"""Run only previously approved review jobs, independently of the browser or web server."""
import logging
import astra_review
import library

if __name__=='__main__':
    if astra_review.stamp(library.BASE):
        logging.basicConfig(filename=library.BASE/'astra-worker.log',encoding='utf8',
                            format='%(asctime)s %(levelname)s %(message)s',level=logging.WARNING)
        astra_review.work(library.BASE,workers=8)
