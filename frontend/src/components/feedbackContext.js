import { createContext, useContext } from 'react';

// Toasts and confirmations (see Feedback.jsx). Outside a provider both do nothing, so a
// component can be rendered alone.
export const FeedbackContext = createContext({
  notify: () => {},
  confirm: async () => false,
});

export const useFeedback = () => useContext(FeedbackContext);
