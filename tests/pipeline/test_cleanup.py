import json
from datetime import timedelta

import pytest

from clipfactory.db.models import Clip, Moment, Render, Task, TaskKind, Template, Video
from clipfactory.pipeline.cleanup import cleanup, cleanup_uploads, ensure_daily_cleanup
from clipfactory.queue import enqueue, utcnow
from clipfactory.storage import clip_prefix, plan_key, render_key, source_key, speakers_key, transcript_key


def make_video(session, profile, store, age_days):
    v = Video(profile_id=profile.id, created_at=utcnow() - timedelta(days=age_days))
    session.add(v)
    session.flush()
    for key in (source_key(v.id), transcript_key(v.id), speakers_key(v.id)):
        store.put_bytes(key, b"x")
    return v


def make_clip(session, video, store, render_age_days=None):
    m = Moment(video_id=video.id, start_s=0, end_s=5, score=8, hook="h", reason="", title_idea="t", flags=[],
               selected=True, prompt_version="v")
    c = Clip(video_id=video.id, moment=m, start_s=0, end_s=5, state="to_review", plan_path=plan_key(video.id, 0))
    session.add(c)
    session.flush()
    c.plan_path = plan_key(video.id, c.id)
    store.put_bytes(c.plan_path, b"{}")
    if render_age_days is not None:
        tpl = session.query(Template).filter_by(name="classic").one()
        key = render_key(video.id, c.id, "classic")
        store.put_bytes(key, b"mp4")
        session.add(Render(clip_id=c.id, template_id=tpl.id, path=key, duration_s=5, size_bytes=3,
                           created_at=utcnow() - timedelta(days=render_age_days)))
    session.flush()
    return c


def test_sources_expire_after_30_days_unless_busy(session, profile, store):
    old, recent, busy = (make_video(session, profile, store, d) for d in (31, 29, 31))
    enqueue(session, TaskKind.RENDER, video_id=busy.id)
    task = enqueue(session, TaskKind.CLEANUP)
    cleanup(session, task)
    assert not store.exists(source_key(old.id)) and not store.exists(transcript_key(old.id))
    assert not store.exists(speakers_key(old.id)) and old.source_expired_at is not None
    assert store.exists(source_key(recent.id)) and recent.source_expired_at is None
    assert store.exists(source_key(busy.id)) and busy.source_expired_at is None
    assert task.payload["sources_deleted"] == 1


def test_clip_files_expire_90_days_after_last_render(session, profile, store):
    v = make_video(session, profile, store, 200)
    stale = make_clip(session, v, store, render_age_days=91)
    fresh = make_clip(session, v, store, render_age_days=10)
    never = make_clip(session, v, store)                      # jamais rendu : compté depuis l'ajout de la vidéo
    task = enqueue(session, TaskKind.CLEANUP)
    cleanup(session, task)
    assert list(store.list_keys(clip_prefix(v.id, stale.id))) == [] and stale.files_expired_at is not None
    assert list(store.list_keys(clip_prefix(v.id, never.id))) == [] and never.files_expired_at is not None
    assert store.exists(fresh.plan_path) and fresh.files_expired_at is None
    assert session.get(Clip, stale.id) is not None            # la fiche du clip reste
    assert task.payload["clips_expired"] == 2


def test_cleanup_is_idempotent(session, profile, store):
    make_video(session, profile, store, 40)
    cleanup(session, enqueue(session, TaskKind.CLEANUP))
    task = enqueue(session, TaskKind.CLEANUP)
    cleanup(session, task)
    assert task.payload["sources_deleted"] == 0


def test_daily_cleanup_is_scheduled_once_per_day(session):
    now = utcnow()
    assert ensure_daily_cleanup(session, now) is True
    assert ensure_daily_cleanup(session, now + timedelta(hours=5)) is False
    assert session.query(Task).filter_by(kind="cleanup").count() == 1


def test_stale_uploads_are_deleted_unless_used(session, profile, store):
    done = "uploads/1/" + "a" * 32 + ".mp4"
    used = "uploads/1/" + "b" * 32 + ".mp4"
    partial = "uploads/1/" + "c" * 32 + ".mp4"
    for key in (done, used):
        store.put_bytes(key, b"x")
        store.put_bytes(key + ".json", b'{"duration_s": 3}')
    mp = store.multipart_start(partial)
    store.multipart_put(partial, mp, 1, b"p")
    store.put_bytes(partial + ".json", json.dumps({"multipart": mp, "duration_s": None}).encode())
    session.add(Video(profile_id=profile.id, source_path=used))          # vidéo en file : envoi gardé
    session.flush()
    assert cleanup_uploads(session, utcnow()) == 0                       # tout a moins de 24 h
    assert cleanup_uploads(session, utcnow() + timedelta(hours=25)) == 2
    assert not store.exists(done) and not store.exists(done + ".json") and not store.exists(partial + ".json")
    assert store.exists(used) and store.exists(used + ".json")
    with pytest.raises(store.StorageNotFound):
        store.multipart_parts(partial, mp)                               # envoi en parties abandonné


def test_cleanup_reports_deleted_uploads(session, store):
    task = enqueue(session, TaskKind.CLEANUP)
    cleanup(session, task)
    assert task.payload["uploads_deleted"] == 0


# --- ménage des vidéos de l'agent et alerte de taille du stockage ---

def make_agent_video(session, profile, store, age_days=1, state="done", parent=None):
    from clipfactory.db.models import AgentRun
    run = AgentRun(state="done")
    session.add(run)
    session.flush()
    v = make_video(session, profile, store, age_days)
    v.agent_run_id, v.state = run.id, state
    if parent is not None:
        v.parent_id, v.passage = parent.id, True
    store.put_bytes(f"videos/{v.id}/editor/strip-0-10.jpg", b"jpg")
    session.flush()
    return v


def post(session, clip, state):
    from clipfactory.db.models import AppUser, SocialPost
    user = session.query(AppUser).first()
    if user is None:
        user = AppUser(email="owner@ex.fr", username="owner", locale="fr")
        session.add(user)
        session.flush()
    session.add(SocialPost(user_id=user.id, clip_id=clip.id, mode="direct", scheduled_at=utcnow(), state=state))
    session.flush()


def test_agent_source_deleted_once_rendered(session, profile, store):
    v = make_agent_video(session, profile, store)
    clip = make_clip(session, v, store, render_age_days=0)
    task = enqueue(session, TaskKind.CLEANUP)
    cleanup(session, task)
    assert not store.exists(source_key(v.id)) and v.source_expired_at is not None
    assert list(store.list_keys(f"videos/{v.id}/editor/")) == []
    assert store.exists(transcript_key(v.id))                 # paroles gardées : descriptions TikTok
    assert store.exists(render_key(v.id, clip.id, "classic"))  # le rendu reste
    assert task.payload["agent_sources_deleted"] == 1


def test_agent_source_kept_while_tasks_open(session, profile, store):
    v = make_agent_video(session, profile, store)
    clip = make_clip(session, v, store)
    enqueue(session, TaskKind.RENDER, clip_id=clip.id)
    processing = make_agent_video(session, profile, store, state="processing")
    parent = make_agent_video(session, profile, store)
    kid = make_agent_video(session, profile, store, state="processing", parent=parent)
    enqueue(session, TaskKind.RENDER, video_id=kid.id)
    cleanup(session, enqueue(session, TaskKind.CLEANUP))
    for busy in (v, processing, parent, kid):
        assert store.exists(source_key(busy.id)) and busy.source_expired_at is None


def test_customer_source_untouched_by_agent_rule(session, profile, store):
    v = make_video(session, profile, store, 1)
    v.state = "done"
    make_clip(session, v, store, render_age_days=0)
    task = enqueue(session, TaskKind.CLEANUP)
    cleanup(session, task)
    assert store.exists(source_key(v.id)) and v.source_expired_at is None
    assert task.payload["agent_sources_deleted"] == 0


def test_unpublished_agent_clips_deleted_after_30_days(session, profile, store):
    v = make_agent_video(session, profile, store)
    old = make_clip(session, v, store, render_age_days=31)
    recent = make_clip(session, v, store, render_age_days=29)
    published = make_clip(session, v, store, render_age_days=31)
    post(session, published, "published")
    inbox = make_clip(session, v, store, render_age_days=31)
    post(session, inbox, "inbox")
    scheduled = make_clip(session, v, store, render_age_days=31)
    post(session, scheduled, "scheduled")                     # publication à venir : gardé
    failed = make_clip(session, v, store, render_age_days=31)
    post(session, failed, "failed")                           # publication ratée : jamais publié
    marked = make_clip(session, v, store, render_age_days=31)
    marked.state = "published"
    customer = make_video(session, profile, store, 1)
    theirs = make_clip(session, customer, store, render_age_days=31)
    session.flush()
    task = enqueue(session, TaskKind.CLEANUP)
    cleanup(session, task)
    for gone in (old, failed):
        assert list(store.list_keys(clip_prefix(v.id, gone.id))) == [] and gone.files_expired_at is not None
        assert session.get(Clip, gone.id) is not None         # la fiche reste
    for kept in (recent, published, inbox, scheduled, marked):
        assert store.exists(render_key(v.id, kept.id, "classic")) and kept.files_expired_at is None
    assert store.exists(render_key(customer.id, theirs.id, "classic")) and theirs.files_expired_at is None
    assert task.payload["agent_clips_deleted"] == 2


def test_agent_cleanup_is_idempotent(session, profile, store):
    v = make_agent_video(session, profile, store)
    make_clip(session, v, store, render_age_days=31)
    cleanup(session, enqueue(session, TaskKind.CLEANUP))
    task = enqueue(session, TaskKind.CLEANUP)
    cleanup(session, task)
    assert task.payload["agent_sources_deleted"] == 0 and task.payload["agent_clips_deleted"] == 0


@pytest.fixture
def admin_email(monkeypatch):
    from clipfactory.settings import get_settings
    monkeypatch.setenv("CF_ADMIN_EMAIL", "admin@clipy.fr")
    get_settings.cache_clear()
    yield
    get_settings.cache_clear()


def test_storage_alert_above_threshold(session, store, admin_email, monkeypatch):
    from clipfactory.db.models import EmailOutbox
    from clipfactory.pipeline.cleanup import check_storage_size
    from clipfactory.settings import get_settings
    store.put_bytes("videos/1/source.mp4", b"x" * 2000)
    monkeypatch.setenv("CF_STORAGE_ALERT_GB", str(1000 / 1e9))
    get_settings.cache_clear()
    assert check_storage_size(session) == 2000
    [mail] = session.query(EmailOutbox).filter_by(template="admin_alert").all()
    assert mail.context["kind"] == "storage_size"
    check_storage_size(session)                               # limitée : une alerte par jour
    assert session.query(EmailOutbox).filter_by(template="admin_alert").count() == 1


def test_no_storage_alert_below_threshold(session, store, admin_email):
    from clipfactory.db.models import EmailOutbox
    store.put_bytes("videos/1/source.mp4", b"x" * 2000)
    task = enqueue(session, TaskKind.CLEANUP)
    cleanup(session, task)
    assert task.payload["storage_bytes"] >= 2000
    assert session.query(EmailOutbox).filter_by(template="admin_alert").count() == 0
