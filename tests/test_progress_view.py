from datetime import datetime, timedelta, timezone

import pytest

from clipfactory import progress_view as pv


def test_eta_uses_defaults_and_never_negative(session):
    pv._cache.clear()
    refs = pv.reference_s(session)                         # historique vide : valeurs par défaut
    assert refs["render"] == 58
    now = datetime.now(timezone.utc)
    # rendu commencé il y a 10 min (bien au-delà de la référence) : au moins 10 % de la référence, puis la QA
    assert pv.remaining_s(refs, "render", now - timedelta(minutes=10), now) == pytest.approx(58 * 0.1 + 15)
    assert pv.remaining_s(refs, None, None, now) == sum(refs[k] for k in pv.CHAIN)
    assert pv.remaining_s(refs, "ingest_remote", None, now) == pytest.approx(sum(refs[k] for k in pv.CHAIN))
    assert pv.preanalysis_rate(session) == pv.DEFAULT_RATE
