import { Image, Pressable, StyleSheet, Text, View, type ImageSourcePropType } from 'react-native';
import { colors, fonts } from '@/config/theme';

// Figma S4 최근 기록·지난 앨범 행: 사진 52 + 제목 + 보조 줄 + ›. 높이 68.
export function ListRow({ title, subtitle, image, onPress }: { title: string; subtitle: string; image: ImageSourcePropType | null; onPress: () => void }) {
  return (
    <Pressable onPress={onPress} accessibilityRole="button" accessibilityLabel={`${title}, ${subtitle}`} style={styles.row}>
      {image ? <Image source={image} style={styles.photo} accessibilityIgnoresInvertColors /> : <View style={[styles.photo, styles.photoEmpty]} />}
      <View style={styles.texts}>
        <Text style={styles.title} numberOfLines={1}>
          {title}
        </Text>
        <Text style={styles.subtitle} numberOfLines={1}>
          {subtitle}
        </Text>
      </View>
      <Text style={styles.chevron} importantForAccessibility="no">
        ›
      </Text>
    </Pressable>
  );
}

const styles = StyleSheet.create({
  row: {
    height: 68,
    flexDirection: 'row',
    alignItems: 'center',
    gap: 12,
    paddingLeft: 8,
    paddingRight: 16,
    borderRadius: 20,
    borderWidth: 1,
    borderColor: colors.line,
    backgroundColor: colors.raised,
  },
  photo: { width: 52, height: 52, borderRadius: 12 },
  photoEmpty: { backgroundColor: colors.surface },
  texts: { flex: 1 },
  title: { fontFamily: fonts.bold, fontSize: 15, lineHeight: 21, color: colors.text },
  subtitle: { fontFamily: fonts.regular, fontSize: 12, lineHeight: 16, color: colors.textSub },
  chevron: { fontFamily: fonts.medium, fontSize: 19, lineHeight: 26, color: colors.green800 },
});
