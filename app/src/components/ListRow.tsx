import { Image, Pressable, StyleSheet, Text, View, type ImageSourcePropType } from 'react-native';
import { colors, fonts } from '@/config/theme';
import { Chevron } from './Icon';

// Figma S4 최근 기록 행: 사진 55 + 일기 첫 줄(한 줄 말줄임) + "날짜 · 단계 이름" + 꺾쇠. 높이 71, 아래 구분선.
export function ListRow({ title, subtitle, image, onPress, subtitleColor }: { title: string; subtitle: string; image: ImageSourcePropType | null; onPress?: () => void; subtitleColor?: string }) {
  const Row = onPress ? Pressable : View; // 이동할 곳이 없으면 눌리지 않는 행으로 둔다
  return (
    <Row {...(onPress ? { onPress, accessibilityRole: 'button' as const } : {})} accessibilityLabel={`${title}, ${subtitle}`} style={styles.row}>
      {image ? <Image source={image} style={styles.photo} accessibilityIgnoresInvertColors /> : <View style={[styles.photo, styles.photoEmpty]} />}
      <View style={styles.texts}>
        <Text style={styles.title} numberOfLines={1}>
          {title}
        </Text>
        <Text style={[styles.subtitle, subtitleColor ? { color: subtitleColor } : null]} numberOfLines={1}>
          {subtitle}
        </Text>
      </View>
      {onPress && (
        <View style={styles.chevron}>
          <Chevron />
        </View>
      )}
    </Row>
  );
}

const styles = StyleSheet.create({
  row: { minHeight: 71, paddingBottom: 8, flexDirection: 'row', alignItems: 'flex-start', gap: 13, paddingRight: 8, borderBottomWidth: 1, borderBottomColor: colors.line },
  photo: { width: 55, height: 55, marginTop: 3, borderRadius: 8 },
  photoEmpty: { backgroundColor: colors.surface },
  texts: { flex: 1, marginTop: 7 },
  title: { fontFamily: fonts.bold, fontSize: 15, lineHeight: 21, color: colors.text },
  subtitle: { marginTop: 6, fontFamily: fonts.medium, fontSize: 13, lineHeight: 19, color: colors.textSub },
  chevron: { marginTop: 21 },
});
