// Logos simplifiés des plateformes, d'une seule couleur (currentColor) : ils suivent le thème et nos tokens.
type P = { className?: string };

export function YouTubeLogo({ className }: P) {
  return (
    <svg viewBox="0 0 24 24" aria-hidden="true" className={className} fill="currentColor">
      <path d="M23.5 6.2a3 3 0 0 0-2.1-2.1C19.5 3.6 12 3.6 12 3.6s-7.5 0-9.4.5A3 3 0 0 0 .5 6.2 31 31 0 0 0 0 12a31 31 0 0 0 .5 5.8 3 3 0 0 0 2.1 2.1c1.9.5 9.4.5 9.4.5s7.5 0 9.4-.5a3 3 0 0 0 2.1-2.1A31 31 0 0 0 24 12a31 31 0 0 0-.5-5.8ZM9.6 15.6V8.4l6.3 3.6-6.3 3.6Z" />
    </svg>
  );
}

export function TwitchLogo({ className }: P) {
  return (
    <svg viewBox="0 0 24 24" aria-hidden="true" className={className} fill="currentColor">
      <path d="M2.1 0 .5 4.3v17.3h5.9V24h3.3l3.2-3.2h4.8l6.4-6.4V0H2.1Zm19.4 13.3-3.7 3.7h-5.9l-3.2 3.2V17H3.7V2.1h17.8v11.2ZM17.8 5.6v6.4h-2.2V5.6h2.2Zm-5.9 0v6.4H9.7V5.6h2.2Z" />
    </svg>
  );
}

export function TikTokLogo({ className }: P) {
  return (
    <svg viewBox="0 0 24 24" aria-hidden="true" className={className} fill="currentColor">
      <path d="M16.6 0h-4v16.4a3.5 3.5 0 1 1-3.5-3.5c.3 0 .6 0 .9.1V8.9a7.6 7.6 0 1 0 6.6 7.5V8.2a9.4 9.4 0 0 0 5.4 1.7v-4A5.5 5.5 0 0 1 16.6 0Z" />
    </svg>
  );
}

export function InstagramLogo({ className }: P) {
  return (
    <svg viewBox="0 0 24 24" aria-hidden="true" className={className} fill="none" stroke="currentColor" strokeWidth="2">
      <rect x="2.5" y="2.5" width="19" height="19" rx="5.5" />
      <circle cx="12" cy="12" r="4.3" />
      <circle cx="17.6" cy="6.4" r="1" fill="currentColor" stroke="none" />
    </svg>
  );
}
