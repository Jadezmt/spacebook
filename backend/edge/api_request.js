// CloudFront Function, viewer request, for /api/* of the web app's address.
//
// The web app and the API are served from one address so that a signed-in browser can hold its
// session in a cookie that scripts can not read (services/common/auth.py). API Gateway knows
// nothing about cookies: its authorizer reads the Authorization header. This function is the
// one place where the cookie becomes that header.
//
//   /api/bookings  ->  /bookings                      the API's routes have no prefix
//   Cookie: __Host-session=<token>  ->  Authorization: Bearer <token>
//
// A request that changes something must also name this site as its origin, which a browser
// does for every such request a page of this site sends. For a signed-in browser that is a
// second check next to the cookie's own SameSite=Strict (a browser does not send the cookie with
// a request another site started). For a browser that is not signed in it is the only one, and
// it is what keeps another site from signing its visitor in here to an account of that site's
// choosing. Programs that send their own Authorization header are passed through untouched:
// nothing a browser attaches by itself is involved, so there is nothing for another site to
// abuse. A program without one (signing up, signing in) uses the API's own address.
//
// No cookie is passed on to the API in any case.
//
// Plain script, no imports or exports: that is what the CloudFront Functions runtime (2.0) runs.
// Tested in frontend/src/__tests__/edge.test.js.

const SESSION_COOKIE = '__Host-session';
const READ_ONLY = { GET: true, HEAD: true, OPTIONS: true };

function refusal(message, code) {
  return {
    statusCode: 403,
    statusDescription: 'Forbidden',
    headers: {
      'content-type': { value: 'application/json' },
      'cache-control': { value: 'no-store' },
    },
    body: JSON.stringify({ error: message, code: code }),
  };
}

function handler(event) {
  const request = event.request;
  const headers = request.headers;
  request.uri = request.uri.replace(/^\/api(?=\/|$)/, '') || '/';

  const session = request.cookies ? request.cookies[SESSION_COOKIE] : undefined;
  request.cookies = {};
  if (headers.authorization) {
    return request;
  }

  if (!READ_ONLY[request.method]) {
    const origin = headers.origin ? headers.origin.value : '';
    const host = headers.host ? headers.host.value : '';
    if (!host || origin !== 'https://' + host) {
      return refusal('This request did not come from the SpaceBook web app', 'CROSS_SITE');
    }
  }
  if (session && session.value) {
    headers.authorization = { value: 'Bearer ' + session.value };
  }
  return request;
}
