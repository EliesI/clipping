"""E-mails par lot (E3) : « clips prêts » une seule fois quand tous les passages d'une vidéo sont finis, « moments
prêts » à la fin de la pré-analyse."""
import threading

from clipfactory.db.models import AppUser, Clip, ClipState, EmailOutbox, Moment, Video, VideoState
from clipfactory.notifications import video_finished


def _user(s, notify=True):
    u = AppUser(email="a@example.com", username="alex", password_hash="x", notify_clips_ready=notify)
    s.add(u)
    s.flush()
    return u


def _clip(s, video, state=ClipState.TO_REVIEW):
    m = Moment(video_id=video.id, start_s=0, end_s=30, score=8, hook="", reason="", title_idea="t", flags=[],
               selected=True, prompt_version="v")
    s.add(m)
    s.flush()
    s.add(Clip(video_id=video.id, moment_id=m.id, start_s=0, end_s=30, state=state))
    s.flush()


def _lot(s, profile, user, states, with_clips=(VideoState.DONE,)):
    parent = Video(url="https://www.youtube.com/watch?v=p", profile_id=profile.id, owner_id=user.id,
                   state=VideoState.DONE, title="Ma rediff")
    s.add(parent)
    s.flush()
    kids = []
    for st in states:
        k = Video(url=parent.url, profile_id=profile.id, owner_id=user.id, parent_id=parent.id, passage=True,
                  state=st)
        s.add(k)
        s.flush()
        if st in with_clips:
            _clip(s, k)
        kids.append(k)
    return parent, kids


def _mails(s, template="clips_ready"):
    return s.query(EmailOutbox).filter(EmailOutbox.template == template).all()


def test_one_mail_when_whole_lot_finished(session, profile):
    u = _user(session)
    parent, kids = _lot(session, profile, u, [VideoState.DONE, VideoState.PROCESSING, VideoState.DONE])
    assert not video_finished(session, kids[0])          # un passage encore en cours
    kids[1].state = VideoState.FAILED                    # échec définitif d'un passage : le lot part quand même
    assert video_finished(session, kids[1])
    assert not video_finished(session, kids[2])          # déjà notifié
    (m,) = _mails(session)
    assert str(m.context["count"]) == "2" and m.context["title"] == "Ma rediff"
    assert parent.notified_at is not None and all(k.notified_at is not None for k in kids)


def test_lot_all_failed_sends_nothing(session, profile):
    u = _user(session)
    _, kids = _lot(session, profile, u, [VideoState.FAILED, VideoState.NO_CLIPS])
    assert not video_finished(session, kids[1])
    assert _mails(session) == []


def test_orphan_lot_sends_nothing(session, profile):
    u = _user(session)
    parent, kids = _lot(session, profile, u, [VideoState.DONE])
    parent.owner_id = None
    kids[0].owner_id = None
    assert not video_finished(session, kids[0])
    assert _mails(session) == []


def test_short_video_unchanged(session, profile):
    u = _user(session)
    v = Video(url="https://www.youtube.com/watch?v=s", profile_id=profile.id, owner_id=u.id, state=VideoState.DONE)
    session.add(v)
    session.flush()
    _clip(session, v)
    assert video_finished(session, v)
    assert not video_finished(session, v)
    assert len(_mails(session)) == 1


def test_two_passages_finishing_together_send_one_mail(sf, profile):
    with sf() as s:
        u = _user(s)
        _, kids = _lot(s, profile, u, [VideoState.PROCESSING, VideoState.PROCESSING],
                       with_clips=(VideoState.PROCESSING,))
        ids = [k.id for k in kids]
        s.commit()
    barrier = threading.Barrier(2)
    errors = []

    def finish(kid_id):
        try:
            with sf() as s:
                kid = s.get(Video, kid_id)
                kid.state = VideoState.DONE
                s.flush()
                barrier.wait()
                video_finished(s, kid)
                s.commit()
        except Exception as e:  # noqa: BLE001
            errors.append(e)

    threads = [threading.Thread(target=finish, args=(i,)) for i in ids]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert errors == []
    with sf() as s:
        assert len(_mails(s)) == 1


def _search(s, profile, user):
    v = Video(url="https://www.youtube.com/watch?v=r", profile_id=profile.id, owner_id=user.id,
              state=VideoState.PREANALYZING, title="Ma rediff", preanalysis_s=1800)
    s.add(v)
    s.flush()
    return v


def test_moments_ready_mail_links_to_choice_screen(session, profile):
    from clipfactory.notifications import moments_ready
    u = _user(session)
    v = _search(session, profile, u)
    assert moments_ready(session, v, 3)
    (m,) = _mails(session, "moments_ready")
    assert m.context["link"].endswith(f"/app/videos/{v.id}/moments") and str(m.context["count"]) == "3"


def test_moments_ready_respects_setting(session, profile):
    from clipfactory.notifications import moments_ready
    u = _user(session, notify=False)
    assert not moments_ready(session, _search(session, profile, u), 3)
    assert _mails(session, "moments_ready") == []


def test_no_proposal_no_moments_mail(session, profile, monkeypatch):
    from clipfactory.db.models import Task, TaskKind
    from clipfactory.pipeline import preanalyze
    monkeypatch.setattr(preanalyze.credits, "refund", lambda *a, **k: None)
    u = _user(session)
    v = _search(session, profile, u)
    task = Task(kind=TaskKind.PREANALYZE, video_id=v.id, payload={})
    session.add(task)
    session.flush()
    preanalyze.apply_result(session, task, {"proposals": [], "missing": [], "input_tokens": 0, "output_tokens": 0,
                                            "brain_backend": "x", "brain_model": "m", "prompt_version": "v",
                                            "source_key": None})
    assert v.state == VideoState.NO_CLIPS and _mails(session, "moments_ready") == []


def test_orphan_passage_sends_nothing(session, profile):
    """Vidéo d'origine supprimée : les passages restants ne deviennent pas des sources courtes (un e-mail chacun)."""
    u = _user(session)
    v = Video(url="https://www.youtube.com/watch?v=o", profile_id=profile.id, owner_id=u.id, passage=True,
              state=VideoState.DONE)
    session.add(v)
    session.flush()
    _clip(session, v)
    assert not video_finished(session, v)
    assert _mails(session) == [] and v.notified_at is not None


def test_clip_still_analyzing_is_not_counted(session, profile):
    """Passage en échec (métadonnées) dont le clip tourne encore : ce clip n'est pas compté prêt."""
    u = _user(session)
    _, kids = _lot(session, profile, u, [VideoState.DONE, VideoState.FAILED], with_clips=(VideoState.DONE,))
    _clip(session, kids[1], state=ClipState.ANALYZING)
    assert video_finished(session, kids[1])
    (m,) = _mails(session)
    assert str(m.context["count"]) == "1"


def test_proposals_carry_the_algo_version(session, profile, monkeypatch):
    from clipfactory.db.models import Task, TaskKind
    from clipfactory.moments.propose import Proposal
    from clipfactory.pipeline import preanalyze
    u = _user(session)
    v = _search(session, profile, u)
    task = Task(kind=TaskKind.PREANALYZE, video_id=v.id, payload={})
    session.add(task)
    session.flush()
    base = {"missing": [], "input_tokens": 0, "output_tokens": 0, "brain_backend": "x", "brain_model": "m",
            "prompt_version": "v", "source_key": None}
    prop = Proposal(start=10, end=40, score=8, title="t", reason="r", reasons=[], prechecked=True, opus=True)
    from dataclasses import asdict
    preanalyze.apply_result(session, task, {**base, "proposals": [asdict(prop)], "algo": "p|c|r"})
    assert session.query(Moment).filter_by(video_id=v.id).one().algo == "p|c|r"
