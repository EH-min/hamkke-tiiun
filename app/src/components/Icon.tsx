import { View } from 'react-native';
import { SvgXml } from 'react-native-svg';
import { iconXml, type IconName } from './iconXml';

// Figma 아이콘은 SVG 원본 그대로 그린다. 크기는 원본(24, 촬영 28)이고, 지정하지 않으면 24.
export function Icon({ name, size = 24 }: { name: IconName; size?: number }) {
  return <SvgXml xml={iconXml[name]} width={size} height={size} />;
}

/** 행 오른쪽 꺾쇠. 시안은 뒤로 가기 아이콘을 반대로 돌려 쓴다. */
export function Chevron({ size = 19 }: { size?: number }) {
  return (
    <View style={{ transform: [{ rotate: '180deg' }] }}>
      <Icon name="back" size={size} />
    </View>
  );
}
