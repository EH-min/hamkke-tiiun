import { Pressable, StyleSheet, Text, View } from 'react-native';
import { colors, type } from '@/config/theme';
import { Icon } from './Icon';

// Figma 하단 네비게이션/촬영 버튼: 가운데 촬영 액션. 머무는 탭이 아니라 누르면 onPress를 부른다.
export function CaptureTabButton({ onPress }: { onPress: () => void }) {
  return (
    <Pressable onPress={onPress} accessibilityRole="button" accessibilityLabel="촬영" style={styles.root}>
      {({ pressed }) => (
        <>
          {/* 흰 링은 흰 배경에서 안 보여서, 바깥에 구분선과 같은 색의 1px 테두리를 둘러 윤곽을 만든다 */}
          <View style={styles.outline}>
            <View style={[styles.circle, { backgroundColor: pressed ? colors.capturePressed : colors.captureFill }]}>
              <Icon name="camera" size={28} />
            </View>
          </View>
          <Text style={[type.navLabelBold, { color: colors.textSub }]}>촬영</Text>
        </>
      )}
    </Pressable>
  );
}

const styles = StyleSheet.create({
  root: { flex: 1, minHeight: 96, alignItems: 'center', gap: 6 },
  outline: { width: 68, height: 68, borderRadius: 34, borderWidth: 1, borderColor: colors.line, marginTop: -1 },
  circle: {
    width: 66,
    height: 66,
    borderRadius: 33,
    borderWidth: 5,
    borderColor: colors.raised,
    alignItems: 'center',
    justifyContent: 'center',
  },
});
