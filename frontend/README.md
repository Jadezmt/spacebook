# SpaceBook web app

The pages of SpaceBook: a React single-page app built with Vite. It talks to the API under
`/api` of its own address and holds no token: the session is an HttpOnly cookie the server sets.

## Run

    npm install
    npm run dev        # http://localhost:5173, passes /api on to the local API on :3000
    npm test           # vitest
    npx eslint .
    npm run build

The local API with demo data is started from `../backend` with `python -m local.server --fresh`.

## How it is put together

    src/
      App.jsx              routes, who is signed in, the count on the navigation bar
      api.js, config.js    how requests are made (the session cookie); not to be bypassed
      pages/               one file per route
      components/          the pieces pages are made of
      hooks/               useNow (a ticking clock), useAvailability, useInView
      styles/              plain CSS: tokens.css holds every colour, font and measure
      *.js                 logic without React, each with tests in __tests__/

Logic lives outside the components so it can be tested without rendering anything:

| Module            | What it decides |
|-------------------|-----------------|
| `venueClock.js`   | The venue's wall clock and calendar days. Appointment times are the venue's, whatever zone the browser is in. `VITE_VENUE_TIMEZONE` must match the API's `VENUE_TIMEZONE` (both default to `America/Los_Angeles`). |
| `slots.js`        | The grid of the day (half hours, 09:00 to 19:00), the state of each cell, how far a choice may stretch. |
| `availability.js` | A room's day in one line ("Free now until 15:30"), the rows of the board, which rooms are free at a time. |
| `roomFilters.js`  | The filters of the room list, and how they are written into the address. |
| `roomPhotos.js`   | Which picture a room shows: its uploaded photo, else one of the six stock photographs in `src/assets/rooms`. |
| `countdown.js`    | The countdowns on a booking: to check-in opening, to its deadline, to an offer running out. |
| `bookingLists.js` | Sorting bookings into offers, notices, upcoming and past; the notification count. |
| `roomRequests.js` | The requests that create, change and delete a room. |
| `chartMath.js`    | Arithmetic behind the analytics charts. |

## Look

The reference is a building's own signage: paper, ink, thin rules, one accent colour (the
viewer's own choices and bookings) and three status colours that mean the same thing everywhere
(free, taken, held). Icons are drawn in `components/Icon.jsx`; there is no UI kit. Motion is
switched off for anyone whose system asks for reduced motion.

The deployed site's content security policy allows scripts only from the site itself, styles
from the site and Google Fonts, fonts from Google Fonts, and images from the site and the photo
bucket. Anything new has to fit inside that.
