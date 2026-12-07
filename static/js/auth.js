/*
 * Nuage Libre: session (v0.6): login screen, account menu, password change.
 *
 * Where is the session token? In an HttpOnly cookie set by the server
 * (POST /api/auth/login). This script NEVER sees the token: JavaScript
 * cannot read an HttpOnly cookie, which is the point (an XSS flaw could not
 * steal the session, see app/modules/users/router_auth.py). The browser attaches the
 * cookie to every request by itself, including the download links and the
 * file previews of js/files.js. So this script only:
 *
 *   1. asks the server who is signed in (GET /api/auth/me) and switches the
 *      page between the login screen and the workspace (<html data-auth>);
 *   2. sends the login form, signs out, changes the password;
 *   3. notices when the session ends while the page is open (expired after
 *      12 hours, password changed on another device, account deactivated)
 *      and shows the login screen again.
 *
 * Other scripts wait for a signed-in session before loading any data:
 *
 *     window.NuageAuth.ready.then((user) => { ...load conversations... });
 *
 * `ready` is a Promise resolved once, with the account
 * ({id, username, display_name, role}), when the first session opens.
 *
 * Security: names typed by people (display names, usernames) are always
 * inserted with textContent (see the rules at the top of js/app.js).
 */
(() => {
  'use strict';

  const $ = (id) => document.getElementById(id);
  const root = document.documentElement;
  const cloneTemplate = (id) => $(id).content.firstElementChild.cloneNode(true);

  const loginForm = $('login-form');
  const usernameInput = $('login-username');
  const passwordInput = $('login-password');
  const loginError = $('login-error');
  const loginNotice = $('login-notice');
  const loginSubmit = $('login-submit');
  const accountBtn = $('account-btn');
  const accountMenu = $('account-menu');

  // "pending" -> "signed-in" | "signed-out". "ended" = was signed in, the
  // session ended while the page was open (the page then reloads after the
  // next login, so that no data of the previous session stays in memory).
  let state = 'pending';
  let resolveReady;
  const ready = new Promise((resolve) => { resolveReady = resolve; });

  /** Human message from a FastAPI error body: {"detail": "..."} or, for a
   *  422, {"detail": [{"msg": "Value error, ...", ...}]}. */
  function errorMessage(body, status) {
    const detail = body && body.detail;
    if (typeof detail === 'string') return detail;
    if (Array.isArray(detail) && detail.length && typeof detail[0].msg === 'string') {
      return detail[0].msg.replace(/^Value error, /, '');
    }
    return `Something went wrong (HTTP ${status}). Please try again.`;
  }

  // ------------------------------------------------------ session ended
  /*
   * One interception point for the whole page: every fetch() of the other
   * scripts goes through this wrapper. A 401 from our own API while the
   * user is signed in means the session is over: the login screen comes
   * back, instead of every panel showing its own "could not load" error.
   * (Uploads use XMLHttpRequest: js/files.js calls sessionEnded() itself.)
   */
  const nativeFetch = window.fetch.bind(window);
  window.fetch = async (input, init) => {
    const response = await nativeFetch(input, init);
    if (response.status === 401 && state === 'signed-in') {
      const url = new URL(input instanceof Request ? input.url : String(input), location.href);
      if (url.origin === location.origin && url.pathname.startsWith('/api/')) sessionEnded();
    }
    return response;
  };

  function sessionEnded() {
    if (state !== 'signed-in') return;
    state = 'ended';
    for (const dialog of document.querySelectorAll('dialog[open]')) dialog.close();
    showLogin('Your session has ended. Sign in again to pick up where you left off.');
  }

  // ------------------------------------------------------------- screens
  function showLogin(notice = '') {
    if (state !== 'ended') state = 'signed-out';
    closeMenu();
    root.dataset.auth = 'signed-out';
    loginNotice.textContent = notice;
    loginNotice.hidden = !notice;
    (usernameInput.value ? passwordInput : usernameInput).focus();
  }

  function signedIn(user) {
    state = 'signed-in';
    window.NuageAuth.user = user;

    const isAdmin = user.role === 'admin';
    const roleLabel = isAdmin ? 'Admin' : 'Member';
    $('account-avatar').textContent = (user.display_name.trim()[0] || '?');
    $('account-name').textContent = user.display_name;
    $('account-username').textContent = user.username;
    $('password-username').value = user.username;
    const badge = $('account-role');
    badge.textContent = roleLabel;
    badge.dataset.role = user.role;
    // On a phone only the pebble is visible: its accessible name says it all.
    accountBtn.setAttribute('aria-label', `Account: ${user.display_name}, ${roleLabel}`);
    $('manage-users-btn').hidden = !isAdmin;

    root.dataset.auth = 'signed-in';
    resolveReady(user);
  }

  async function boot() {
    try {
      const response = await nativeFetch('/api/auth/me', { cache: 'no-store' });
      if (response.ok) {
        signedIn(await response.json());
        return;
      }
      showLogin();
    } catch {
      showLogin('The server cannot be reached right now. Check that Nuage Libre is running, then try again.');
    }
  }

  // --------------------------------------------------------------- login
  function setLoginError(message) {
    loginError.textContent = message;
    loginError.hidden = !message;
    passwordInput.setAttribute('aria-invalid', String(Boolean(message)));
  }

  loginForm.addEventListener('submit', async (event) => {
    event.preventDefault();
    const username = usernameInput.value.trim();
    const password = passwordInput.value;
    if (!username || !password) {
      setLoginError('Enter your username and your password.');
      (username ? passwordInput : usernameInput).focus();
      return;
    }

    setLoginError('');
    loginSubmit.disabled = true;
    loginSubmit.textContent = 'Signing in…';
    try {
      const response = await nativeFetch('/api/auth/login', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ username, password }),
      });
      const body = await response.json().catch(() => null);
      if (response.ok) {
        passwordInput.value = '';
        if (state === 'ended') {
          // The page still holds the previous session's conversations and
          // files: start again from a clean page.
          location.reload();
          return;
        }
        signedIn(body);
        return;
      }
      // 401 and 422 (e.g. a 200-character username) get the same answer:
      // the screen must not reveal which usernames exist.
      setLoginError(response.status === 401 || response.status === 422
        ? 'Wrong username or password. Check them and try again.'
        : errorMessage(body, response.status));
      passwordInput.select();
      passwordInput.focus();
    } catch {
      setLoginError('The server cannot be reached. Check your connection (Tailscale) and try again.');
    } finally {
      loginSubmit.disabled = false;
      loginSubmit.textContent = 'Sign in';
    }
  });

  // Show / hide a password (aria-pressed = "the password is shown").
  for (const reveal of document.querySelectorAll('.js-reveal')) {
    reveal.addEventListener('click', () => {
      const input = $(reveal.getAttribute('aria-controls'));
      const show = input.type === 'password';
      input.type = show ? 'text' : 'password';
      reveal.setAttribute('aria-pressed', String(show));
      const label = show ? 'Hide password' : 'Show password';
      reveal.setAttribute('aria-label', label);
      reveal.title = label;
      input.focus();
    });
  }

  // -------------------------------------------------------- account menu
  function openMenu() {
    accountMenu.hidden = false;
    accountBtn.setAttribute('aria-expanded', 'true');
  }

  function closeMenu({ focusButton = false } = {}) {
    if (accountMenu.hidden) return;
    accountMenu.hidden = true;
    accountBtn.setAttribute('aria-expanded', 'false');
    if (focusButton) accountBtn.focus();
  }

  accountBtn.addEventListener('click', () => {
    if (accountMenu.hidden) {
      openMenu();
      accountMenu.querySelector('.menu-item:not([hidden])').focus();
    } else {
      closeMenu();
    }
  });
  // Every action closes the menu (the dialog it opens takes the focus).
  accountMenu.addEventListener('click', (event) => {
    if (event.target.closest('.menu-item')) closeMenu();
  });
  // Escape, a click elsewhere or the focus leaving the menu close it:
  // keyboard users are never stuck in it.
  document.addEventListener('keydown', (event) => {
    if (event.key === 'Escape' && !accountMenu.hidden) closeMenu({ focusButton: true });
  });
  document.addEventListener('pointerdown', (event) => {
    if (!event.target.closest('#account')) closeMenu();
  });
  $('account').addEventListener('focusout', (event) => {
    if (event.relatedTarget && !$('account').contains(event.relatedTarget)) closeMenu();
  });

  // ------------------------------------------------------------- sign out
  $('logout-btn').addEventListener('click', async () => {
    try {
      await nativeFetch('/api/auth/logout', { method: 'POST' });
    } catch { /* the cookie expires by itself; reload anyway */ }
    // A fresh page: nothing of this session stays in memory or in the DOM
    // (conversations, file list, current folder in the address).
    location.replace('/');
  });

  // -------------------------------------------------------------- dialogs
  // Close buttons get their icon here (no innerHTML: cloned templates).
  for (const button of document.querySelectorAll('.dialog-close')) {
    button.appendChild(cloneTemplate('icon-close'));
  }
  for (const dialog of document.querySelectorAll('dialog.dialog')) {
    dialog.addEventListener('click', (event) => {
      if (event.target.closest('[data-close]')) dialog.close();
    });
    // The menu item that opened it is hidden now: give the focus back to
    // the account button (WAI-ARIA dialog pattern).
    dialog.addEventListener('close', () => {
      if (state === 'signed-in') accountBtn.focus();
    });
  }

  // ------------------------------------------------------ change password
  const passwordDialog = $('password-dialog');
  const passwordForm = $('password-form');
  const currentPassword = $('current-password');
  const newPassword = $('new-password');
  const confirmPassword = $('confirm-password');
  const passwordError = $('password-error');
  const passwordDone = $('password-done');
  const passwordSubmit = $('password-submit');
  const MIN_PASSWORD_LENGTH = 12; // same rule as app/modules/users/policy.py

  function setPasswordError(message, field = null) {
    passwordError.textContent = message;
    passwordError.hidden = !message;
    for (const input of [currentPassword, newPassword, confirmPassword]) {
      input.setAttribute('aria-invalid', String(input === field));
    }
    if (field) field.focus();
  }

  $('change-password-btn').addEventListener('click', () => {
    passwordForm.reset();
    setPasswordError('');
    passwordDone.hidden = true;
    passwordDialog.showModal();
    currentPassword.focus();
  });

  passwordForm.addEventListener('submit', async (event) => {
    event.preventDefault();
    passwordDone.hidden = true;
    // Checked here for an immediate answer; the server checks again.
    if (!currentPassword.value) return setPasswordError('Enter your current password.', currentPassword);
    if (newPassword.value.length < MIN_PASSWORD_LENGTH) {
      return setPasswordError(`The new password must be at least ${MIN_PASSWORD_LENGTH} characters long.`, newPassword);
    }
    if (newPassword.value !== confirmPassword.value) {
      return setPasswordError('The two new passwords are different.', confirmPassword);
    }

    setPasswordError('');
    passwordSubmit.disabled = true;
    try {
      const response = await fetch('/api/auth/password', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ current_password: currentPassword.value, new_password: newPassword.value }),
      });
      if (response.ok) {
        passwordForm.reset();
        passwordDone.textContent = 'Done: your password is changed, and your other devices are signed out.';
        passwordDone.hidden = false;
      } else if (response.status !== 401) {
        const body = await response.json().catch(() => null);
        setPasswordError(errorMessage(body, response.status), response.status === 400 ? currentPassword : newPassword);
      }
    } catch {
      setPasswordError('The server cannot be reached. Please try again.');
    } finally {
      passwordSubmit.disabled = false;
    }
  });

  window.NuageAuth = { ready, user: null, sessionEnded, errorMessage };
  boot();
})();
