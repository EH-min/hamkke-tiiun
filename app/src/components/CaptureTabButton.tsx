import { Pressable, StyleSheet, Text, View } from 'react-native';
import { colors, type } from '@/config/theme';
import { Icon } from './Icon';

// Figma 하단 네비게이션/촬영 버튼: 가운데 촬영 액션. 머무는 탭이 아니라 누르면 onPress를 부른다.
export function CaptureTabButton({ onPress }: { onPress: () => void }) {
  return (
    <Pressable onPress={onPress} accessibilityRole="button" accessibilityLabel="촬영" style={styles.root}>
      {({ pressed }) => (
        <>
          <View style={[styles.circle, { backgroundColor: pressed ? colors.capturePressed : colors.captureFill }]}>
            <Icon name="camera" size={28} />
          </View>
          <Text style={[type.navLabelBold, { color: colors.textSub }]}>촬영</Text>
        </>
      )}
    </Pressable>
  );
}

const styles = StyleSheet.create({
  root: { flex: 1, height: 96, alignItems: 'center', gap: 6 },
  circle: {
    width: 66,
    height: 66,
    borderRadius: 33,
    borderWidth: 5,
    borderColor: colors.raised,
    alignItems: 'center',
    justifyContent: 'center',
    elevation: 6,
    shadowColor: colors.captureShadow,
    shadowOffset: { width: 0, height: 6 },
    shadowRadius: 14,
    shadowOpacity: 1,
  },
});
