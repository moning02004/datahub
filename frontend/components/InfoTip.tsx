import { IconInfo } from "./Icons";

/** i 아이콘에 마우스를 올리거나 키보드로 포커스하면 설명이 뜬다 (스크립트 없이 CSS) */
export default function InfoTip({ label, children }: { label: string; children: React.ReactNode }) {
  return (
    <span className="infotip">
      <button type="button" className="infotip-btn" aria-label={label}><IconInfo size={15} /></button>
      <span role="tooltip" className="infotip-pop">{children}</span>
    </span>
  );
}
