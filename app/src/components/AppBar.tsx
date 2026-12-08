import type { ReactNode } from 'react';
import { Pressable, StyleSheet, Text, View } from 'react-native';
import { colors, type } from '@/config/theme';
import { Icon } from './Icon';
import type { IconName } from './iconXml';

// Figma 상단 앱 바/바: 높이 64. 탭형은 제목 + 알림, 상세형은 뒤로 가기 + 제목 + 더보기.
// 상태 표시줄 인셋은 화면에서 적용한다.
type Props = {
  title?: string;
  /** 가입 진행 단계(1~3). 오른쪽에 막대 3개로 보여 준다 (Figma 가입 진행). */
  step?: 1 | 2 | 3;
  variant?: 'tab' | 'detail';
  onBack?: () => void;
  /** 상세형 왼쪽 버튼 모양. 편집을 닫는 화면(기록 수정)은 ✕를 쓴다. 기본은 뒤로 가기. */
  leftIcon?: 'back' | 'close';
  /** 오른쪽 버튼을 누를 때. 없으면 버튼을 그리지 않는다. */
  onRightPress?: () => void;
  /** 오른쪽 버튼의 아이콘과 동작을 직접 정할 때(예: 기록 삭제 휴지통). 있으면 onRightPress보다 먼저 쓴다. */
  rightAction?: { label: string; icon: ReactNode; onPress: () => void; disabled?: boolean };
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

export function AppBar({ title, step, variant = 'tab', onBack, leftIcon = 'back', onRightPress, rightAction }: Props) {
  const detail = variant === 'detail';
  return (
    <View style={[styles.bar, { paddingLeft: detail ? 8 : 24 }]}>
      {detail && <IconButton icon={leftIcon} label={leftIcon === 'close' ? '닫기' : '뒤로 가기'} onPress={() => onBack?.()} />}
      {title ? (
        <Text style={[type.appBarTitle, styles.title]} numberOfLines={1} accessibilityRole="header">
          {title}
        </Text>
      ) : (
        <View style={styles.title} />
      )}
      {step && (
        <View style={styles.steps} accessible accessibilityLabel={`가입 진행 ${step}/3`}>
          {[1, 2, 3].map((n) => (
            <View key={n} style={[styles.stepBar, { backgroundColor: n < step ? colors.gray700 : n === step ? colors.green700 : colors.line }]} />
          ))}
        </View>
      )}
      {rightAction ? (
        <Pressable
          onPress={rightAction.onPress}
          disabled={rightAction.disabled}
          accessibilityRole="button"
          accessibilityLabel={rightAction.label}
          accessibilityState={{ disabled: !!rightAction.disabled }}
          android_ripple={{ color: colors.line, radius: 24, borderless: true }}
          style={[styles.iconButton, rightAction.disabled && { opacity: 0.4 }]}
        >
          {rightAction.icon}
        </Pressable>
      ) : (
        onRightPress && <IconButton icon={detail ? 'more' : 'bell'} label={detail ? '더보기' : '알림'} onPress={onRightPress} />
      )}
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
  steps: { flexDirection: 'row', gap: 6, marginRight: 12 },
  stepBar: { width: 26, height: 4, borderRadius: 2 },
  iconButton: { width: 48, height: 48, borderRadius: 24, alignItems: 'center', justifyContent: 'center' },
});
