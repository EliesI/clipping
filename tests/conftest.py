import os

import pytest
from sqlalchemy import create_engine, text
from sqlalchemy.orm import Session, sessionmaker

from clipfactory.settings import get_settings


@pytest.fixture(scope="session")
def engine():
    from clipfactory.db.models import Base

    url = os.environ.get("CF_TEST_DATABASE_URL")
    if not url:
        pytest.skip("CF_TEST_DATABASE_URL non défini")
    eng = create_engine(url)
    Base.metadata.drop_all(eng)
    Base.metadata.create_all(eng)
    yield eng
    Base.metadata.drop_all(eng)


@pytest.fixture
def sf(engine):
    """Fabrique de sessions sur une base vidée avant chaque test."""
    from clipfactory.db.models import Base

    names = ", ".join(t.name for t in Base.metadata.sorted_tables)
    with engine.connect() as conn:
        conn.execute(text(f"TRUNCATE {names} RESTART IDENTITY CASCADE"))
        conn.commit()
    return sessionmaker(engine, expire_on_commit=False)


@pytest.fixture
def session(sf):
    with sf() as s:
        yield s


@pytest.fixture
def store(monkeypatch, tmp_path):
    """Stockage de test : bucket du service `test` (clipy-test…), vidé avant le test ; dossiers de travail jetables."""
    monkeypatch.setenv("CF_WORK_DIR", str(tmp_path / "work"))
    monkeypatch.setenv("CF_CACHE_DIR", str(tmp_path / "cache"))
    monkeypatch.setenv("CF_MIN_FREE_GB", "0")
    get_settings.cache_clear()
    from clipfactory import blobstore
    if not get_settings().s3_bucket.startswith("clipy-test"):
        pytest.fail(f"bucket {get_settings().s3_bucket} refusé : les tests n'écrivent que dans clipy-test…")
    blobstore.ensure_bucket()
    blobstore.delete_prefix("")
    yield blobstore
    get_settings.cache_clear()


@pytest.fixture
def data_dir(monkeypatch, tmp_path, store):
    monkeypatch.setenv("CF_DATA_DIR", str(tmp_path))
    get_settings.cache_clear()
    yield tmp_path
    get_settings.cache_clear()


@pytest.fixture
def profile(session):
    from clipfactory.db.models import Profile, Template

    tpl = Template(name="classic", config={})
    prof = Profile(name="default", template=tpl, platforms=["tiktok", "youtube", "instagram"], rules={})
    session.add(prof)
    session.commit()
    return prof


@pytest.fixture
def video(session, profile):
    from clipfactory.db.models import Video

    v = Video(url="https://www.youtube.com/watch?v=abc", profile_id=profile.id)
    session.add(v)
    session.commit()
    return v
