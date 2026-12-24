import { typePhoto } from '../roomPhotos';

// The frame of the account pages: a photograph of a room beside one narrow column.
export default function AuthFrame({ title, note, children }) {
  const photo = typePhoto('Meeting Room', 1);
  return (
    <main className="page auth">
      <div className="photo auth__photo">
        <img
          src={photo.file}
          alt={`Stock photo: ${photo.shows}`}
          width="1200"
          height="800"
          decoding="async"
        />
      </div>
      <div className="auth__panel">
        <h1 className="auth__title display">{title}</h1>
        {note && <p className="auth__note">{note}</p>}
        {children}
      </div>
    </main>
  );
}
