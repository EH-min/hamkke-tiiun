import { Image, Pressable, StyleSheet, Text, View } from 'react-native';
import { colors, fonts } from '@/config/theme';
import { kitImage } from '@/services/kits';
import { formatMonthDay } from '@/services/kst';
import { finishedAt } from '@/services/cultivation';
import type { CultivationDoc } from '@/types/cultivation';

// 수확 없이 끝낸 지난 재배 카드 (Figma "지난 기록 보기"): 키트 사진 + 이름 + "11월 24일 ~ 12월 2일 · 기록 2개" + [기록 보기 ›]. 앨범이 없어서 기록 목록(S8)으로 간다.
// count가 undefined면 아직 세는 중이라 기록 수를 빼고 보여 준다.
export function EndedCultivationCard({ cultivation, count, onPress }: { cultivation: CultivationDoc; count?: number; onPress: () => void }) {
  const photo = kitImage(cultivation.kit_id);
  const period = `${formatMonthDay(cultivation.planted_at)} ~ ${formatMonthDay(finishedAt(cultivation))}`;
  const sub = count === undefined ? period : `${period} · 기록 ${count}개`;
  return (
    <Pressable onPress={onPress} accessibilityRole="button" accessibilityLabel={`${cultivation.plant_name}, ${sub}, 기록 보기`} style={styles.card}>
      {photo ? <Image source={photo} style={styles.photo} accessibilityIgnoresInvertColors /> : <View style={[styles.photo, { backgroundColor: colors.surface }]} />}
      <View style={styles.texts}>
        <View style={styles.top}>
          <Text style={styles.name} numberOfLines={1}>
            {cultivation.plant_name}
          </Text>
          <Text style={styles.link}>기록 보기 ›</Text>
        </View>
        <Text style={styles.sub} numberOfLines={1}>
          {sub}
        </Text>
      </View>
    </Pressable>
  );
}

const styles = StyleSheet.create({
  card: { minHeight: 86, flexDirection: 'row', alignItems: 'center', gap: 12, paddingHorizontal: 12, borderRadius: 10, borderWidth: 1, borderColor: colors.line, backgroundColor: colors.raised },
  photo: { width: 48, height: 48, borderRadius: 24, backgroundColor: colors.surface },
  texts: { flex: 1, gap: 4 },
  top: { flexDirection: 'row', alignItems: 'center', justifyContent: 'space-between', gap: 8 },
  name: { flex: 1, fontFamily: fonts.bold, fontSize: 17, lineHeight: 24, color: colors.text },
  link: { fontFamily: fonts.bold, fontSize: 12, lineHeight: 18, color: colors.green800 },
  sub: { fontFamily: fonts.regular, fontSize: 12, lineHeight: 18, color: colors.textSub },
});
