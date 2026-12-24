// The two functions the deployed site runs at its front door (backend/edge). They are plain
// scripts for the CloudFront Functions runtime, with no exports, so they are loaded as text.
import { readFileSync } from 'node:fs';
import { dirname, resolve } from 'node:path';
import { fileURLToPath } from 'node:url';
import { describe, expect, it } from 'vitest';

const EDGE = resolve(dirname(fileURLToPath(import.meta.url)), '../../../backend/edge');
const load = (file) => new Function(`${readFileSync(resolve(EDGE, file), 'utf8')}\nreturn handler;`)();
const apiRequest = load('api_request.js');
const pageRequest = load('page_request.js');

const SITE = 'd111111abcdef8.cloudfront.net';
const TOKEN = 'aaa.bbb.ccc';

// A viewer-request event as CloudFront hands it to a function: header names in lower case.
const event = ({ method = 'GET', uri = '/api/bookings', headers = {}, cookies = {} } = {}) => ({
  version: '1.0',
  request: {
    method,
    uri,
    querystring: {},
    headers: Object.fromEntries(Object.entries({ host: SITE, ...headers }).map(([name, value]) => [name, { value }])),
    cookies: Object.fromEntries(Object.entries(cookies).map(([name, value]) => [name, { value }])),
  },
});
const signedIn = { '__Host-session': TOKEN };
const fromThisSite = { origin: `https://${SITE}` };

describe('the front door of /api', () => {
  it('takes the prefix off: the API knows its routes without it', () => {
    expect(apiRequest(event({ uri: '/api/spaces/room-1/availability' })).uri).toBe('/spaces/room-1/availability');
    expect(apiRequest(event({ uri: '/api' })).uri).toBe('/');
    expect(apiRequest(event({ uri: '/api/' })).uri).toBe('/');
    // only as a whole first part of the path
    expect(apiRequest(event({ uri: '/apix/spaces' })).uri).toBe('/apix/spaces');
    expect(apiRequest(event({ uri: '/api/api/spaces' })).uri).toBe('/api/spaces');
  });

  it('turns the session cookie into the Authorization header the API reads', () => {
    const passed = apiRequest(event({ cookies: signedIn }));
    expect(passed.headers.authorization).toEqual({ value: `Bearer ${TOKEN}` });
  });

  it('passes no cookie on to the API, whoever sent it', () => {
    expect(apiRequest(event({ cookies: { ...signedIn, other: 'x' } })).cookies).toEqual({});
    expect(apiRequest(event({ cookies: { other: 'x' } })).cookies).toEqual({});
    expect(apiRequest(event({ cookies: signedIn, headers: { authorization: 'Bearer own' } })).cookies).toEqual({});
  });

  it('adds nothing for a visitor without a session', () => {
    const passed = apiRequest(event());
    expect(passed.statusCode).toBeUndefined();
    expect(passed.headers.authorization).toBeUndefined();
    expect(apiRequest(event({ cookies: { '__Host-session': '' } })).headers.authorization).toBeUndefined();
  });

  it('accepts the cookie only under the name a browser protects', () => {
    for (const name of ['session', '__Secure-session', '__host-session', 'Session']) {
      expect(apiRequest(event({ cookies: { [name]: TOKEN } })).headers.authorization).toBeUndefined();
    }
  });

  it('leaves a caller that sends its own Authorization header alone', () => {
    const own = { authorization: 'Bearer own.token.here' };
    const read = apiRequest(event({ headers: own, cookies: signedIn }));
    expect(read.headers.authorization).toEqual({ value: 'Bearer own.token.here' });
    // No browser attaches that header by itself, so there is no origin to insist on.
    const write = apiRequest(event({ method: 'POST', headers: own }));
    expect(write.statusCode).toBeUndefined();
    expect(write.headers.authorization).toEqual({ value: 'Bearer own.token.here' });
  });

  it('lets the session change things only when the request names this site as its origin', () => {
    for (const method of ['POST', 'PUT', 'DELETE', 'PATCH']) {
      const passed = apiRequest(event({ method, cookies: signedIn, headers: fromThisSite }));
      expect(passed.headers.authorization).toEqual({ value: `Bearer ${TOKEN}` });
    }
  });

  it('refuses a change from anywhere else, with the session or without', () => {
    const elsewhere = [
      {},                                             // no Origin at all
      { origin: 'https://evil.example' },
      { origin: `http://${SITE}` },                   // not https
      { origin: `https://${SITE}.evil.example` },
      { origin: `https://evil.example/${SITE}` },
      { origin: 'null' },
    ];
    for (const headers of elsewhere) {
      for (const method of ['POST', 'PUT', 'DELETE', 'PATCH']) {
        for (const cookies of [signedIn, {}]) {
          const answer = apiRequest(event({ method, cookies, headers }));
          expect(answer.statusCode).toBe(403);
          expect(JSON.parse(answer.body).code).toBe('CROSS_SITE');
          expect(answer.headers['content-type'].value).toBe('application/json');
          expect(answer.headers.authorization).toBeUndefined();
        }
      }
    }
  });

  it('does not ask reads for an origin: a browser sends none with them', () => {
    for (const method of ['GET', 'HEAD', 'OPTIONS']) {
      const passed = apiRequest(event({ method, cookies: signedIn }));
      expect(passed.headers.authorization).toEqual({ value: `Bearer ${TOKEN}` });
    }
  });

  it('lets a page of this site sign in, and no other site sign its visitor in here', () => {
    const login = { method: 'POST', uri: '/api/users/login' };
    const passed = apiRequest(event({ ...login, headers: fromThisSite }));
    expect(passed.statusCode).toBeUndefined();
    expect(passed.uri).toBe('/users/login');
    expect(passed.headers.authorization).toBeUndefined();
    expect(apiRequest(event({ ...login, headers: { origin: 'https://evil.example' } })).statusCode).toBe(403);
  });
});

describe('the front door of the pages', () => {
  it('answers every page address with the single page', () => {
    for (const uri of ['/', '/bookings', '/spaces/room-1', '/reset-password', '/display/room-1', '/a/b/c/']) {
      expect(pageRequest(event({ uri })).uri).toBe('/index.html');
    }
  });

  it('leaves files alone', () => {
    for (const uri of ['/index.html', '/favicon.svg', '/assets/index-1a2b3c.js', '/assets/background-9f.jpg']) {
      expect(pageRequest(event({ uri })).uri).toBe(uri);
    }
  });

  it('goes by the last part of the path only', () => {
    expect(pageRequest(event({ uri: '/v1.2/bookings' })).uri).toBe('/index.html');
  });
});
