import { Pressable, StyleSheet, Text, View } from 'react-native';
import { colors, type } from '@/config/theme';
import { Icon } from './Icon';
import type { IconName } from './iconXml';

// Figma 상단 앱 바/바: 높이 64. 탭형은 제목 + 알림, 상세형은 뒤로 가기 + 제목 + 더보기.
// 상태 표시줄 인셋은 화면에서 적용한다.
type Props = {
  title: string;
  variant?: 'tab' | 'detail';
  onBack?: () => void;
  /** 오른쪽 버튼을 누를 때. 없으면 버튼을 그리지 않는다. */
  onRightPress?: () => void;
};

function IconButton({ icon, label, onPress }: { icon: IconName; label: string; onPress: () => void }) {
  return (
    <Pressable
      onPress={onPress}
      accessibilityRole="button"
      accessibilityLabel={label}
      android_ripple={{ color: colors.line, radius: 24, borderless: true }}
      style={styles.iconButton}
    >
      <Icon name={icon} />
    </Pressable>
  );
}

export function AppBar({ title, variant = 'tab', onBack, onRightPress }: Props) {
  const detail = variant === 'detail';
  return (
    <View style={[styles.bar, { paddingLeft: detail ? 8 : 24 }]}>
      {detail && <IconButton icon="back" label="뒤로 가기" onPress={() => onBack?.()} />}
      <Text style={[type.appBarTitle, styles.title]} numberOfLines={1} accessibilityRole="header">
        {title}
      </Text>
      {onRightPress && <IconButton icon={detail ? 'more' : 'bell'} label={detail ? '더보기' : '알림'} onPress={onRightPress} />}
    </View>
  );
}

const styles = StyleSheet.create({
  bar: {
    height: 64,
    paddingRight: 12,
    flexDirection: 'row',
    alignItems: 'center',
    gap: 8,
    backgroundColor: colors.raised,
  },
  title: { flex: 1, color: colors.text },
  iconButton: { width: 48, height: 48, borderRadius: 24, alignItems: 'center', justifyContent: 'center' },
});
