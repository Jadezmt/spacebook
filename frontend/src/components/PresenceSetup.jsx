import { useState } from 'react';
import { apiFetch } from '../api';
import { useFeedback } from './feedbackContext';

// The owner's view of a room's check-in code: turn it on or off, replace its key, and get the
// link that sets up the screen by the door.
export default function PresenceSetup({ room, onChanged }) {
  const { notify, confirm } = useFeedback();
  const [setup, setSetup] = useState(null);
  const required = Boolean(room.presence?.required);
  const link = setup ? `${window.location.origin}/display/${room.spaceId}#${setup.displayKey}` : '';

  // Turn the check-in code on or off, or replace its key. The answer carries the display's key.
  const setPresence = async (wanted, rotate = false) => {
    try {
      const res = await apiFetch(`/spaces/${room.spaceId}/presence`, {
        method: 'PUT',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ required: wanted, rotate }),
      });
      const data = await res.json();
      if (!res.ok) {
        notify(data.error || 'Could not change the setting', 'bad');
        return;
      }
      setSetup(data.required ? data : null);
      onChanged();
    } catch {
      notify('Could not change the setting', 'bad');
    }
  };

  const replaceKey = async () => {
    const sure = await confirm({
      title: 'Replace the key?',
      body: 'The screen by the door stops showing working codes until it is set up again with the new link.',
      action: 'Replace it',
      danger: true,
    });
    if (sure) setPresence(true, true);
  };

  const copy = async () => {
    try {
      await navigator.clipboard.writeText(link);
      notify('The link was copied.', 'good');
    } catch {
      notify('Copying did not work. Select the link and copy it by hand.', 'bad');
    }
  };

  return (
    <section className="section" aria-labelledby="presence-title">
      <div className="section-head">
        <h2 className="section-title display" id="presence-title">Check-in code</h2>
        <span className={`mark ${required ? 'mark--free' : ''}`}>{required ? 'On' : 'Off'}</span>
      </div>
      <div className="presence">
        <p>
          {required
            ? 'On: people check in with the code on the screen by the door.'
            : 'Off: people check in with one tap, from anywhere.'}
        </p>
        <div className="actions">
          {required ? (
            <>
              <button type="button" className="btn btn--small" onClick={() => setPresence(true)}>Set up display</button>
              <button type="button" className="btn btn--small" onClick={replaceKey}>Replace key</button>
              <button type="button" className="btn btn--small btn--danger" onClick={() => setPresence(false)}>Turn off</button>
            </>
          ) : (
            <button type="button" className="btn btn--small btn--solid" onClick={() => setPresence(true)}>Require code</button>
          )}
        </div>
      </div>
      {setup && (
        <div className="presence__link">
          <p>
            Open this link once on the screen by the door. It contains the key the codes are made from:
            anyone who has it can check in from anywhere, so do not share it.
          </p>
          <div className="presence__copy">
            <input
              className="input num"
              readOnly
              value={link}
              aria-label="Display link"
              onFocus={(event) => event.target.select()}
            />
            <button type="button" className="btn" onClick={copy}>Copy</button>
          </div>
        </div>
      )}
    </section>
  );
}
