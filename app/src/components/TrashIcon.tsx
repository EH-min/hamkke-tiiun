import { SvgXml } from 'react-native-svg';
import { colors } from '@/config/theme';

// 휴지통 아이콘. Figma 아이콘 파일(iconXml)에는 없어서 같은 선 굵기로 직접 그렸다. 시안 아이콘을 받으면 iconXml로 옮긴다.
const xml = (color: string) =>
  `<svg width="24" height="24" viewBox="0 0 24 24" fill="none" xmlns="http://www.w3.org/2000/svg">` +
  `<path d="M4 7h16M10 11v6M14 11v6M6 7l1 11.2A2 2 0 0 0 9 20h6a2 2 0 0 0 2-1.8L18 7M9 7V4.5A.5.5 0 0 1 9.5 4h5a.5.5 0 0 1 .5.5V7" stroke="${color}" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"/>` +
  `</svg>`;

export function TrashIcon({ size = 24, color = colors.text }: { size?: number; color?: string }) {
  return <SvgXml xml={xml(color)} width={size} height={size} />;
}
