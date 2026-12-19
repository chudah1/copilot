import type { BusinessStory } from "@/lib/business-stories";

// Small spot illustrations, drawn in the same ink and paper palette as the site.
const covers = {
  SPOT: { paper: "#c9dfce", ink: "#20573e", drawing: <>
    <path d="M86 108V91a74 74 0 0 1 148 0v17M96 93a64 64 0 0 1 128 0" />
    <path d="M93 100q-21 0-21 21t21 21m134-42q21 0 21 21t-21 21"/>
    {[92,207].map(x => <g key={x} transform={`rotate(${x===92?-12:12} ${x+10} 120)`}>
      <rect x={x} y="87" width="21" height="68" rx="9" fill="var(--ink)" />
      <path d={`M${x+7} 96v47`} stroke="var(--paper)" />
    </g>)}
    <path d="M130 120v-8m10 18v-28m10 36V93m10 35v-24m10 44V83m10 49v-32m10 22v-12" strokeWidth="4"/>
  </> },
  NVDA: { paper: "#dbe2ba", ink: "#435426", drawing: <>
    <g transform="translate(160 94) rotate(45) scale(.87)">
      {[0,90,180,270].map(angle => <g key={angle} transform={`rotate(${angle})`}>
        {[-40,-20,0,20,40].map(x => <path key={x} d={`M${x} 54v18l${x/4} 10v13`} />)}
      </g>)}
      <rect x="-58" y="-58" width="116" height="116" rx="7" fill="var(--ink)"/>
      <rect x="-44" y="-44" width="88" height="88" rx="4" />
      <path d="M-26-26h52v52h-52zM-26-10h52M-26 10h52M-10-26v52M10-26v52"/>
    </g>
  </> },
  AMZN: { paper: "#d3e1ec", ink: "#274f6c", drawing: <>
    <path d="M82 97a29 29 0 0 1 8-57 42 42 0 0 1 80 2 28 28 0 0 1 42 21 20 20 0 0 1 5 40" />
    {[69,102,135].map(y => <g key={y} transform={`translate(109 ${y})`}>
      <rect width="137" height="29" rx="4" fill="var(--ink)" />
      <path d="M14 9v11m7-11v11m7-11v11m7-11v11" stroke="var(--paper)"/>
      <circle cx="119" cy="14" r="5" />
    </g>)}
    <path d="M44 164h225M61 116l32-14 35 14v48H61zM61 116h67m-35-14v14m-6 0v19l6-5 7 5v-19" />
  </> },
  SBUX: { paper: "#e6d7bf", ink: "#62452b", drawing: <>
    <g transform="rotate(-15 123 88)">
      <rect x="46" y="43" width="153" height="94" rx="9" />
      <path d="M76 43v94m-12-94v94M46 77h153V65H46z" fill="var(--ink)" />
      <path d="M70 70q-6-42-21-30T70 70q17-43 31-25T70 70" />
    </g>
    <path d="M152 53h95l-13 110h-69zM148 54l6-14h91l6 14zM153 82h92l-6 53h-80z" fill="var(--ink)" />
    <ellipse cx="199" cy="108" rx="12" ry="19" transform="rotate(32 199 108)" />
    <path d="M210 92q-16 9-11 16t-11 16M54 164h218" />
  </> },
  V: { paper: "#ded8eb", ink: "#4a3865", drawing: <>
    <g transform="rotate(-12 138 105)">
      <rect x="48" y="55" width="170" height="106" rx="10"/>
      <path d="M48 77h170v14H48z" fill="var(--ink)" />
      <rect x="64" y="106" width="32" height="23" rx="5" />
      <path d="M80 106v23m-16-12h32m-32 26h31m8 0h31m8 0h31" />
    </g>
    <path d="M233 52q14 12 4 27m5-38q25 19 9 44m-1-54q36 24 14 61" strokeWidth="4" />
  </> },
  MCD: { paper: "#f1d9ab", ink: "#873f29", drawing: <>
    <path d="M87 156V91h146v65M105 156v-45h27v45m18-44h65v28h-65z" />
    <path fill="var(--ink)" d="M78 91l19-38h126l19 38z" />
    {[0,1,2,3].map(i => <path key={i} fill="var(--paper)" d={`M${99+i*31} 53h15l${-8+i*5} 38h-20z`} />)}
    <path d="M78 91q10 18 20 0 11 18 21 0 10 18 20 0 11 18 21 0 11 18 21 0 10 18 20 0 10 18 20 0 10 18 19 0M60 156h200M169 112l-19 22m40-22-23 28m40-28-23 28M108 53V32h104v21" />
    <text x="160" y="47" fontSize="13" textAnchor="middle" letterSpacing="4" fill="var(--ink)" stroke="none">TO LET</text>
  </> },
  AAPL: { paper: "#d1e2d5", ink: "#174e39", drawing: <g transform="rotate(-12 160 95)">
    <rect x="116" y="21" width="88" height="148" rx="15" fill="var(--ink)" />
    <rect x="122" y="26" width="77" height="135" rx="11" />
    <path d="M150 34h21M151 152h19" strokeWidth="4" />
    <path d="M143 104a12 12 0 0 1 0-24 18 18 0 0 1 35 2 11 11 0 0 1 0 22z" />
    <path d="M100 75l-17-9m15 24H73m29 15-20 10m138-40 17-9m-15 24h25m-29 15 20 10" />
  </g> },
  COST: { paper: "#eccebc", ink: "#7d3424", drawing: <>
    <path d="M64 47h22l24 89h104m-112-21 118-9 15-45H90m24 0 10 52m17-52 4 50m25-50-3 48m30-48-8 47M96 80h132m-127 17 122-4" />
    <circle cx="121" cy="150" r="10" /><circle cx="204" cy="150" r="10" />
    <g transform="rotate(-10 166 60)"><rect x="118" y="27" width="98" height="57" rx="5" /><path d="M119 40h95" strokeWidth="9"/><path d="M130 56h35m-35 9h24" /><circle cx="194" cy="63" r="9" fill="var(--ink)" /></g>
  </> },
  NFLX: { paper: "#e8ccba", ink: "#892f27", drawing: <>
    <path d="M132 20l27 25 33-30M101 154l-10 11m126-11 10 11" />
    <rect x="66" y="46" width="188" height="108" rx="14" fill="var(--ink)" />
    <rect x="74" y="52" width="173" height="96" rx="10" />
    <rect x="84" y="60" width="122" height="80" rx="19" />
    <path d="M135 81v38l30-19z" fill="var(--ink)" />
    <circle cx="226" cy="77" r="9" /><circle cx="226" cy="101" r="9" />
    <path d="M219 119h14m-14 6h14m-14 6h14" />
  </> },
  UBER: { paper: "#d8e2e5", ink: "#25485b", drawing: <>
    <path d="M54 126v-17q0-10 17-14l20-4 30-35h67l37 35 26 6q13 3 13 14v15H54Z" />
    <path d="M107 91l20-28h28v28zm56 0V63h20l29 28z" fill="var(--ink)" />
    <path d="M169 99h15M68 105H56m195 0h10M29 145h262M80 72H52m12 9H32" />
    {[99,218].map(x=><g key={x}><circle cx={x} cy="127" r="18" fill="var(--ink)" /><circle cx={x} cy="127" r="9" /></g>)}
  </> },
};

export function StoryArt({ ticker }: { ticker: BusinessStory["ticker"] }) {
  const cover = covers[ticker];
  return <svg aria-hidden="true" viewBox="0 0 320 188" style={{ background: cover.paper, width: "100%", "--ink": cover.ink, "--paper": cover.paper } as React.CSSProperties}>
    <g stroke={cover.ink} strokeWidth="2.7" strokeLinejoin="round" strokeLinecap="round" fill={cover.paper}>
      {cover.drawing}
    </g>
  </svg>;
}
