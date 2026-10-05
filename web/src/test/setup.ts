// Polyfills jsdom requis par Radix (menus, infobulles, listes déroulantes).
class ResizeObserverStub {
  observe() {}
  unobserve() {}
  disconnect() {}
}
globalThis.ResizeObserver ??= ResizeObserverStub as unknown as typeof ResizeObserver;
// framer-motion (apparitions de l'accueil à l'arrivée dans l'écran)
class IntersectionObserverStub {
  root = null; rootMargin = ""; thresholds = [];
  observe() {}
  unobserve() {}
  disconnect() {}
  takeRecords() { return []; }
}
globalThis.IntersectionObserver ??= IntersectionObserverStub as unknown as typeof IntersectionObserver;

if (typeof window !== "undefined") {
  const proto = window.HTMLElement.prototype;
  proto.hasPointerCapture ??= () => false;
  proto.setPointerCapture ??= () => {};
  proto.releasePointerCapture ??= () => {};
  proto.scrollIntoView ??= () => {};
  if (!window.PointerEvent) {
    // jsdom n'a pas PointerEvent : MouseEvent suffit pour button/ctrlKey
    window.PointerEvent = class extends MouseEvent {} as unknown as typeof PointerEvent;
  }
  window.matchMedia ??= ((query: string) => ({
    matches: false, media: query, onchange: null,
    addEventListener() {}, removeEventListener() {}, addListener() {}, removeListener() {}, dispatchEvent: () => false,
  })) as unknown as typeof window.matchMedia;
}
