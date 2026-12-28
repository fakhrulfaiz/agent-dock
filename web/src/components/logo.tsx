/** The logo of Agent dock: an agent in its dock. The same picture is in docs/images/logo.svg, index.html and public/logo.png. */
export function Logo(props: { className?: string }) {
  return (
    <svg viewBox="0 0 32 32" aria-hidden className={props.className}>
      <rect width="32" height="32" rx="7.5" className="fill-strong" />
      <path
        d="M6.5 15.5v5a5 5 0 0 0 5 5h9a5 5 0 0 0 5-5v-5"
        fill="none"
        stroke="#fff"
        strokeWidth="2.6"
        strokeLinecap="round"
      />
      <rect x="10.2" y="7" width="11.6" height="13.6" rx="4.2" fill="#fff" />
      <circle cx="13.9" cy="13" r="1.35" className="fill-strong" />
      <circle cx="18.1" cy="13" r="1.35" className="fill-strong" />
    </svg>
  )
}
