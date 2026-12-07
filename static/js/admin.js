/*
 * Nuage Libre: "Manage users" dialog, for administrators (v0.6).
 *
 *   GET   /api/users          list the accounts
 *   POST  /api/users          create an account (temporary password)
 *   PATCH /api/users/{id}     deactivate / reactivate an account
 *
 * The "Manage users" entry of the account menu is only shown to
 * administrators, but hiding a button is NOT a security measure: the
 * server checks the role on every one of these requests (403 for a plain
 * user, app/modules/users/current_user.py: require_admin). This script is only the interface.
 *
 * There is no public sign-up: this dialog is the only way to create an
 * account. The administrator chooses a temporary password (or generates
 * one), gives it to the person by hand, and the person changes it from
 * their own account menu.
 */
(() => {
  'use strict';

  const $ = (id) => document.getElementById(id);
  const cloneTemplate = (id) => $(id).content.firstElementChild.cloneNode(true);

  const dialog = $('users-dialog');
  const listEl = $('user-list');
  const listError = $('users-error');
  const form = $('create-user-form');
  const usernameInput = $('new-username');
  const displayNameInput = $('new-display-name');
  const passwordInput = $('new-user-password');
  const roleSelect = $('new-role');
  const formError = $('create-user-error');
  const formDone = $('create-user-done');
  const submitBtn = $('create-user-submit');

  const USERNAME_RE = /^[a-z0-9][a-z0-9._-]{2,49}$/; // same rule as app/modules/users/policy.py
  const MIN_PASSWORD_LENGTH = 12;
  let me = null;

  const errorMessage = (body, status) => window.NuageAuth.errorMessage(body, status);

  function showListError(message) {
    listError.textContent = message;
    listError.hidden = !message;
  }

  // ----------------------------------------------------------------- list
  function userRow(user) {
    const li = document.createElement('li');
    li.className = `user-row${user.is_active ? '' : ' is-inactive'}`;

    const avatar = document.createElement('span');
    avatar.className = 'avatar';
    avatar.setAttribute('aria-hidden', 'true');
    avatar.textContent = user.display_name.trim()[0] || '?';

    const text = document.createElement('span');
    text.className = 'user-row-text';
    const name = document.createElement('span');
    name.className = 'user-row-name';
    name.textContent = user.display_name;
    const login = document.createElement('span');
    login.className = 'user-row-login';
    login.textContent = `@${user.username}`;
    text.append(name, login);

    const badges = document.createElement('span');
    badges.className = 'user-row-badges';
    const role = document.createElement('span');
    role.className = 'role-badge';
    role.dataset.role = user.role;
    role.textContent = user.role === 'admin' ? 'Admin' : 'Member';
    const status = document.createElement('span');
    status.className = `status-badge${user.is_active ? '' : ' is-inactive'}`;
    status.textContent = user.is_active ? 'Active' : 'Deactivated';
    badges.append(role, status);

    li.append(avatar, text, badges);

    if (user.id === me.id) {
      // The server refuses it anyway (409): an administrator cannot lock
      // themselves out. No button rather than a button that always fails.
      const you = document.createElement('span');
      you.className = 'user-you';
      you.textContent = 'This is you';
      li.appendChild(you);
    } else {
      const action = document.createElement('button');
      action.type = 'button';
      action.className = 'user-action';
      action.appendChild(cloneTemplate(user.is_active ? 'icon-user-off' : 'icon-user-check'));
      action.append(user.is_active ? 'Deactivate' : 'Reactivate');
      action.setAttribute('aria-label', `${user.is_active ? 'Deactivate' : 'Reactivate'} ${user.display_name} (@${user.username})`);
      action.addEventListener('click', () => setActive(user, !user.is_active, action));
      li.appendChild(action);
    }
    return li;
  }

  async function refresh() {
    showListError('');
    try {
      const response = await fetch('/api/users');
      const body = await response.json().catch(() => null);
      if (!response.ok) {
        if (response.status !== 401) showListError(errorMessage(body, response.status));
        return;
      }
      listEl.replaceChildren(...body.map(userRow));
    } catch {
      showListError('Could not load the accounts. Is the server running?');
    }
  }

  async function setActive(user, active, button) {
    if (!active && !confirm(`Deactivate ${user.display_name} (@${user.username})? They are signed out at once and can no longer sign in. Their files and conversations are kept.`)) {
      return;
    }
    button.disabled = true;
    try {
      const response = await fetch(`/api/users/${encodeURIComponent(user.id)}`, {
        method: 'PATCH',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ is_active: active }),
      });
      if (!response.ok && response.status !== 401) {
        showListError(errorMessage(await response.json().catch(() => null), response.status));
      }
    } catch {
      showListError('The server cannot be reached. Please try again.');
    }
    await refresh();
  }

  // --------------------------------------------------------------- create
  /** A random password that is easy to read aloud: no 0/O, 1/l/I. */
  function generatePassword(length = 16) {
    const alphabet = 'abcdefghijkmnpqrstuvwxyzABCDEFGHJKLMNPQRSTUVWXYZ23456789';
    // crypto.getRandomValues: a cryptographic random generator (Math.random
    // is predictable). Rejection sampling avoids the modulo bias.
    const limit = 256 - (256 % alphabet.length);
    let password = '';
    while (password.length < length) {
      for (const byte of crypto.getRandomValues(new Uint8Array(length))) {
        if (byte < limit && password.length < length) password += alphabet[byte % alphabet.length];
      }
    }
    return password;
  }

  $('generate-password-btn').addEventListener('click', () => {
    passwordInput.value = generatePassword();
    passwordInput.setAttribute('aria-invalid', 'false');
    passwordInput.focus();
    passwordInput.select();
  });

  function setFormError(message, field = null) {
    formError.textContent = message;
    formError.hidden = !message;
    for (const input of [usernameInput, displayNameInput, passwordInput]) {
      input.setAttribute('aria-invalid', String(input === field));
    }
    if (field) field.focus();
  }

  form.addEventListener('submit', async (event) => {
    event.preventDefault();
    formDone.hidden = true;
    const username = usernameInput.value.trim().toLowerCase();
    const displayName = displayNameInput.value.trim();
    const password = passwordInput.value;
    // Same rules as the server, for an immediate answer (it checks again).
    if (!USERNAME_RE.test(username)) {
      return setFormError('The username must be 3 to 50 lower-case letters, digits, “.”, “_” or “-”, starting with a letter or a digit.', usernameInput);
    }
    if (!displayName) return setFormError('Enter the name to show for this person.', displayNameInput);
    if (password.length < MIN_PASSWORD_LENGTH) {
      return setFormError(`The temporary password must be at least ${MIN_PASSWORD_LENGTH} characters long.`, passwordInput);
    }

    setFormError('');
    submitBtn.disabled = true;
    try {
      const response = await fetch('/api/users', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ username, display_name: displayName, password, role: roleSelect.value }),
      });
      const body = await response.json().catch(() => null);
      if (response.ok) {
        form.reset();
        formDone.textContent = `Account @${body.username} created. Give ${body.display_name} the temporary password; they can change it from their account menu.`;
        formDone.hidden = false;
        await refresh();
      } else if (response.status !== 401) {
        setFormError(errorMessage(body, response.status), response.status === 409 ? usernameInput : null);
      }
    } catch {
      setFormError('The server cannot be reached. Please try again.');
    } finally {
      submitBtn.disabled = false;
    }
  });

  // ----------------------------------------------------------------- open
  window.NuageAuth.ready.then((user) => {
    me = user;
    if (user.role !== 'admin') return;
    $('manage-users-btn').addEventListener('click', () => {
      setFormError('');
      formDone.hidden = true;
      dialog.showModal();
      refresh();
    });
  });
})();
