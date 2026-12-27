"""Page-side helpers for the browser running inside the child session.

The game page is driven by Playwright over CDP from the host, while the user's real
mouse and keyboard live in the host session. Two things make the cloud game stop
accepting automation input although Playwright keeps sending it:

- the page receives ``mouseleave``/``mouseout`` (a real cursor in the child session
  moved off the canvas, the browser window was minimized/restored, or the RDP view
  reconnected) and closes its "pointer is inside" gate;
- Chromium drops real pointer lock when the window loses OS focus, without the page
  calling ``exitPointerLock``, so the game waits for a click to lock again.

``INSTALL_JS`` is evaluated in the page each time the host attaches. It only records
state: an involuntary loss of pointer lock, the last synthetic mouse position and
stray leave events. While a task is running (``setActive(true)``) it also restores the
pointer-inside state after a stray leave by dispatching enter events at the
automation's last mouse position. Pointer lock is re-requested from the host with a
CDP user gesture (``BrowserInteraction.reacquire_pointer_lock``), which a page script
alone cannot do.
"""

INSTALL_JS = '''() => {
  if (window.__okChildSessionGuard) return true;
  const state = {
    active: false,
    selfExitAt: 0,
    lastLockedAt: 0,
    involuntaryUnlockAt: 0,
    mouseLeaveAt: 0,
    blurAt: 0,
    enterDispatched: 0,
    lastX: 800,
    lastY: 450,
  };
  const dispatchEnter = (x, y) => {
    const el = document.elementFromPoint(x, y) || document.querySelector('canvas, video') || document.body;
    if (!el) return false;
    const base = {view: window, cancelable: true, clientX: x, clientY: y};
    try {
      el.dispatchEvent(new PointerEvent('pointerenter', Object.assign(
        {pointerType: 'mouse', isPrimary: true, bubbles: false}, base)));
      el.dispatchEvent(new PointerEvent('pointerover', Object.assign(
        {pointerType: 'mouse', isPrimary: true, bubbles: true}, base)));
    } catch (e) {}
    el.dispatchEvent(new MouseEvent('mouseenter', Object.assign({bubbles: false}, base)));
    el.dispatchEvent(new MouseEvent('mouseover', Object.assign({bubbles: true}, base)));
    el.dispatchEvent(new MouseEvent('mousemove', Object.assign({bubbles: true}, base)));
    state.enterDispatched += 1;
    state.mouseLeaveAt = 0;
    return true;
  };
  let reenterTimer = 0;
  const rememberLeave = () => {
    state.mouseLeaveAt = Date.now();
    if (!state.active || reenterTimer) return;
    // The automation's synthetic pointer is still on the page; put the page back into
    // its "pointer inside" state shortly after a stray leave from the real cursor.
    reenterTimer = setTimeout(() => {
      reenterTimer = 0;
      if (state.active) dispatchEnter(state.lastX, state.lastY);
    }, 100);
  };
  window.__okChildSessionGuard = {
    state: state,
    setActive(on) {
      state.active = !!on;
      if (!state.active) {
        state.involuntaryUnlockAt = 0;
        state.mouseLeaveAt = 0;
        state.blurAt = 0;
      }
      return state.active;
    },
    info() {
      return {
        active: state.active,
        hasFocus: document.hasFocus(),
        locked: !!document.pointerLockElement,
        lastLockedAt: state.lastLockedAt,
        involuntaryUnlockAt: state.involuntaryUnlockAt,
        mouseLeaveAt: state.mouseLeaveAt,
        blurAt: state.blurAt,
        enterDispatched: state.enterDispatched,
      };
    },
    clearInvoluntary() { state.involuntaryUnlockAt = 0; },
    dispatchEnter: dispatchEnter,
  };
  const origExit = Document.prototype.exitPointerLock;
  Document.prototype.exitPointerLock = function () {
    state.selfExitAt = Date.now();
    return origExit.apply(this, arguments);
  };
  document.addEventListener('pointerlockchange', () => {
    if (document.pointerLockElement) {
      state.lastLockedAt = Date.now();
      state.involuntaryUnlockAt = 0;
    } else if (state.lastLockedAt && Date.now() - state.selfExitAt > 800) {
      // Dropped by the browser (window lost focus / minimized) rather than by the page.
      state.involuntaryUnlockAt = Date.now();
    }
  }, true);
  window.addEventListener('mousemove', (e) => {
    state.lastX = e.clientX;
    state.lastY = e.clientY;
  }, true);
  window.addEventListener('mouseleave', rememberLeave, true);
  window.addEventListener('mouseout', (e) => {
    if (!e.relatedTarget) rememberLeave();
  }, true);
  window.addEventListener('blur', () => { state.blurAt = Date.now(); }, true);
  return true;
}'''

# ``setActive`` + read state in one round trip; argument is whether a task is running.
INFO_JS = '''(active) => {
  const guard = window.__okChildSessionGuard;
  if (!guard) return null;
  guard.setActive(active);
  return guard.info();
}'''

CLEAR_INVOLUNTARY_JS = '''() => {
  const guard = window.__okChildSessionGuard;
  if (guard) guard.clearInvoluntary();
  return true;
}'''
