// A roadside diner, printed in two inks on the same warm paper as the harbour.
export function Restaurant() {
  const ink = "#743a26", red = "#b64c30", paper = "#fff4d8";
  return <svg viewBox="0 0 500 300" aria-hidden="true" fill="none" stroke={ink}
    strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round">
    <rect width="500" height="300" fill="#f3dfb7" stroke="none" />
    <circle cx="320" cy="129" r="106" fill={paper} stroke="none" />
    <path d="M0 103h145m-89-11h42m29 23h58M374 75h126m-56-10h31m-84 19h45" stroke={paper} />
    <g fill="#c9bd8e" stroke="none">
      {[0, 22, 47, 132, 152, 417, 446, 468, 491].map((x, i) =>
        <path key={x} transform={`translate(${x} 230) scale(1 ${.6 + i % 3 * .29})`} d="M-30 0L-13-42h-10l14-30h-7L0-120l16 48H9l14 30H13L30 0Z" />)}
    </g>
    <path fill={paper} d="M0 230h500v70H0" stroke="none" />
    <path d="M0 230h500M27 239h452M0 270h500M43 252h84m73 0h114m73 0h77" />
    <g fill={paper}>
      <path d="M82 230V82h9v148m-19 0v-9h29v9" />
      <circle cx="86" cy="90" r="47" fill={red} />
      <circle cx="86" cy="90" r="41" stroke={paper} />
      <path d="M60 85c3-25 49-25 52 0zM60 98h52q-2 12-10 12H70q-9 0-10-12z" />
      <path d="M60 92h52" strokeWidth="7" />
      <path d="M57 91h16l10 4 9-4h23" stroke={paper} />
      <path d="M155 230v-88h255v88z" />
      <path d="M156 211h253v18H156z" fill={red}/>
      <path d="M175 121V90h215v31" fill={red} />
      <text x="283" y="111" textAnchor="middle" fill={paper} stroke="none" fontFamily="Georgia, serif" fontSize="15" letterSpacing="4">HAMBURGERS</text>
      {[168, 315].map(x => <g key={x} transform={`translate(${x} 158)`}>
        <path d="M0 0h82v44H0z" fill={ink} />
        <path d="M4 4h73L4 37Z" fill="#986047" stroke="none" />
        <path d="M27 1v42M55 1v42M7 19l9-10m-4 15L23 12" stroke={paper} />
        <path d="M-4 44h90v6H-4z" />
      </g>)}
      <path d="M260 230v-72h45v72zM266 165h33v58h-33z" />
      <path d="M266 165h33v36h-33z" fill={ink} />
      <path d="M140 146l17-27h251l17 27z" />
      {Array.from({length: 15}, (_, i) => <path key={i} fill={i % 2 ? paper : red}
        d={`M${140+i*19} 146l${17-i*34/15} -27h${251/15}L${159+i*19} 146v3a9.5 7 0 0 1-19 0z`} />)}
      <path d="M144 230h277v5H144z" />
    </g>
  </svg>;
}
