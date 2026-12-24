// CloudFront Function, viewer request, for everything of the web app's address except /api/*.
//
// The web app is a single page that draws every screen itself. An address such as /bookings or
// /reset-password is not a file in the bucket; it has to load the page, which then looks at the
// address. So any path whose last part has no extension is answered with /index.html. Files
// (/assets/index-1a2b3c.js, /favicon.svg) are fetched as they are.
//
// The usual way of doing this, a distribution-wide rule that turns every 403 and 404 into
// /index.html, would also replace the API's own 403 and 404 answers under /api with a web page.
//
// Tested in frontend/src/__tests__/edge.test.js.

function handler(event) {
  const request = event.request;
  const name = request.uri.substring(request.uri.lastIndexOf('/') + 1);
  if (name.indexOf('.') === -1) {
    request.uri = '/index.html';
  }
  return request;
}
