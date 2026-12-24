// Finding a room: what the list page's controls mean, how they are written into the address
// (?q=quiet&type=study&seats=4&amenities=Wi-Fi,Whiteboard&sort=seats) and what they do to the list.

export const ROOM_TYPES = [
  { slug: 'study', type: 'Study Room', label: 'Study', plural: 'Study rooms' },
  { slug: 'meeting', type: 'Meeting Room', label: 'Meeting', plural: 'Meeting rooms' },
  { slug: 'gym', type: 'Gym Slot', label: 'Gym', plural: 'Gym slots' },
];

export const SORTS = [
  { value: 'name', label: 'Name' },
  { value: 'seats', label: 'Fewest seats' },
  { value: 'seats-desc', label: 'Most seats' },
  { value: 'rating', label: 'Best rated' },
];

export const SEAT_STEPS = [0, 2, 4, 8, 12];

export const NO_FILTERS = { q: '', type: '', seats: 0, amenities: [], sort: 'name' };

// The filters an address asks for. Anything it does not recognise falls back to "no filter".
export function readFilters(params) {
  const type = params.get('type') || '';
  const seats = Number.parseInt(params.get('seats') || '', 10);
  const sort = params.get('sort') || '';
  return {
    q: params.get('q') || '',
    type: ROOM_TYPES.some((entry) => entry.slug === type) ? type : '',
    seats: Number.isFinite(seats) && seats > 0 ? seats : 0,
    amenities: (params.get('amenities') || '').split(',').map((name) => name.trim()).filter(Boolean),
    sort: SORTS.some((entry) => entry.value === sort) ? sort : 'name',
  };
}

// The query for a set of filters, leaving out whatever is at its default so a plain list has a
// plain address.
export function writeFilters(filters) {
  const params = new URLSearchParams();
  if (filters.q) params.set('q', filters.q);
  if (filters.type) params.set('type', filters.type);
  if (filters.seats) params.set('seats', String(filters.seats));
  if (filters.amenities.length) params.set('amenities', filters.amenities.join(','));
  if (filters.sort && filters.sort !== 'name') params.set('sort', filters.sort);
  return params;
}

export const activeFilterCount = (filters) =>
  (filters.q ? 1 : 0) + (filters.type ? 1 : 0) + (filters.seats ? 1 : 0) + filters.amenities.length;

const typeOf = (slug) => ROOM_TYPES.find((entry) => entry.slug === slug)?.type;

// The rooms that pass every filter. The search looks at the name, the type and the description,
// one word at a time, so "quiet study" finds a study room described as quiet.
export function filterRooms(rooms, filters) {
  const words = filters.q.toLowerCase().split(/\s+/).filter(Boolean);
  const type = typeOf(filters.type);
  return rooms.filter((room) => {
    if (type && room.type !== type) return false;
    if (filters.seats && (Number(room.capacity) || 0) < filters.seats) return false;
    const has = room.amenities || [];
    if (!filters.amenities.every((name) => has.includes(name))) return false;
    const text = `${room.name || ''} ${room.type || ''} ${room.description || ''}`.toLowerCase();
    return words.every((word) => text.includes(word));
  });
}

const byName = (a, b) => (a.name || '').localeCompare(b.name || '', 'en', { numeric: true, sensitivity: 'base' });

export function sortRooms(rooms, sort) {
  const seats = (room) => Number(room.capacity) || 0;
  const order = {
    name: byName,
    seats: (a, b) => seats(a) - seats(b) || byName(a, b),
    'seats-desc': (a, b) => seats(b) - seats(a) || byName(a, b),
    // A room nobody has reviewed has no rating to be ranked by, so it goes after the ones that do.
    rating: (a, b) =>
      (b.reviewCount ? b.rating || 0 : -1) - (a.reviewCount ? a.rating || 0 : -1) || byName(a, b),
  }[sort] || byName;
  return [...rooms].sort(order);
}

// Every amenity any of the rooms has, for the filter's choices.
export function amenitiesOf(rooms) {
  const names = new Set();
  for (const room of rooms) for (const name of room.amenities || []) names.add(name);
  return [...names].sort((a, b) => a.localeCompare(b, 'en'));
}
