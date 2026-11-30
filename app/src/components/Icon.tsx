import { SvgXml } from 'react-native-svg';
import { iconXml, type IconName } from './iconXml';

// Figma 아이콘은 SVG 원본 그대로 그린다. 크기는 원본(24, 촬영 28)이고, 지정하지 않으면 24.
export function Icon({ name, size = 24 }: { name: IconName; size?: number }) {
  return <SvgXml xml={iconXml[name]} width={size} height={size} />;
}
