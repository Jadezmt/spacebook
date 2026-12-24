// Which picture a room shows. A room with an uploaded photo shows that; any other room gets a
// stock photograph for its type. Of a type's two photographs, the one whose subject the room's
// name or description mentions is used (a yoga studio gets the yoga class, not the dumbbells);
// when the words do not settle it, the room's id does, so the same room always shows the same
// one. The six photographs are files of this app (src/assets/rooms, 1200 by 800 each): the
// deployed site's content security policy lets images come from the site itself and the photo
// bucket, and from nowhere else.
import gymWeights from './assets/rooms/gym-weights.jpg';
import gymYoga from './assets/rooms/gym-yoga.jpg';
import meetingBoardroom from './assets/rooms/meeting-boardroom.jpg';
import meetingGlassRooms from './assets/rooms/meeting-glass-rooms.jpg';
import studyOpenFloor from './assets/rooms/study-open-floor.jpg';
import studyTables from './assets/rooms/study-tables.jpg';

const STOCK = {
  'Study Room': [
    { name: 'study-tables', file: studyTables, shows: 'a bright shared workspace with long tables',
      words: ['bright', 'sunny', 'light', 'shared', 'group', 'table', 'open'] },
    { name: 'study-open-floor', file: studyOpenFloor, shows: 'an open office floor with dark walls',
      words: ['quiet', 'booth', 'dark', 'focus', 'silent', 'solo'] },
  ],
  'Meeting Room': [
    { name: 'meeting-boardroom', file: meetingBoardroom, shows: 'a boardroom with a long table and a city view',
      words: ['board', 'view', 'skyline', 'window', 'long table', 'top floor', 'conference'] },
    { name: 'meeting-glass-rooms', file: meetingGlassRooms, shows: 'glass-walled rooms along a corridor',
      words: ['glass', 'corridor', 'huddle', 'pod', 'stairs'] },
  ],
  'Gym Slot': [
    { name: 'gym-weights', file: gymWeights, shows: 'a rack of dumbbells',
      words: ['weight', 'dumbbell', 'rack', 'bench', 'strength', 'lift', 'barbell'] },
    { name: 'gym-yoga', file: gymYoga, shows: 'a yoga class',
      words: ['yoga', 'mat', 'mirror', 'stretch', 'pilates', 'studio', 'class', 'dance'] },
  ],
};

const EVERY = Object.values(STOCK).flat();

// A small stable number from a string. Ids that differ in their last character by one (study-a,
// study-b) land on different pictures.
function numberOf(text) {
  let number = 0;
  for (const character of String(text)) number = (number * 31 + character.codePointAt(0)) >>> 0;
  return number;
}

// How many of a photograph's words the room's own text mentions.
function mentions(photo, text) {
  return photo.words.filter((word) => text.includes(word)).length;
}

export function stockPhoto(room) {
  const choices = STOCK[room?.type] || EVERY;
  const text = `${room?.name || ''} ${room?.description || ''}`.toLowerCase();
  const scores = choices.map((photo) => mentions(photo, text));
  const best = Math.max(...scores);
  // The words decide only when they point at one photograph.
  if (best > 0 && scores.filter((score) => score === best).length === 1) return choices[scores.indexOf(best)];
  return choices[numberOf(room?.spaceId || room?.id || room?.name || '') % choices.length];
}

// The stock photograph for a type by itself, for pages that show a type rather than a room.
export function typePhoto(type, index = 0) {
  const choices = STOCK[type] || EVERY;
  return choices[index % choices.length];
}

// The pictures to try for a room, in order, each as what an <img> needs. The uploaded photo
// comes first; the stock one stands behind it in case the upload can not be loaded.
export function photoSources(room) {
  const name = room?.name || 'Room';
  const sources = [];
  if (room?.photoUrl) sources.push({ src: room.photoUrl, alt: `Photo of ${name}`, stock: false });
  const stock = stockPhoto(room);
  sources.push({ src: stock.file, alt: `${name}. Stock photo: ${stock.shows}`, stock: true });
  return sources;
}
