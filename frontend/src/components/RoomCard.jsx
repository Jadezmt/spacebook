import { Link } from 'react-router-dom';
import { summarize, summaryText, summaryTone } from '../availability';
import useAvailability from '../hooks/useAvailability';
import useInView from '../hooks/useInView';
import { cellStates, firstOpenDay } from '../slots';
import DayRow from './DayRow';
import Icon from './Icon';
import RoomPhoto from './RoomPhoto';
import StarRating from './StarRating';

// A room in the list: its picture, what it is, and how its day looks right now. The day is
// asked for only once the card is about to be seen. `mine` are the slot times the viewer
// holds in this room on the day shown; `clock` is the venue's clock.
export default function RoomCard({ room, clock, mine, back = '', spot = false, manage }) {
  const [card, seen] = useInView();
  const day = firstOpenDay(clock);
  const { data } = useAvailability(room.spaceId, day, seen);
  const cells = data && cellStates({ date: day, booked: data.booked, held: data.held, mine, now: clock });
  const summary = cells && summarize(cells);
  const amenities = room.amenities || [];

  return (
    <article className={`roomcard ${spot ? 'is-spot' : ''}`} ref={card}>
      <Link to={`/spaces/${room.spaceId}`} state={{ back }} className="roomcard__link">
        <RoomPhoto room={room} width={640} height={400} />
        <div className="roomcard__body">
          <p className="roomcard__meta label">
            <span>{room.type}</span>
            <span className="roomcard__seats">
              <Icon name="seats" size={16} label="Seats" /> <span className="num">{room.capacity}</span>
            </span>
          </p>
          <h3 className="roomcard__name display">{room.name}</h3>
          {amenities.length > 0 && <p className="roomcard__amenities">{amenities.slice(0, 4).join(' · ')}</p>}
          {room.reviewCount > 0 && (
            <p className="roomcard__rating">
              <StarRating rating={room.rating || 0} />{' '}
              <span className="num">{room.rating}</span>{' '}
              <span className="quiet">({room.reviewCount})</span>
            </p>
          )}
          <div className="roomcard__live">
            <DayRow cells={cells} />
            {summary ? (
              <p className={`lamp lamp--${summaryTone(summary)}`}>
                {summaryText(summary, day === clock.date ? '' : 'Tomorrow')}
              </p>
            ) : (
              <p className="lamp lamp--idle quiet">Checking the day…</p>
            )}
          </div>
        </div>
      </Link>
      {manage && (
        <p className="roomcard__manage">
          <Link className="text-btn" to={`/spaces/${room.spaceId}?edit=true`} state={{ back }}>Edit</Link>
          <button type="button" className="text-btn text-btn--danger" onClick={() => manage.onDelete(room)}>Delete</button>
        </p>
      )}
    </article>
  );
}
