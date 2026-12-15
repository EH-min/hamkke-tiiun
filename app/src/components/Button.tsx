import { ActivityIndicator, Pressable, StyleSheet, Text, type PressableProps } from 'react-native';
import { colors, type } from '@/config/theme';

// Figma 버튼/공통 버튼: 주·보조·삭제 × 기본·누름·비활성·로딩. 로딩 중에는 중복 실행을 막는다.
type Props = Omit<PressableProps, 'children' | 'style'> & {
  label: string;
  loadingLabel?: string;
  variant?: 'primary' | 'secondary' | 'danger';
  loading?: boolean;
};

export function Button({ label, loadingLabel = '처리 중…', variant = 'primary', loading, disabled, onPress, ...rest }: Props) {
  const inactive = !!disabled && !loading;
  const dark = variant !== 'secondary';

  return (
    <Pressable
      {...rest}
      disabled={!!disabled || !!loading}
      onPress={loading || disabled ? undefined : onPress}
      accessibilityRole="button"
      accessibilityLabel={label}
      accessibilityState={{ disabled: !!disabled || !!loading, busy: !!loading }}
      style={({ pressed }) => [
        styles.base,
        variant === 'primary' && { backgroundColor: pressed && !loading && !inactive ? colors.primaryButtonPressed : colors.primaryButtonFill },
        variant === 'secondary' && {
          backgroundColor: pressed && !loading && !inactive ? colors.surface : colors.raised,
          borderWidth: 1,
          borderColor: colors.gray500,
        },
        variant === 'danger' && { backgroundColor: colors.tomatoText },
        // 누름 상태의 삭제 버튼은 먹색 오버레이를 덧입힌다.
        variant === 'danger' && pressed && !loading && !inactive && styles.dangerPressed,
        inactive && styles.inactive,
      ]}
    >
      {loading && <ActivityIndicator size="small" color={dark ? colors.onPrimary : colors.text} />}
      <Text style={[type.buttonLabel, { flexShrink: 1, textAlign: 'center', color: inactive ? colors.textSub : dark ? colors.onPrimary : colors.text }]}>
        {loading ? loadingLabel : label}
      </Text>
    </Pressable>
  );
}

const styles = StyleSheet.create({
  base: {
    minHeight: 52,
    paddingVertical: 10,
    borderRadius: 14,
    paddingHorizontal: 18,
    flexDirection: 'row',
    alignItems: 'center',
    justifyContent: 'center',
    gap: 8,
  },
  inactive: { backgroundColor: colors.surface, borderWidth: 0 },
  dangerPressed: { opacity: 0.86 }, // ponytail: 오버레이 대신 투명도. 정확한 색이 필요하면 View 오버레이로 교체
});
