// Small pieces of logic for the account pages, kept apart from the components so they can be tested.

// The token of a link from a mail. It travels after the "#": the browser keeps that part of an
// address to itself, so the token is not sent to whatever serves the app and is not in its logs.
export function tokenFromHash(hash) {
  const text = String(hash || '').replace(/^#/, '');
  return new URLSearchParams(text).get('token') || '';
}

// Whether to remind a signed-in user to confirm their email address: 'required' where they can
// not book without it, 'optional' where they can, null where there is nothing to say (confirmed,
// not known yet, or a deployment that sends no mail, where a reminder could not be acted on).
export function verificationNotice(user) {
  if (!user || user.emailVerified !== false) return null;
  if (user.emailVerification === 'required') return 'required';
  return user.emailVerification === 'optional' ? 'optional' : null;
}

// The new password typed twice on the reset page: what is wrong with it, or ''.
export function passwordProblem(password, repeated) {
  if (password.length < 8) return 'The password must have at least 8 characters';
  if (password !== repeated) return 'The two passwords are not the same';
  return '';
}
