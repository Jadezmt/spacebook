import { describe, expect, it } from 'vitest';
import {
  NO_FILTERS, activeFilterCount, amenitiesOf, filterRooms, readFilters, sortRooms, writeFilters,
} from '../roomFilters';

const rooms = [
  { spaceId: 'study-a', name: 'Sunny Study Room A', type: 'Study Room', capacity: 4, rating: 4.5, reviewCount: 2,
    amenities: ['Wi-Fi', 'Whiteboard', 'Power Outlets'], description: 'A bright room on the south side.' },
  { spaceId: 'study-b', name: 'Quiet Booth 2', type: 'Study Room', capacity: 2, rating: 0, reviewCount: 0,
    amenities: ['Wi-Fi', 'Power Outlets'], description: 'A two-seat booth. No calls.' },
  { spaceId: 'meeting-2', name: 'Skyline Boardroom', type: 'Meeting Room', capacity: 12, rating: 5, reviewCount: 1,
    amenities: ['Wi-Fi', 'Projector'], description: 'The long table on the top floor.' },
  { spaceId: 'gym-2', name: 'Yoga Studio', type: 'Gym Slot', capacity: 10, rating: 3, reviewCount: 4,
    amenities: ['Mirrors', 'Yoga Mats'], description: 'A mirrored room with mats for ten.' },
  { spaceId: 'bare', name: 'Booth 10', type: 'Study Room' },
];
const names = (list) => list.map((room) => room.name);
const filters = (changes) => ({ ...NO_FILTERS, ...changes });

describe('filters in the address', () => {
  it('survive being written and read back', () => {
    const chosen = { q: 'quiet room', type: 'study', seats: 4, amenities: ['Wi-Fi', 'Power Outlets'], sort: 'seats-desc' };
    expect(readFilters(new URLSearchParams(writeFilters(chosen).toString()))).toEqual(chosen);
  });

  it('leave a plain list with a plain address', () => {
    expect(writeFilters(NO_FILTERS).toString()).toBe('');
    expect(readFilters(new URLSearchParams(''))).toEqual(NO_FILTERS);
  });

  it('ignore what they do not recognise', () => {
    const read = readFilters(new URLSearchParams('type=rooftop&seats=-3&sort=price&amenities=,,&edit=true'));
    expect(read).toEqual(NO_FILTERS);
    expect(readFilters(new URLSearchParams('seats=many')).seats).toBe(0);
  });

  it('count how many are narrowing the list', () => {
    expect(activeFilterCount(NO_FILTERS)).toBe(0);
    expect(activeFilterCount(filters({ sort: 'rating' }))).toBe(0);     // an order hides nothing
    expect(activeFilterCount(filters({ q: 'x', type: 'gym', seats: 2, amenities: ['Wi-Fi', 'Mirrors'] }))).toBe(5);
  });
});

describe('narrowing the list', () => {
  it('shows everything without filters', () => {
    expect(filterRooms(rooms, NO_FILTERS)).toHaveLength(rooms.length);
  });

  it('by type', () => {
    expect(names(filterRooms(rooms, filters({ type: 'study' })))).toEqual(['Sunny Study Room A', 'Quiet Booth 2', 'Booth 10']);
    expect(names(filterRooms(rooms, filters({ type: 'gym' })))).toEqual(['Yoga Studio']);
  });

  it('by the seats needed, leaving out rooms that do not say', () => {
    expect(names(filterRooms(rooms, filters({ seats: 4 })))).toEqual(['Sunny Study Room A', 'Skyline Boardroom', 'Yoga Studio']);
    expect(names(filterRooms(rooms, filters({ seats: 13 })))).toEqual([]);
  });

  it('by amenities, all of which the room must have', () => {
    expect(names(filterRooms(rooms, filters({ amenities: ['Wi-Fi'] })))).toEqual(['Sunny Study Room A', 'Quiet Booth 2', 'Skyline Boardroom']);
    expect(names(filterRooms(rooms, filters({ amenities: ['Wi-Fi', 'Projector'] })))).toEqual(['Skyline Boardroom']);
  });

  it('by words found in the name, the type or the description, in any case and order', () => {
    expect(names(filterRooms(rooms, filters({ q: 'BOOTH' })))).toEqual(['Quiet Booth 2', 'Booth 10']);
    expect(names(filterRooms(rooms, filters({ q: 'top floor' })))).toEqual(['Skyline Boardroom']);
    expect(names(filterRooms(rooms, filters({ q: 'study bright' })))).toEqual(['Sunny Study Room A']);
    expect(names(filterRooms(rooms, filters({ q: '  ' })))).toHaveLength(rooms.length);
    expect(names(filterRooms(rooms, filters({ q: 'sauna' })))).toEqual([]);
  });

  it('by several things at once', () => {
    expect(names(filterRooms(rooms, filters({ type: 'study', seats: 2, q: 'booth', amenities: ['Wi-Fi'] })))).toEqual(['Quiet Booth 2']);
  });
});

describe('ordering the list', () => {
  it('by name, reading numbers as numbers', () => {
    expect(names(sortRooms(rooms, 'name'))).toEqual(['Booth 10', 'Quiet Booth 2', 'Skyline Boardroom', 'Sunny Study Room A', 'Yoga Studio']);
    expect(names(sortRooms([{ name: 'Room 10' }, { name: 'Room 2' }], 'name'))).toEqual(['Room 2', 'Room 10']);
  });

  it('by seats, either way', () => {
    expect(names(sortRooms(rooms, 'seats'))).toEqual(['Booth 10', 'Quiet Booth 2', 'Sunny Study Room A', 'Yoga Studio', 'Skyline Boardroom']);
    expect(names(sortRooms(rooms, 'seats-desc'))[0]).toBe('Skyline Boardroom');
  });

  it('by rating, with rooms nobody has reviewed after the reviewed ones', () => {
    expect(names(sortRooms(rooms, 'rating'))).toEqual(['Skyline Boardroom', 'Sunny Study Room A', 'Yoga Studio', 'Booth 10', 'Quiet Booth 2']);
  });

  it('does not reorder the list it was given', () => {
    const before = names(rooms);
    sortRooms(rooms, 'seats-desc');
    expect(names(rooms)).toEqual(before);
  });

  it('falls back to names for an order it does not know', () => {
    expect(names(sortRooms(rooms, 'price'))).toEqual(names(sortRooms(rooms, 'name')));
  });
});

describe('the amenity choices', () => {
  it('are whatever the rooms have, once each, in alphabetical order', () => {
    expect(amenitiesOf(rooms)).toEqual(['Mirrors', 'Power Outlets', 'Projector', 'Whiteboard', 'Wi-Fi', 'Yoga Mats']);
    expect(amenitiesOf([])).toEqual([]);
  });
});
