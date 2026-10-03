"""Vérifications communes : aucun débordement horizontal, aucune violation axe (WCAG 2.1 AA)."""
from axe_playwright_python.sync_playwright import Axe

_axe = Axe()

OVERFLOW_JS = """() => {
  const vw = document.documentElement.clientWidth;
  const out = [];
  if (document.documentElement.scrollWidth > vw) out.push(`page: scrollWidth ${document.documentElement.scrollWidth} > ${vw}`);
  for (const el of document.body.querySelectorAll('*')) {
    if (el.closest('[data-scroll-x]')) continue;
    const s = getComputedStyle(el);
    if (s.display === 'none' || s.visibility === 'hidden' || s.position === 'fixed') continue;
    const r = el.getBoundingClientRect();
    if (r.width === 0 || r.height === 0) continue;
    if (r.right > vw + 1 || r.left < -1) out.push(`${el.tagName.toLowerCase()}.${(el.className||'').toString().slice(0,60)} [${Math.round(r.left)}, ${Math.round(r.right)}]`);
  }
  return out.slice(0, 10);
}"""


def assert_no_overflow(page) -> None:
    problems = page.evaluate(OVERFLOW_JS)
    assert not problems, "débordement : " + " | ".join(problems)


def assert_axe_clean(page) -> None:
    results = _axe.run(page, options={"runOnly": {"type": "tag", "values": ["wcag2a", "wcag2aa", "wcag21a", "wcag21aa"]}})
    violations = results.response["violations"]
    assert not violations, "axe : " + " | ".join(
        f"{v['id']} ({len(v['nodes'])}) {v['nodes'][0]['target']}" for v in violations)
