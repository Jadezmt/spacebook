// The API is served under /api of the address the pages come from: by the distribution when
// deployed, by the dev server's proxy on a development machine (vite.config.js). One address is
// what lets the session be a cookie that scripts can not read. VITE_API_URL is for pointing a
// build at some other address.
export const API_URL = import.meta.env.VITE_API_URL || '/api';
