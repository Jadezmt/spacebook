import { useState } from 'react';
import { apiFetch } from '../api';
import { verificationNotice } from '../account';

// A line under the navigation bar for a signed-in user whose email address is not confirmed.
export default function VerifyNotice({ user, onConfirmed }) {
  const [state, setState] = useState('idle');   // idle | sending | sent | failed
  const [message, setMessage] = useState('');
  const kind = verificationNotice(user);
  if (!kind) return null;

  const sendAgain = async () => {
    setState('sending');
    try {
      const res = await apiFetch('/users/verify-email/resend', { method: 'POST' });
      const data = await res.json().catch(() => ({}));
      if (!res.ok) throw new Error(data.error || 'The mail could not be sent');
      if (data.emailVerified) {
        onConfirmed();    // it was confirmed in the meantime, for example on another device
        return;
      }
      setState('sent');
    } catch (err) {
      setMessage(err.message);
      setState('failed');
    }
  };

  return (
    <div role="status" className="notice-strip">
      <span>
        {kind === 'required'
          ? `Confirm your email address to book: open the link we sent to ${user.email}.`
          : `Your email address is not confirmed yet: open the link we sent to ${user.email}.`}
      </span>
      {state === 'sent' ? (
        <strong>Sent. The earlier link no longer works.</strong>
      ) : (
        <button type="button" className="text-btn" onClick={sendAgain} disabled={state === 'sending'}>
          {state === 'sending' ? 'Sending…' : 'Send it again'}
        </button>
      )}
      {state === 'failed' && <span className="notice-strip__problem">{message}</span>}
    </div>
  );
}
