// A printed clock face, shared by the invitation and the game cover.
export function ArchiveClock() {
  return <svg aria-hidden viewBox="0 0 480 340" fill="none" stroke="currentColor">
    <g strokeWidth=".8">
      {Array.from({ length: 34 }, (_, i) => <path key={i} d={`M${32 + i * 2} ${235 - i * 4}Q218 ${356 - i * 4} ${451 - i} ${158 - i * 3}`} />)}
    </g>
    <g transform="translate(243 168) rotate(-12)">
      <circle r="144" fill="#174e37" />
      <circle r="141" cx="-5" cy="-4" fill="#f7f1df" strokeWidth="2" />
      <g transform="translate(-5 -4)">
        <circle r="132" /><circle r="129" /><circle r="93" />
        {Array.from({ length: 60 }, (_, i) =>
          <path key={i} transform={`rotate(${6 * i})`} strokeWidth={i % 5 ? 1 : 3} d={i % 5 ? "M0-126v5" : "M0-126v10"} />)}
        {Array.from({ length: 12 }, (_, i) =>
          <text key={i} x={(Math.sin(i * Math.PI / 6) * 105).toFixed(2)} y={(6 - Math.cos(i * Math.PI / 6) * 105).toFixed(2)}
            fontFamily="Georgia, serif" fontSize="18" fill="currentColor" textAnchor="middle" stroke="none">{i || 12}</text>)}
        <path d="M-35 46a58 58 0 1 1 77-6l-9 8m0-23v23h23" strokeWidth="2" strokeDasharray="3 3" />
        <path fill="currentColor" d="M-60-42 6-4 12 9-3 5Z M70-63 5 4-10 9-4-4Z" />
        <path d="M-76 45 23-14" stroke="#a34e2f" strokeWidth="2" />
        <circle r="6" fill="#a34e2f" />
      </g>
    </g>
  </svg>;
}
