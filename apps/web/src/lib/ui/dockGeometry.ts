/**
 * Keeps the published geometry current for as long as the caller's reactive
 * scope lives: the dock/column resize, the main column scrolls, and the
 * viewport resizes all re-measure. Returns the cleanup that also removes the
 * published properties, so a destroyed shell never leaves stale toast bands.
 */
export function observeDockGeometry(
  root: HTMLElement,
  dock: HTMLElement,
  column: HTMLElement,
  topbar: HTMLElement | null,
): () => void {
  const update = () =>
    publishDockGeometry(root, dock.getBoundingClientRect(), column.getBoundingClientRect(), topbar, innerHeight);
  update();
  const observer = new ResizeObserver(update);
  observer.observe(dock);
  observer.observe(column);
  // At <=480px the main column itself scrolls; the dock's viewport top (and
  // therefore the toast band) changes without a resize.
  column.addEventListener('scroll', update, { passive: true });
  window.addEventListener('resize', update);
  return () => {
    observer.disconnect();
    column.removeEventListener('scroll', update);
    window.removeEventListener('resize', update);
    root.style.removeProperty('--main-column-center');
    root.style.removeProperty('--toast-top');
    root.style.removeProperty('--toast-bottom');
    delete root.dataset.toastReady;
  };
}

/**
 * Publishes the measured dock/main-column geometry consumed by the floating
 * change toast (`ChangeToast.svelte`).
 *
 * The toast never overlaps the dock: it sits 12px above the dock's top, and is
 * hidden entirely when that leaves less than 40px of usable band.
 *
 * Returns false, and leaves the toast hidden, when the dock has no rendered
 * box (e.g. `display: none`): such a dock reports top 0, which would place the
 * toast off-screen.
 */
export function publishDockGeometry(
  root: HTMLElement,
  dockRect: DOMRect,
  columnRect: DOMRect,
  topbar: HTMLElement | null,
  viewportHeight: number,
): boolean {
  if (!(dockRect.height > 0 && columnRect.width > 0)) {
    delete root.dataset.toastReady;
    return false;
  }

  // The topbar lives inside the scrolling main column on short viewports, so
  // measure where its bottom edge is now, not its static height.
  const measuredTopbar = topbar?.getBoundingClientRect();
  const topbarEdge = measuredTopbar && measuredTopbar.height > 0 ? Math.max(0, measuredTopbar.bottom) : 68;
  const toastTop = topbarEdge + 8;
  const centre = columnRect.left + columnRect.width / 2;

  const show = (bottom: number) => {
    root.style.setProperty('--main-column-center', `${centre}px`);
    root.style.setProperty('--toast-top', `${toastTop}px`);
    root.style.setProperty('--toast-bottom', `${bottom}px`);
    root.dataset.toastReady = 'true';
    return true;
  };

  // The dock is entirely below the viewport: sit at the viewport bottom edge.
  if (dockRect.top >= viewportHeight) return show(12);

  // Keep the full 12px gap above the dock; never clamp the toast into it.
  const band = dockRect.top - 12 - toastTop;
  if (band < 40) {
    delete root.dataset.toastReady;
    return false;
  }

  return show(viewportHeight - dockRect.top + 12);
}
