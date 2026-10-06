from datetime import UTC, datetime

from clipfactory import changelog
from clipfactory.db.models import AppUser
from tests.api.test_videos import account, client, links  # noqa: F401 — fixtures partagées


def test_changelog_file_is_valid_and_newest_first():
    releases = changelog.load().releases
    assert releases and all(r.version.startswith("0.") for r in releases)            # bêta : versions 0.x
    assert [r.date for r in releases] == sorted((r.date for r in releases), reverse=True)
    assert all(r.fr.items and len(r.fr.items) == len(r.en.items) for r in releases)


def test_latest_release_shows_once_then_is_seen(sf, client, links):
    u = account(sf, client)
    last = changelog.latest()
    with sf() as s:                      # compte créé avant la version : elle lui est montrée
        s.get(AppUser, u.id).created_at = datetime(2026, 1, 1, tzinfo=UTC)
        s.commit()
    page = client.get("/me/changelog?locale=en").json()
    assert page["unseen"] is True and page["releases"][0]["version"] == last.version
    assert page["releases"][0]["title"] == last.en.title
    assert client.post("/me/changelog/seen", json={"version": "9.9.9"}).status_code == 422
    assert client.post("/me/changelog/seen", json={"version": last.version}).status_code == 204
    assert client.get("/me/changelog").json()["unseen"] is False


def test_account_created_after_the_release_does_not_get_the_popup():
    last = changelog.latest()
    later = datetime.combine(last.date, datetime.min.time(), tzinfo=UTC).replace(year=last.date.year + 1)
    assert changelog.unseen(None, later) is False
    assert changelog.unseen(None, datetime(2026, 1, 1, tzinfo=UTC)) is True
