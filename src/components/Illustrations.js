'use client';

export function HeroRecoveryIllustration() {
  return (
    <svg viewBox="0 0 520 380" fill="none" role="img" aria-label="Dellivery NDR Rescue multilingual workflow illustration" style={{ width: '100%', height: 'auto', display: 'block' }}>
      <rect x="8" y="8" width="504" height="364" rx="16" fill="#FFFFFF" stroke="#D2DFEC" strokeWidth="1.5" />
      <rect x="24" y="24" width="472" height="44" rx="10" fill="#E9F3FC" />
      <circle cx="46" cy="46" r="6" fill="#123F73" />
      <circle cx="66" cy="46" r="6" fill="#1769AA" />
      <circle cx="86" cy="46" r="6" fill="#16834A" />
      <rect x="112" y="39" width="160" height="14" rx="7" fill="#C4DBF2" />
      <rect x="372" y="34" width="108" height="24" rx="12" fill="#123F73" />
      <text x="426" y="50" textAnchor="middle" fill="#FFFFFF" fontSize="11" fontWeight="700" fontFamily="Inter, sans-serif">IST · 4 Languages</text>

      {/* Left Node: Failed COD Parcel */}
      <rect x="30" y="96" width="142" height="114" rx="12" fill="#FEF6E6" stroke="#F2D394" strokeWidth="1.5" />
      <rect x="46" y="112" width="38" height="38" rx="8" fill="#D99A19" />
      <path d="M56 125L65 120L74 125V137L65 142L56 137V125Z" stroke="#FFFFFF" strokeWidth="2" strokeLinejoin="round" />
      <rect x="94" y="116" width="64" height="10" rx="5" fill="#7A4B00" opacity="0.75" />
      <rect x="94" y="134" width="46" height="8" rx="4" fill="#B7790A" opacity="0.5" />
      <text x="46" y="176" fill="#7A4B00" fontSize="12" fontWeight="700" fontFamily="Inter, sans-serif">COD NDR Event</text>
      <text x="46" y="194" fill="#946200" fontSize="10.5" fontFamily="Inter, sans-serif">Unreachable · Address</text>

      {/* Connector 1 */}
      <path d="M174 152H208" stroke="#1769AA" strokeWidth="2.5" strokeDasharray="4 4" />
      <circle cx="208" cy="152" r="4" fill="#1769AA" />

      {/* Center Node: Multilingual Chat */}
      <rect x="212" y="88" width="154" height="168" rx="14" fill="#F6FAFE" stroke="#BDD7F2" strokeWidth="1.5" />
      <text x="228" y="112" fill="#123F73" fontSize="12" fontWeight="700" fontFamily="Inter, sans-serif">Multilingual AI Chat</text>
      <rect x="226" y="124" width="124" height="30" rx="8" fill="#FFFFFF" stroke="#D2DFEC" />
      <text x="236" y="143" fill="#202B38" fontSize="10.5" fontWeight="600" fontFamily="Inter, sans-serif">EN: Tomorrow morning?</text>
      <rect x="236" y="162" width="118" height="30" rx="8" fill="#123F73" />
      <text x="246" y="181" fill="#FFFFFF" fontSize="10.5" fontWeight="600" fontFamily="Inter, sans-serif">HI: कल सुबह भेज दीजिए</text>
      <rect x="226" y="200" width="124" height="30" rx="8" fill="#E9F3FC" stroke="#BDD7F2" />
      <text x="236" y="219" fill="#123F73" fontSize="10.5" fontWeight="600" fontFamily="Inter, sans-serif">TA: ஆம், காலை சரி ✓</text>

      {/* Connector 2 */}
      <path d="M368 152H394" stroke="#16834A" strokeWidth="2.5" />
      <circle cx="394" cy="152" r="4" fill="#16834A" />

      {/* Right Node: Verified TMS Write-back */}
      <rect x="396" y="96" width="100" height="114" rx="12" fill="#EAF7F0" stroke="#B7E4CA" strokeWidth="1.5" />
      <circle cx="446" cy="134" r="20" fill="#16834A" />
      <path d="M437 134L443 140L456 127" stroke="#FFFFFF" strokeWidth="2.8" strokeLinecap="round" strokeLinejoin="round" />
      <text x="446" y="176" textAnchor="middle" fill="#16834A" fontSize="11.5" fontWeight="700" fontFamily="Inter, sans-serif">TMS Synced</text>
      <text x="446" y="194" textAnchor="middle" fill="#2A6F4A" fontSize="10" fontFamily="Inter, sans-serif">Idempotent</text>

      {/* Bottom Guardrail Strip */}
      <rect x="30" y="276" width="466" height="72" rx="12" fill="#123F73" />
      <text x="48" y="304" fill="#FFFFFF" fontSize="12" fontWeight="700" fontFamily="Inter, sans-serif">Safety &amp; Idempotency Guardrails</text>
      <rect x="48" y="316" width="104" height="20" rx="10" fill="rgba(255,255,255,0.16)" />
      <text x="100" y="330" textAnchor="middle" fill="#E9F3FC" fontSize="10" fontWeight="600" fontFamily="Inter, sans-serif">PII Masked</text>
      <rect x="162" y="316" width="112" height="20" rx="10" fill="rgba(255,255,255,0.16)" />
      <text x="218" y="330" textAnchor="middle" fill="#E9F3FC" fontSize="10" fontWeight="600" fontFamily="Inter, sans-serif">STOP Enforced</text>
      <rect x="284" y="316" width="112" height="20" rx="10" fill="rgba(255,255,255,0.16)" />
      <text x="340" y="330" textAnchor="middle" fill="#E9F3FC" fontSize="10" fontWeight="600" fontFamily="Inter, sans-serif">No Sundays (IST)</text>
      <rect x="406" y="316" width="76" height="20" rx="10" fill="#16834A" />
      <text x="444" y="330" textAnchor="middle" fill="#FFFFFF" fontSize="10" fontWeight="700" fontFamily="Inter, sans-serif">GET-First</text>
    </svg>
  );
}

export function ConsolePreviewIllustration() {
  return (
    <svg viewBox="0 0 540 340" fill="none" role="img" aria-label="Operations Console preview showing metrics, shipment queue, and human takeover" style={{ width: '100%', height: 'auto', display: 'block' }}>
      <rect x="4" y="4" width="532" height="332" rx="14" fill="#FFFFFF" stroke="#D2DFEC" strokeWidth="1.5" />
      {/* Top Bar */}
      <rect x="4" y="4" width="532" height="38" rx="14" fill="#123F73" />
      <rect x="4" y="24" width="532" height="18" fill="#123F73" />
      <text x="22" y="27" fill="#FFFFFF" fontSize="12" fontWeight="700" fontFamily="Inter, sans-serif">Dellivery Operations Console</text>
      <rect x="434" y="13" width="84" height="20" rx="10" fill="#16834A" />
      <text x="476" y="26" textAnchor="middle" fill="#FFFFFF" fontSize="10" fontWeight="700" fontFamily="Inter, sans-serif">Live IST</text>

      {/* Left Sidebar Strip */}
      <rect x="16" y="54" width="96" height="268" rx="10" fill="#F6F9FC" stroke="#D2DFEC" />
      <rect x="24" y="66" width="80" height="24" rx="6" fill="#123F73" />
      <rect x="32" y="75" width="48" height="6" rx="3" fill="#FFFFFF" />
      <rect x="24" y="98" width="80" height="22" rx="6" fill="#E9F3FC" />
      <rect x="32" y="106" width="54" height="6" rx="3" fill="#1769AA" />
      <rect x="32" y="134" width="50" height="6" rx="3" fill="#A7BED6" />
      <rect x="32" y="160" width="44" height="6" rx="3" fill="#A7BED6" />
      <rect x="32" y="186" width="52" height="6" rx="3" fill="#A7BED6" />

      {/* 4 KPI Cards */}
      {[
        { x: 124, bg: '#FFFFFF', border: '#D2DFEC', bar: '#123F73' },
        { x: 226, bg: '#FFFFFF', border: '#D2DFEC', bar: '#D99A19' },
        { x: 328, bg: '#FFFFFF', border: '#D2DFEC', bar: '#1769AA' },
        { x: 430, bg: '#EAF7F0', border: '#B7E4CA', bar: '#16834A' }
      ].map((c, idx) => (
        <g key={idx}>
          <rect x={c.x} y="54" width="92" height="58" rx="8" fill={c.bg} stroke={c.border} />
          <rect x={c.x + 10} y="65" width="54" height="6" rx="3" fill="#A7BED6" />
          <rect x={c.x + 10} y="82" width="38" height="16" rx="4" fill={c.bar} />
        </g>
      ))}

      {/* Shipment Table */}
      <rect x="124" y="124" width="398" height="198" rx="10" fill="#FFFFFF" stroke="#D2DFEC" />
      <rect x="124" y="124" width="398" height="30" rx="10" fill="#E9F3FC" />
      <rect x="124" y="140" width="398" height="14" fill="#E9F3FC" />
      <text x="138" y="143" fill="#123F73" fontSize="10" fontWeight="700" fontFamily="Inter, sans-serif">AWB · Customer · NDR Reason · Status · Actions</text>

      {[0, 1, 2, 3].map((row) => {
        const y = 166 + row * 38;
        const badgeColor = row === 0 ? '#16834A' : row === 2 ? '#D99A19' : '#1769AA';
        return (
          <g key={row}>
            <line x1="124" y1={y + 28} x2="522" y2={y + 28} stroke="#EAF0F6" />
            <rect x="138" y={y + 4} width="76" height="9" rx="4" fill="#123F73" opacity="0.85" />
            <rect x="228" y={y + 4} width="64" height="9" rx="4" fill="#4E5E71" opacity="0.5" />
            <rect x="308" y={y + 4} width="74" height="9" rx="4" fill="#4E5E71" opacity="0.5" />
            <rect x="396" y={y} width="62" height="18" rx="9" fill={badgeColor} opacity="0.16" />
            <rect x="406" y={y + 6} width="42" height="6" rx="3" fill={badgeColor} />
            <rect x="470" y={y} width="38" height="18" rx="6" fill="#123F73" />
          </g>
        );
      })}
    </svg>
  );
}
