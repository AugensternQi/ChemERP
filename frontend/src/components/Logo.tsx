export function LogoMark({ size = 28 }: { size?: number }) {
  return (
    <svg width={size} height={size} viewBox="0 0 32 32" aria-hidden>
      <rect width="32" height="32" rx="8" fill="#0b6e75" />
      <path d="M16 5.5l9.1 5.25v10.5L16 26.5l-9.1-5.25v-10.5z" fill="none" stroke="#fff" strokeWidth="2.2" />
      <path d="M16 9.6l5.5 3.2" stroke="#99f6e4" strokeWidth="1.6" strokeLinecap="round" />
      <circle cx="16" cy="16" r="3.4" fill="#5eead4" />
    </svg>
  )
}

export function Logo({ collapsed }: { collapsed?: boolean }) {
  return (
    <div className="logo">
      <LogoMark />
      {!collapsed && (
        <div className="logo-text">
          <span className="logo-name">ChemERP</span>
          <span className="logo-sub">化贸云 · 进销存</span>
        </div>
      )}
    </div>
  )
}
