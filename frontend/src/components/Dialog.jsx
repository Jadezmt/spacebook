import { useEffect, useRef } from 'react';
import Icon from './Icon';

// The app's dialog, on the browser's own <dialog>: it keeps the keyboard inside, closes on
// Escape and gives the focus back to whatever opened it. It is rendered only while it is open.
// The focus starts on the element marked data-autofocus (the first field of a form, the safe
// answer to a question), or else where the browser puts it.
export default function Dialog({ title, onClose, narrow = false, children }) {
  const element = useRef(null);

  useEffect(() => {
    const dialog = element.current;
    if (dialog && !dialog.open && dialog.showModal) dialog.showModal();
    dialog?.querySelector('[data-autofocus]')?.focus();
    return () => {
      if (dialog?.open) dialog.close();
    };
  }, []);

  return (
    <dialog
      ref={element}
      className={`dialog ${narrow ? 'dialog--narrow' : ''}`}
      aria-label={title}
      onCancel={(event) => { event.preventDefault(); onClose(); }}
      // A press on the dimmed page around the dialog lands on the <dialog> element itself.
      onMouseDown={(event) => { if (event.target === element.current) onClose(); }}
    >
      <div className="dialog__head">
        <h2 className="dialog__title display">{title}</h2>
        <button type="button" className="icon-btn" onClick={onClose} aria-label="Close">
          <Icon name="close" />
        </button>
      </div>
      <div className="dialog__body">{children}</div>
    </dialog>
  );
}
