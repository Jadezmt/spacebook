import { describe, expect, it } from 'vitest';
import { photoSources, stockPhoto, typePhoto } from '../roomPhotos';

const room = (spaceId, type, extra = {}) => ({ spaceId, type, name: 'Room', ...extra });

// The stock photographs, by the names of their files in src/assets/rooms.
const OF_TYPE = {
  'Study Room': ['study-tables', 'study-open-floor'],
  'Meeting Room': ['meeting-boardroom', 'meeting-glass-rooms'],
  'Gym Slot': ['gym-weights', 'gym-yoga'],
};

describe('the picture of a room', () => {
  it('is a photograph of the right kind of room', () => {
    for (const [type, names] of Object.entries(OF_TYPE)) {
      for (const spaceId of ['a', 'b', 'c', '6f1c1f0e-0d0a-4c59-9a55-0b8a3f1f6f11', '']) {
        expect(names).toContain(stockPhoto(room(spaceId, type)).name);
      }
    }
  });

  it('is the same every time for the same room', () => {
    const one = room('6f1c1f0e-0d0a-4c59-9a55-0b8a3f1f6f11', 'Study Room');
    expect(stockPhoto(one)).toBe(stockPhoto({ ...one }));
    expect(stockPhoto(one)).toBe(stockPhoto({ ...one, capacity: 9, amenities: ['Wi-Fi'] }));
  });

  it('differs between rooms whose ids differ in the last character, when their words say nothing', () => {
    expect(stockPhoto(room('study-a', 'Study Room'))).not.toBe(stockPhoto(room('study-b', 'Study Room')));
    expect(stockPhoto(room('meeting-1', 'Meeting Room'))).not.toBe(stockPhoto(room('meeting-2', 'Meeting Room')));
    expect(stockPhoto(room('gym-1', 'Gym Slot'))).not.toBe(stockPhoto(room('gym-2', 'Gym Slot')));
  });

  it('shows what the room says it is, whatever its id', () => {
    for (const spaceId of ['gym-1', 'gym-2', 'a', 'b']) {
      expect(stockPhoto(room(spaceId, 'Gym Slot', { name: 'Yoga Studio', description: 'A mirrored room with mats for ten.' })).name).toBe('gym-yoga');
      expect(stockPhoto(room(spaceId, 'Gym Slot', { name: 'Weights Bay', description: 'One rack and one bench.' })).name).toBe('gym-weights');
    }
  });

  it('gives each of the six demo rooms a different picture', () => {
    const demo = [
      room('study-a', 'Study Room', { name: 'Sunny Study Room A', description: 'A bright room on the south side with a wall-length whiteboard.' }),
      room('study-b', 'Study Room', { name: 'Quiet Booth 2', description: 'A two-seat booth at the end of the corridor. No calls.' }),
      room('meeting-1', 'Meeting Room', { name: 'Meeting Room 1', description: 'The standard meeting room next to the stairs.' }),
      room('meeting-2', 'Meeting Room', { name: 'Skyline Boardroom', description: 'The long table on the top floor, with the view.' }),
      room('gym-1', 'Gym Slot', { name: 'Weights Bay', description: 'One rack and one bench, booked by the half hour.' }),
      room('gym-2', 'Gym Slot', { name: 'Yoga Studio', description: 'A mirrored room with mats for ten.' }),
    ];
    expect(new Set(demo.map((one) => stockPhoto(one).name)).size).toBe(6);
  });

  it('lets the id decide when the words point both ways', () => {
    const both = { name: 'Yoga and weights', description: '' };
    expect(stockPhoto(room('gym-1', 'Gym Slot', both))).not.toBe(stockPhoto(room('gym-2', 'Gym Slot', both)));
  });

  it('never matches words of another type', () => {
    expect(OF_TYPE['Study Room']).toContain(stockPhoto(room('x', 'Study Room', { name: 'Yoga corner with weights' })).name);
  });

  it('uses both pictures of a type over many rooms', () => {
    const seen = new Set();
    for (let index = 0; index < 40; index += 1) seen.add(stockPhoto(room(`room-${index}`, 'Gym Slot')).name);
    expect([...seen].sort()).toEqual([...OF_TYPE['Gym Slot']].sort());
  });

  it('still shows one of the known pictures for a type it has never heard of', () => {
    const every = Object.values(OF_TYPE).flat();
    expect(every).toContain(stockPhoto(room('x', 'Rooftop')).name);
    expect(every).toContain(stockPhoto(undefined).name);
  });

  it('is a file of the app itself: the site lets no other host serve its stock pictures', () => {
    for (const [type, names] of Object.entries(OF_TYPE)) {
      names.forEach((name, index) => {
        const photo = typePhoto(type, index);
        expect(photo.name).toBe(name);
        expect(photo.file).toContain(`${name}.jpg`);
        expect(photo.file).not.toMatch(/^(https?:)?\/\//);
      });
    }
  });
});

describe('what an image element is given', () => {
  it('is the stock photograph, described, when the room has no photo of its own', () => {
    const sources = photoSources(room('study-a', 'Study Room', { name: 'Sunny Study Room A', photoUrl: '' }));
    expect(sources).toHaveLength(1);
    expect(sources[0].stock).toBe(true);
    expect(sources[0].src).toContain('study-');
    expect(sources[0].src).not.toMatch(/^(https?:)?\/\//);
    expect(sources[0].alt).toMatch(/^Sunny Study Room A\. Stock photo: /);
  });

  it('is the uploaded photo first, with the stock one behind it', () => {
    const uploaded = 'https://photos.example/spaces/study-a/1.jpg?signature=abc';
    const sources = photoSources(room('study-a', 'Study Room', { name: 'Sunny', photoUrl: uploaded }));
    expect(sources.map((source) => source.stock)).toEqual([false, true]);
    expect(sources[0]).toEqual({ src: uploaded, alt: 'Photo of Sunny', stock: false });   // the address is left as the API gave it
  });
});
