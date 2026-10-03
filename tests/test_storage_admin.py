from clipfactory.db.models import Clip, Moment, Render, Template, Video
from clipfactory.storage_admin import migrate


def seed(session, profile, data_dir):
    v = Video(profile_id=profile.id, sha256="abc", state="done")
    session.add(v)
    session.flush()
    m = Moment(video_id=v.id, start_s=0, end_s=5, score=8, hook="h", reason="", title_idea="t", flags=[],
               selected=True, prompt_version="v")
    c = Clip(video_id=v.id, moment=m, start_s=0, end_s=5, state="to_review")
    session.add(c)
    session.flush()
    vd = data_dir / "videos" / str(v.id)
    cd = vd / "clips" / str(c.id)
    files = {vd / "source.mp4": b"src", vd / "transcript.json": b"{}", vd / "speakers.npy": b"npy",
             cd / "plan.json": b"{}", cd / "renders" / "classic.mp4": b"mp4", cd / "subs-classic.ass": b"ass",
             cd / "qa.png": b"png", cd / "thumb.jpg": b"jpg", cd / "assets" / "a.png": b"a",
             cd / "debug-classic.mp4": b"dbg", cd / "sfx-classic.wav": b"wav", cd / ".x.tmp.mp4": b"tmp",
             vd / "tmpabc" / "dl.mp4": b"partiel"}
    for path, data in files.items():
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)
    c.plan_path = str(cd / "plan.json")
    tpl = session.query(Template).filter_by(name="classic").one()
    session.add(Render(clip_id=c.id, template_id=tpl.id, path=str(cd / "renders" / "classic.mp4"), duration_s=5,
                       size_bytes=3))
    session.commit()
    return v, c


def test_migrate_copies_converts_and_checks(session, profile, data_dir, store):
    v, c = seed(session, profile, data_dir)
    report = migrate(session, data_dir)
    prefix = f"videos/{v.id}/"
    assert sorted(store.list_keys(prefix)) == sorted(prefix + k for k in (
        "source.mp4", "transcript.json", "speakers.npy", f"clips/{c.id}/plan.json",
        f"clips/{c.id}/renders/classic.mp4", f"clips/{c.id}/subs-classic.ass", f"clips/{c.id}/qa.png",
        f"clips/{c.id}/thumb.jpg", f"clips/{c.id}/assets/a.png"))           # ni debug, ni sfx, ni temporaires
    session.expire_all()
    assert session.get(Clip, c.id).plan_path == f"{prefix}clips/{c.id}/plan.json"
    assert session.query(Render).one().path == f"{prefix}clips/{c.id}/renders/classic.mp4"
    assert (report.copied, report.converted, report.missing) == (9, 2, [])
    assert (data_dir / "videos" / str(v.id) / "source.mp4").exists()          # data/ n'est pas modifié


def test_migrate_is_resumable_and_lists_missing(session, profile, data_dir, store):
    v, c = seed(session, profile, data_dir)
    migrate(session, data_dir)
    again = migrate(session, data_dir)
    assert (again.copied, again.skipped) == (0, 9)
    store.delete(f"videos/{v.id}/clips/{c.id}/renders/classic.mp4")
    (data_dir / "videos" / str(v.id) / "clips" / str(c.id) / "renders" / "classic.mp4").unlink()
    assert migrate(session, data_dir).missing == [f"videos/{v.id}/clips/{c.id}/renders/classic.mp4"]


def test_dry_run_changes_nothing(session, profile, data_dir, store):
    v, c = seed(session, profile, data_dir)
    report = migrate(session, data_dir, dry_run=True)
    assert report.copied == 9 and list(store.list_keys("videos/")) == []
    session.expire_all()
    assert session.get(Clip, c.id).plan_path.startswith("/")


def test_with_debug_copies_debug_videos(session, profile, data_dir, store):
    v, c = seed(session, profile, data_dir)
    migrate(session, data_dir, with_debug=True)
    assert store.exists(f"videos/{v.id}/clips/{c.id}/debug-classic.mp4")
