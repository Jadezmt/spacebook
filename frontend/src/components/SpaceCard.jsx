import { Link } from 'react-router-dom';
import StarRating from './StarRating';

const defaultPhoto = 'https://images.unsplash.com/photo-1497366216548-37526070297c?w=600&h=400&fit=crop';

export default function SpaceCard({ space, user, onDelete }) {
  const id = space.spaceId || space.id;
  const photo = space.photoUrl || space.photo || defaultPhoto;
  const rating = space.rating || 0;
  const reviewCount = space.reviewCount || 0;
  const amenities = space.amenities || [];
  const isOwner = user && space.createdBy && user.userId === space.createdBy;

  return (
    <div className="card" style={{ position: 'relative' }}>
      <Link to={`/spaces/${id}`} style={{ display: 'block' }}>
        <img
          src={photo}
          alt={space.name}
          style={{ width: '100%', height: 200, objectFit: 'cover' }}
        />
        <div style={{ padding: '16px 20px 20px' }}>
          <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginBottom: 8 }}>
            <span className="badge badge-type">{space.type}</span>
            <span style={{ display: 'flex', alignItems: 'center', gap: 4 }}>
              <StarRating rating={rating} size={13} />
              <span style={{ color: '#7a6a5a', fontSize: 12 }}>({reviewCount})</span>
            </span>
          </div>
          <h3 style={{ fontSize: 18, fontWeight: 700, marginBottom: 6 }}>{space.name}</h3>
          <p style={{ fontSize: 13, color: '#7a6a5a', marginBottom: 12 }}>
            Up to {space.capacity} people
          </p>
          <div style={{ display: 'flex', gap: 6, flexWrap: 'wrap' }}>
            {amenities.slice(0, 3).map((a) => (
              <span key={a} className="badge badge-amenity">{a}</span>
            ))}
          </div>
        </div>
      </Link>
      {isOwner && (
        <div style={{ position: 'absolute', top: 10, right: 10, display: 'flex', gap: 6 }}>
          <Link
            to={`/spaces/${id}?edit=true`}
            onClick={(e) => e.stopPropagation()}
            className="btn btn-primary"
            style={{ fontSize: 11, padding: '5px 12px' }}
          >
            Edit
          </Link>
          {onDelete && (
            <button
              onClick={(e) => {
                e.preventDefault();
                e.stopPropagation();
                onDelete(id, space.name);
              }}
              className="btn btn-danger"
              style={{ fontSize: 11, padding: '5px 12px' }}
            >
              Delete
            </button>
          )}
        </div>
      )}
    </div>
  );
}
