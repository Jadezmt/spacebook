import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import Dialog from './Dialog';
import Icon from './Icon';
import { FeedbackContext } from './feedbackContext';

const TOAST_SECONDS = 6;

// Gives every page below it two things: `notify(text, tone)` for a toast in the corner, and
// `confirm({ title, body, action, danger })`, which opens the app's dialog and resolves to
// true or false.
export default function FeedbackProvider({ children }) {
  const [toasts, setToasts] = useState([]);
  const [question, setQuestion] = useState(null);
  const serial = useRef(0);
  const timers = useRef(new Map());

  const dismiss = useCallback((id) => {
    clearTimeout(timers.current.get(id));
    timers.current.delete(id);
    setToasts((list) => list.filter((toast) => toast.id !== id));
  }, []);

  const notify = useCallback((text, tone = 'plain') => {
    serial.current += 1;
    const id = serial.current;
    // At most three at a time: an older one makes room.
    setToasts((list) => [...list.slice(-2), { id, text, tone }]);
    timers.current.set(id, setTimeout(() => dismiss(id), TOAST_SECONDS * 1000));
  }, [dismiss]);

  useEffect(() => {
    const pending = timers.current;
    return () => pending.forEach((timer) => clearTimeout(timer));
  }, []);

  const confirm = useCallback((options) => new Promise((resolve) => {
    setQuestion({ ...options, resolve });
  }), []);

  const answer = (value) => {
    question.resolve(value);
    setQuestion(null);
  };

  const value = useMemo(() => ({ notify, confirm }), [notify, confirm]);

  return (
    <FeedbackContext.Provider value={value}>
      {children}
      <div className="toasts" role="status" aria-live="polite">
        {toasts.map((toast) => (
          <div key={toast.id} className={`toast toast--${toast.tone}`}>
            <span className="toast__text">{toast.text}</span>
            <button type="button" className="icon-btn" onClick={() => dismiss(toast.id)} aria-label="Dismiss">
              <Icon name="close" size={16} />
            </button>
          </div>
        ))}
      </div>
      {question && (
        <Dialog title={question.title} narrow onClose={() => answer(false)}>
          {question.body && <p>{question.body}</p>}
          <div className="dialog__foot">
            <button type="button" className="btn" data-autofocus onClick={() => answer(false)}>
              {question.cancel || 'Keep it'}
            </button>
            <button
              type="button"
              className={`btn ${question.danger ? 'btn--danger' : 'btn--solid'}`}
              onClick={() => answer(true)}
            >
              {question.action}
            </button>
          </div>
        </Dialog>
      )}
    </FeedbackContext.Provider>
  );
}
