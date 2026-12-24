// The app's whole icon set: a few line drawings on a 20-unit grid, drawn here so that nothing
// has to be loaded for them. An icon is decoration unless it is given a `label`.
const PATHS = {
  'arrow-right': <path d="M3 10h13M11 5l5 5-5 5" />,
  'arrow-left': <path d="M17 10H4M9 5l-5 5 5 5" />,
  check: <path d="M4 10.5l4 4 8-9" />,
  close: <path d="M5 5l10 10M15 5L5 15" />,
  plus: <path d="M10 4v12M4 10h12" />,
  minus: <path d="M4 10h12" />,
  search: <><circle cx="8.5" cy="8.5" r="5" /><path d="M12.5 12.5L17 17" /></>,
  seats: <><circle cx="7" cy="6.5" r="2.5" /><path d="M2.5 16c0-2.8 2-4.5 4.5-4.5s4.5 1.7 4.5 4.5" /><circle cx="14.5" cy="7.5" r="2" /><path d="M13.5 11.6c2.3 0 4 1.6 4 4.4" /></>,
  clock: <><circle cx="10" cy="10" r="7" /><path d="M10 6v4.5l3 1.5" /></>,
  calendar: <><rect x="3" y="4.5" width="14" height="12.5" rx="1" /><path d="M3 8.5h14M7 2.5v4M13 2.5v4" /></>,
  shuffle: <path d="M3 6h2.5c4.5 0 4.5 8 9 8H17M14.5 11.5L17 14l-2.5 2.5M3 14h2.5c1.2 0 2-.5 2.7-1.3M17 6h-2.5c-1.2 0-2 .5-2.7 1.3M14.5 3.5L17 6l-2.5 2.5" />,
  door: <><path d="M5 17V3h10v14M3 17h14" /><path d="M12 10v1.2" /></>,
  key: <><circle cx="6.5" cy="13.5" r="3" /><path d="M8.8 11.2L16 4M13 7l2.5 2.5M11 9l1.5 1.5" /></>,
  pencil: <path d="M4 16l.8-3.5L13.5 3.8l2.7 2.7-8.7 8.7L4 16zM11.8 5.5l2.7 2.7" />,
  trash: <path d="M4 6h12M8 6V3.5h4V6M5.5 6l.8 11h7.4l.8-11M8.5 9v5M11.5 9v5" />,
  copy: <><rect x="7" y="7" width="10" height="10" rx="1" /><path d="M13 7V3H3v10h4" /></>,
  filter: <path d="M3 5h14M6 10h8M8.5 15h3" />,
  star: <path d="M10 2.5l2.3 4.8 5.2.7-3.8 3.6.9 5.2-4.6-2.5-4.6 2.5.9-5.2L2.500 8l5.2-.7z" fill="currentColor" stroke="none" />,
  photo: <><rect x="3" y="4" width="14" height="12" rx="1" /><path d="M3 13l4-4 4 4 2-2 4 4" /><circle cx="13" cy="8" r="1.2" /></>,
};

export default function Icon({ name, size = 20, label, className }) {
  return (
    <svg
      className={className}
      width={size}
      height={size}
      viewBox="0 0 20 20"
      fill="none"
      stroke="currentColor"
      strokeWidth="1.6"
      strokeLinecap="square"
      strokeLinejoin="miter"
      role={label ? 'img' : undefined}
      aria-label={label}
      aria-hidden={label ? undefined : true}
      focusable="false"
    >
      {PATHS[name]}
    </svg>
  );
}
