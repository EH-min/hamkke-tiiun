import { useState } from 'react';
import { Pressable, StyleSheet, Text, View } from 'react-native';
import { colors, fonts } from '@/config/theme';
import type { FamilyActivity } from '@/types/api';

// Figma S4 홈 · PR #5 "가족 활동 추천 카드": 아이와 해볼 활동(머리글) + 활동 이름 + 활동 방법 + 아이에게 해볼 질문(왼쪽 막대).
// 선택형 활동이다. 활동 카드가 보이는 날에는 홈에서 아이에게 던질 질문을 이 카드에만 보여 준다(재배 가이드의 질문은 로드맵에서 본다).
// AI가 쓴 활동 방법이 시안(한 줄)보다 길 수 있어서, 방법은 2줄까지만 보이고 넘치면 머리글 오른쪽의 [더 보기]로 같은 카드 안에서 펼친다.
const COLLAPSED_LINES = 2;

export function ActivityCard({ activity }: { activity: FamilyActivity }) {
  const [open, setOpen] = useState(false);
  const [lines, setLines] = useState(0); // 접지 않았을 때의 줄 수. 숨은 복사본으로 잰다
  const long = lines > COLLAPSED_LINES;

  const top = (
    <>
      <View style={styles.headerRow}>
        <Text style={styles.header}>아이와 해볼 활동</Text>
        {long ? <Text style={styles.more}>{open ? '접기' : '더 보기'}</Text> : null}
      </View>
      <Text style={styles.title}>{activity.title}</Text>
      <Text numberOfLines={open ? undefined : COLLAPSED_LINES} style={styles.description}>
        {activity.description}
      </Text>
    </>
  );

  return (
    <View style={styles.card}>
      {long ? (
        <Pressable onPress={() => setOpen((v) => !v)} accessibilityRole="button" accessibilityState={{ expanded: open }} accessibilityLabel={`아이와 해볼 활동, ${activity.title}. ${activity.description}`} accessibilityHint={open ? '접기' : '전체 보기'}>
          {top}
        </Pressable>
      ) : (
        <View accessible accessibilityLabel={`아이와 해볼 활동, ${activity.title}. ${activity.description}`}>{top}</View>
      )}
      <Text accessibilityLabel={`아이에게 이렇게 물어보세요. ${activity.childQuestion}`} style={styles.question}>{`“${activity.childQuestion}”`}</Text>
      {/* 줄 수를 재기 위한 보이지 않는 복사본(같은 폭, 접지 않음) */}
      <View pointerEvents="none" accessibilityElementsHidden importantForAccessibility="no-hide-descendants" style={styles.measure}>
        <Text onTextLayout={(e) => setLines(e.nativeEvent.lines.length)} style={styles.description}>
          {activity.description}
        </Text>
      </View>
    </View>
  );
}

const styles = StyleSheet.create({
  // 시안 카드는 테두리 1이 포함된 크기라 안쪽 여백은 시안 값에서 1씩 뺀다.
  card: { borderRadius: 12, borderWidth: 1, borderColor: colors.line, backgroundColor: colors.raised, paddingTop: 11, paddingHorizontal: 14, paddingBottom: 21 },
  headerRow: { flexDirection: 'row', alignItems: 'center', justifyContent: 'space-between' },
  header: { fontFamily: fonts.semibold, fontSize: 13, lineHeight: 19, color: colors.green800 },
  more: { fontFamily: fonts.semibold, fontSize: 13, lineHeight: 19, color: colors.green800 },
  title: { marginTop: 3, fontFamily: fonts.bold, fontSize: 19, lineHeight: 26, color: colors.text },
  description: { marginTop: 7, fontFamily: fonts.regular, fontSize: 14, lineHeight: 22, color: colors.textSub },
  // 왼쪽 막대(시안 2×20)는 질문이 여러 줄이어도 글 전체 높이를 따르도록 왼쪽 테두리로 그린다.
  question: { marginTop: 11, paddingLeft: 8, borderLeftWidth: 2, borderLeftColor: colors.green800, fontFamily: fonts.medium, fontSize: 14, lineHeight: 21, color: colors.text },
  // 터치를 가로채지 않도록 View로 감싸고 pointerEvents none을 준다
  measure: { position: 'absolute', left: 14, right: 14, top: 0, opacity: 0 },
});
