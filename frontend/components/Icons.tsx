// 작은 선형 아이콘 (lucide 스타일). currentColor 를 쓴다.
type P = { size?: number };
const svg = (d: React.ReactNode, size = 16) => (
  <svg width={size} height={size} viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">{d}</svg>
);
export const IconDb = ({ size }: P) => svg(<><ellipse cx="12" cy="5" rx="8" ry="3" /><path d="M4 5v6c0 1.7 3.6 3 8 3s8-1.3 8-3V5" /><path d="M4 11v6c0 1.7 3.6 3 8 3s8-1.3 8-3v-6" /></>, size);
export const IconBucket = ({ size }: P) => svg(<><path d="M4 7h16l-1.6 11.2a2 2 0 0 1-2 1.8H7.6a2 2 0 0 1-2-1.8L4 7z" /><path d="M3 7c0-1.7 4-3 9-3s9 1.3 9 3" /></>, size);
export const IconKey = ({ size }: P) => svg(<><circle cx="7.5" cy="15.5" r="4.5" /><path d="m10.7 12.3 9.3-9.3M17 6l3 3M14 9l2 2" /></>, size);
export const IconUpload = ({ size }: P) => svg(<><path d="M12 15V3M7 8l5-5 5 5" /><path d="M20 15v4a2 2 0 0 1-2 2H6a2 2 0 0 1-2-2v-4" /></>, size);
export const IconPlus = ({ size }: P) => svg(<path d="M12 5v14M5 12h14" />, size);
export const IconCopy = ({ size }: P) => svg(<><rect x="9" y="9" width="12" height="12" rx="2" /><path d="M5 15H4a1 1 0 0 1-1-1V4a1 1 0 0 1 1-1h10a1 1 0 0 1 1 1v1" /></>, size);
export const IconLink = ({ size }: P) => svg(<><path d="M10 13a5 5 0 0 0 7.5.5l3-3a5 5 0 0 0-7-7l-1.7 1.7" /><path d="M14 11a5 5 0 0 0-7.5-.5l-3 3a5 5 0 0 0 7 7l1.7-1.7" /></>, size);
export const IconGlobe = ({ size }: P) => svg(<><circle cx="12" cy="12" r="9" /><path d="M3 12h18M12 3a14 14 0 0 1 0 18M12 3a14 14 0 0 0 0 18" /></>, size);
export const IconLock = ({ size }: P) => svg(<><rect x="4" y="11" width="16" height="10" rx="2" /><path d="M8 11V7a4 4 0 0 1 8 0v4" /></>, size);
export const IconX = ({ size }: P) => svg(<path d="M18 6 6 18M6 6l12 12" />, size);
export const IconSun = ({ size }: P) => svg(<><circle cx="12" cy="12" r="4" /><path d="M12 2v2M12 20v2M4.9 4.9l1.4 1.4M17.7 17.7l1.4 1.4M2 12h2M20 12h2M4.9 19.1l1.4-1.4M17.7 6.3l1.4-1.4" /></>, size);
export const IconMoon = ({ size }: P) => svg(<path d="M21 12.8A9 9 0 1 1 11.2 3a7 7 0 0 0 9.8 9.8z" />, size);
export const IconLogout = ({ size }: P) => svg(<><path d="M9 21H5a2 2 0 0 1-2-2V5a2 2 0 0 1 2-2h4" /><path d="m16 17 5-5-5-5M21 12H9" /></>, size);
export const IconCheck = ({ size }: P) => svg(<path d="M20 6 9 17l-5-5" />, size);
export const IconChevron = ({ size }: P) => svg(<path d="m9 18 6-6-6-6" />, size);
export const IconShield = ({ size }: P) => svg(<path d="M12 22s8-4 8-10V5l-8-3-8 3v7c0 6 8 10 8 10z" />, size);
export const IconActivity = ({ size }: P) => svg(<path d="M22 12h-4l-3 9L9 3l-3 9H2" />, size);
export const Logo = ({ size = 16 }: P) => svg(<><ellipse cx="12" cy="6" rx="7" ry="2.6" /><path d="M5 6v6c0 1.4 3.1 2.6 7 2.6s7-1.2 7-2.6V6" /><path d="M5 12v6c0 1.4 3.1 2.6 7 2.6s7-1.2 7-2.6v-6" /></>, size);
export const IconInfo = ({ size }: P) => svg(<><circle cx="12" cy="12" r="9" /><path d="M12 11v5M12 8h.01" /></>, size);
export const IconUser = ({ size }: P) => svg(<><circle cx="12" cy="8" r="4" /><path d="M4 21a8 8 0 0 1 16 0" /></>, size);
export const IconTrash = ({ size }: P) => svg(<><path d="M3 6h18M8 6V4a1 1 0 0 1 1-1h6a1 1 0 0 1 1 1v2M19 6l-1 14a2 2 0 0 1-2 2H8a2 2 0 0 1-2-2L5 6" /></>, size);
export const IconDownload = ({ size }: P) => svg(<><path d="M12 3v12M7 10l5 5 5-5" /><path d="M20 15v4a2 2 0 0 1-2 2H6a2 2 0 0 1-2-2v-4" /></>, size);
export const IconEye = ({ size }: P) => svg(<><path d="M2 12s3.5-7 10-7 10 7 10 7-3.5 7-10 7S2 12 2 12z" /><circle cx="12" cy="12" r="3" /></>, size);
export const IconFolder = ({ size }: P) => svg(<path d="M3 7a2 2 0 0 1 2-2h4l2 2h8a2 2 0 0 1 2 2v8a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2V7z" />, size);
export const IconRefresh = ({ size }: P) => svg(<><path d="M21 12a9 9 0 1 1-3-6.7L21 8" /><path d="M21 3v5h-5" /></>, size);
export const IconHistory = ({ size }: P) => svg(<><path d="M3 12a9 9 0 1 0 3-6.7L3 8" /><path d="M3 3v5h5" /><path d="M12 7v5l3 2" /></>, size);
export const IconArrowRight = ({ size }: P) => svg(<path d="M5 12h14M13 6l6 6-6 6" />, size);
