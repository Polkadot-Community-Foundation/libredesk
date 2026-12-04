/* The menu sheet: opening it, closing it, and the circle it does both in.

   The sheet opens as a circle out of the menu button's own disc and closes
   back into it. Closing runs the same circle backwards, a little quicker, so
   a tap that changes its mind mid-way turns the circle round from where it
   is rather than jumping.

   The circle is painted, not clipped. It is the sheet's own background, a
   radial gradient with a hard edge, and each thing in the sheet fades in
   once the circle has passed over all of it. A clip-path would be less to
   write, but Chrome draws a clipped layer with geometry the size of the
   whole circle rather than of the screen: a mask layer, or a rounded clip,
   twice the radius across. A circle that reaches a phone's far corner from
   its top right is over 4000 device pixels across, and on Android the screen
   stops being redrawn at about that size. The page finishes opening, and
   the screen is left showing the circle short of the corner. Painted, the
   circle is never anything but the sheet's own box, and the open sheet is
   that box with a plain background.

   The frames are set here, one requestAnimationFrame at a time, rather than
   by a keyframe animation. The radius is one custom property that the
   background and every fade are worked out from, and setting it by hand
   needs no registered property and leaves nothing for a browser to run on
   its compositor. */

import { cubicBezier } from './ease.js?v=7307daa8a8b7';

const OPEN_MS = 560;
const CLOSE_MS = 420;
const ease = cubicBezier(0.65, 0, 0.35, 1);

/* The circle's radius in px, as a bare number, so a fade can be worked out
   from it. */
const RADIUS = '--menu-sheet-r';

/* How much further the circle grows, in px, while a thing it has just
   passed over fades in. */
const FADE = 96;

/* How far the farthest corner of `rect` is from the point (x, y): the radius
   at which a circle about that point has all of the rect inside it. */
export function reach(x, y, rect) {
  return Math.hypot(
    Math.max(Math.abs(x - rect.left), Math.abs(x - rect.right)),
    Math.max(Math.abs(y - rect.top), Math.abs(y - rect.bottom)),
  );
}

/* Whether any of `rect` shows inside `box`. A rect with no size, as a
   folded-away element has, shows nowhere. */
export function onShow(rect, box) {
  return rect.right > rect.left && rect.bottom > rect.top
    && rect.right > box.left && rect.left < box.right
    && rect.bottom > box.top && rect.top < box.bottom;
}

/* Where the circle is after `ms` more, from `at`: 0 is shut and 1 is open,
   in time rather than in size. `way` is 1 while opening and -1 while
   closing. */
export function advance(at, way, ms) {
  const next = at + (way * Math.max(0, ms)) / (way > 0 ? OPEN_MS : CLOSE_MS);
  return Math.min(1, Math.max(0, next));
}

/* The radius at `at`, between the button's `from` and the sheet's `to`. */
export function radius(at, from, to) {
  return from + (to - from) * ease(at);
}

/* `sheet` is the popover, `opener` the menu button and `closer` the sheet's
   own close button, which sits where the opener is. Whatever in the sheet
   carries data-menu-item fades in behind the circle; the close button does
   not, being what the circle opens out of. `beforeShow` runs before each
   opening, for a sheet that fills itself in late. */
export function initMenuSheet({ sheet, opener, closer, beforeShow }) {
  const reduce = matchMedia('(prefers-reduced-motion: reduce)');
  const wide = matchMedia('(min-width: 901px)');
  const popover = typeof sheet.showPopover === 'function';

  let open = false;
  let at = 0;          // how far open the circle is, 0 to 1
  let way = 0;         // 1 opening, -1 closing, 0 at rest
  let frame = 0;
  let then = 0;
  let circle = null;   // its two radii and what fades in, while it is drawn

  /* Locking the page takes its scrollbar away where it has a classic one,
     and the whole page, the bar with it, would re-centre into the 15px it
     leaves. So the page is padded by exactly that, and the sheet keeps a
     gutter of the same width, which leaves everything under the circle, and
     everything in the sheet's head, where the bar had it. Phones have
     overlay scrollbars, so there it is all zero. */
  const setPage = (on) => {
    const root = document.documentElement;
    if (on) {
      const gap = innerWidth - root.clientWidth;
      if (gap > 0) {
        root.style.paddingRight = `${gap}px`;
        sheet.dataset.gutter = '';
      }
      root.style.overflow = 'hidden';
    } else {
      root.style.overflow = '';
      root.style.paddingRight = '';
      delete sheet.dataset.gutter;
    }
    /* Everything but the sheet goes inert: every sibling on the way up,
       wherever in the page the sheet sits. */
    for (let node = sheet; node.parentElement && node !== document.body; node = node.parentElement) {
      for (const el of node.parentElement.children) {
        if (el !== node) el.inert = on;
      }
    }
    opener.setAttribute('aria-expanded', String(on));
  };

  /* Sets the circle up at the button. Everything is measured against the
     sheet's own box, which on a phone need not be the window's. The far
     radius reaches the box's farthest corner and the edge's one soft pixel
     beyond it.

     Only what is on show fades: what a long sheet keeps below its fold, or
     folded away, is left as it is. A thing that runs off the sheet's edge
     has a corner the circle never reaches, so it fades in last instead. */
  const draw = () => {
    const button = opener.getBoundingClientRect();
    const box = sheet.getBoundingClientRect();
    const x = button.left + button.width / 2;
    const y = button.top + button.height / 2;
    const to = reach(x, y, box) + 2;
    const ink = getComputedStyle(sheet).backgroundColor;
    const items = [];
    const passed = [];
    for (const el of sheet.querySelectorAll('[data-menu-item]')) {
      const rect = el.getBoundingClientRect();
      if (!onShow(rect, box)) continue;
      items.push(el);
      passed.push(Math.min(reach(x, y, rect), to - FADE));
    }

    sheet.style.background =
      `radial-gradient(circle at ${x - box.left}px ${y - box.top}px, ` +
      `${ink} calc(var(${RADIUS}) * 1px - 1px), transparent calc(var(${RADIUS}) * 1px)) ` +
      'no-repeat border-box';
    items.forEach((el, i) => {
      el.style.opacity = `clamp(0, (var(${RADIUS}) - ${passed[i].toFixed(1)}) / ${FADE}, 1)`;
    });
    return { from: button.width / 2, to, items };
  };

  const paint = () => {
    sheet.style.setProperty(RADIUS, radius(at, circle.from, circle.to).toFixed(2));
  };

  /* Back to the sheet as the stylesheet has it: a plain background, and
     everything in it there. */
  const erase = () => {
    if (!circle) return;
    sheet.style.background = '';
    sheet.style.removeProperty(RADIUS);
    for (const el of circle.items) el.style.opacity = '';
    circle = null;
  };

  const rest = () => {
    cancelAnimationFrame(frame);
    frame = 0;
    way = 0;
  };

  const opened = () => {
    rest();
    erase();
  };

  const closed = () => {
    rest();
    at = 0;
    if (popover) sheet.hidePopover();
    else sheet.classList.remove('is-open');
    erase();
    setPage(false);
  };

  const step = (now) => {
    at = advance(at, way, now - then);
    then = now;
    paint();
    if (way > 0 ? at < 1 : at > 0) {
      frame = requestAnimationFrame(step);
    } else if (way > 0) {
      opened();
    } else {
      closed();
      opener.focus({ preventScroll: true });
    }
  };

  /* Mid-way, only the direction changes: the frames carry on from where
     the circle is. */
  const run = (towards) => {
    way = towards;
    if (frame) return;
    then = performance.now();
    frame = requestAnimationFrame(step);
  };

  const show = () => {
    if (open) return;
    open = true;
    beforeShow?.();

    if (circle) {
      run(1);
      return;
    }
    if (popover) sheet.showPopover();
    else sheet.classList.add('is-open');
    setPage(true);
    closer.focus({ preventScroll: true });
    if (reduce.matches) return;

    at = 0;
    circle = draw();
    paint();
    run(1);
  };

  const hide = (instant = false) => {
    if (!open) return;
    open = false;

    if (instant || reduce.matches) {
      closed();
      opener.focus({ preventScroll: true });
      return;
    }
    if (!circle) {
      at = 1;
      circle = draw();
      paint();
    }
    run(-1);
  };

  /* The buttons' popovertarget opens and closes the sheet with no script at
     all; these take the click over to draw the circle. */
  opener.addEventListener('click', (event) => {
    event.preventDefault();
    show();
  });

  closer.addEventListener('click', (event) => {
    event.preventDefault();
    hide();
  });

  document.addEventListener('keydown', (event) => {
    if (open && event.key === 'Escape') hide();
  });

  /* Past 900 the button is gone, so there is no way to close it. */
  wide.addEventListener('change', (event) => {
    if (event.matches) hide(true);
  });

  /* Back from a page the menu led to: the bfcache brings it back open. */
  addEventListener('pageshow', (event) => {
    if (event.persisted) hide(true);
  });
}
