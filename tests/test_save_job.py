import threading
import uuid

from db.models import Job, db_session
from shops.shop_util import extra_function

SHOPS = [f"SHOP{i}" for i in range(16)]


def test_concurrent_save_job_loses_no_updates(monkeypatch):
    # Each shop's crawl updates the same job row at about the same moment; a lost
    # update leaves a shop "started" and the job never finishes.
    monkeypatch.setattr(extra_function.config, "SAVE_TO_DB", True)
    job = Job(
        search_keyword="wallet",
        shop_names_list=",".join(SHOPS),
        match_acc="1",
        meta={shop: "started" for shop in SHOPS},
        status="started",
    )
    job.commit()
    job_id = str(job.id)
    db_session.remove()

    barrier = threading.Barrier(len(SHOPS))

    def finish(shop):
        try:
            barrier.wait()
            extra_function.save_job(shop, job_id)
        finally:
            db_session.remove()

    threads = [threading.Thread(target=finish, args=(s,)) for s in SHOPS]
    for t in threads:
        t.start()
    for t in threads:
        t.join()

    try:
        meta = db_session.query(Job).filter_by(id=job_id).one().meta
        assert meta == {shop: "done" for shop in SHOPS}
    finally:
        db_session.query(Job).filter_by(id=job_id).delete()
        db_session.commit()
        db_session.remove()


def test_error_status_is_not_overwritten(monkeypatch):
    monkeypatch.setattr(extra_function.config, "SAVE_TO_DB", True)
    job = Job(
        search_keyword="wallet",
        shop_names_list="A",
        match_acc="1",
        meta={"A": "started"},
        status="started",
    )
    job.commit()
    job_id = str(job.id)
    try:
        extra_function.save_job("A", job_id, status="error")
        extra_function.save_job("A", job_id)
        db_session.remove()
        assert db_session.query(Job).filter_by(id=job_id).one().meta == {"A": "error"}
    finally:
        db_session.query(Job).filter_by(id=job_id).delete()
        db_session.commit()
        db_session.remove()


def test_unknown_job_is_ignored(monkeypatch):
    monkeypatch.setattr(extra_function.config, "SAVE_TO_DB", True)
    extra_function.save_job("A", str(uuid.uuid4()))
