import { describe, expect, it } from 'vitest';
import { passwordProblem, tokenFromHash, verificationNotice } from '../account';

describe('tokenFromHash', () => {
  it('reads the token a mailed link carries after the #', () => {
    expect(tokenFromHash('#token=4f6c0c2e-user.Zm9vYmFy_-09')).toBe('4f6c0c2e-user.Zm9vYmFy_-09');
  });

  it('undoes the escaping the server applies to unusual account ids', () => {
    expect(tokenFromHash('#token=old%2B1%20a.s3cret')).toBe('old+1 a.s3cret');
    expect(tokenFromHash(`#token=${encodeURIComponent('a&b=c#d.s3cret')}`)).toBe('a&b=c#d.s3cret');
  });

  it('gives nothing when the address carries no token', () => {
    expect(tokenFromHash('')).toBe('');
    expect(tokenFromHash('#')).toBe('');
    expect(tokenFromHash('#other=1')).toBe('');
    expect(tokenFromHash(undefined)).toBe('');
  });
});

describe('verificationNotice', () => {
  const account = { userId: 'u1', email: 'a@example.com' };

  it('says nothing to a confirmed account or to nobody', () => {
    expect(verificationNotice(null)).toBeNull();
    expect(verificationNotice({ ...account, emailVerified: true, emailVerification: 'required' })).toBeNull();
  });

  it('says nothing until the server has said whether the address is confirmed', () => {
    // a sign-in remembered by an earlier version of the app has neither field
    expect(verificationNotice(account)).toBeNull();
    expect(verificationNotice({ ...account, emailVerified: false })).toBeNull();
  });

  it('says nothing where no mail is sent, because the user could not act on it', () => {
    expect(verificationNotice({ ...account, emailVerified: false, emailVerification: 'off' })).toBeNull();
  });

  it('tells an unconfirmed account how much depends on it', () => {
    expect(verificationNotice({ ...account, emailVerified: false, emailVerification: 'required' })).toBe('required');
    expect(verificationNotice({ ...account, emailVerified: false, emailVerification: 'optional' })).toBe('optional');
  });
});

describe('passwordProblem', () => {
  it('asks for the length the server asks for', () => {
    expect(passwordProblem('1234567', '1234567')).toMatch(/at least 8/);
    expect(passwordProblem('12345678', '12345678')).toBe('');
  });

  it('notices a typo in the repeated password', () => {
    expect(passwordProblem('correct horse', 'correct hoarse')).toMatch(/not the same/);
  });
});
