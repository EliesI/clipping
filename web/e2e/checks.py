"""Vérifications communes : aucun débordement horizontal, aucune violation axe (WCAG 2.1 AA)."""
from axe_playwright_python.sync_playwright import Axe

_axe = Axe()

OVERFLOW_JS = """() => {
  const vw = document.documentElement.clientWidth;
  const out = [];
  // élément rogné par un parent (overflow hidden/clip) : ne déborde pas à l'écran (décors flous, glissières)
  const clipped = el => { for (let p = el.parentElement; p && p !== document.body; p = p.parentElement) {
    const o = getComputedStyle(p).overflowX; if (o === 'hidden' || o === 'clip') return true; } return false; };
  if (document.documentElement.scrollWidth > vw) out.push(`page: scrollWidth ${document.documentElement.scrollWidth} > ${vw}`);
  for (const el of document.body.querySelectorAll('*')) {
    if (el.closest('[data-scroll-x]') || clipped(el)) continue;
    const s = getComputedStyle(el);
    if (s.display === 'none' || s.visibility === 'hidden' || s.position === 'fixed') continue;
    const r = el.getBoundingClientRect();
    if (r.width === 0 || r.height === 0) continue;
    if (r.right > vw + 1 || r.left < -1) out.push(`${el.tagName.toLowerCase()}.${(el.className||'').toString().slice(0,60)} [${Math.round(r.left)}, ${Math.round(r.right)}]`);
  }
  return out.slice(0, 10);
}"""


def settle(page) -> None:
    """Attend la fin des animations finies (ouverture d'une fenêtre, fondus) : mesurées à mi-course, elles faussent le
    contraste ; les animations sans fin (pulsations) ne sont pas attendues."""
    page.evaluate("""() => Promise.all(document.getAnimations()
        .filter(a => a.effect && a.effect.getTiming().iterations !== Infinity)
        .map(a => a.finished.catch(() => null)))""")


def assert_no_overflow(page) -> None:
    problems = page.evaluate(OVERFLOW_JS)
    assert not problems, "débordement : " + " | ".join(problems)


def assert_axe_clean(page) -> None:
    results = _axe.run(page, options={"runOnly": {"type": "tag", "values": ["wcag2a", "wcag2aa", "wcag21a", "wcag21aa"]}})
    violations = results.response["violations"]
    assert not violations, "axe : " + " | ".join(
        f"{v['id']} ({len(v['nodes'])}) {v['nodes'][0]['target']}" for v in violations)
