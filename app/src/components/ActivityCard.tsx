import { useState } from 'react';
import { Pressable, StyleSheet, Text, View } from 'react-native';
import { SvgXml } from 'react-native-svg';
import { colors, fonts } from '@/config/theme';
import { iconXml } from './iconXml';

// S4 홈 ② 오늘 아이와 함께 (02-ux.md S4, 피그마 11-01 최종 개선안).
// 활동 제목과 아이에게 물어볼 질문은 접지 않고 보여 주고, 활동 방법만 펼친다.
// 추천이 없으면(활동 API 실패 등) 지금 상태나 단계의 질문만 보여 준다(title·description 없이).
type Props = { title?: string; description?: string; question: string };

export function ActivityCard({ title, description, question }: Props) {
  const [open, setOpen] = useState(false);
  const canOpen = !!description;

  const head = (
    <>
      <View style={styles.headerRow}>
        <Text style={styles.header}>오늘 아이와 함께</Text>
        {canOpen && <SvgXml xml={iconXml[open ? 'fold' : 'unfold']} width={13.65} height={7.65} />}
      </View>
      {!!title && <Text style={styles.title}>{title}</Text>}
    </>
  );

  return (
    <View style={styles.card}>
      {canOpen ? (
        <Pressable onPress={() => setOpen((v) => !v)} accessibilityRole="button" accessibilityState={{ expanded: open }} accessibilityLabel={`오늘 아이와 함께, ${title ?? ''}`} accessibilityHint={open ? '방법 접기' : '방법 보기'}>
          {head}
        </Pressable>
      ) : (
        <View accessible accessibilityLabel={`오늘 아이와 함께${title ? `, ${title}` : ''}`}>{head}</View>
      )}
      <Text accessibilityLabel={`아이에게 이렇게 물어보세요. ${question}`} style={styles.question}>{`“${question}”`}</Text>
      {open && !!description && <Text style={styles.description}>{description}</Text>}
    </View>
  );
}

const styles = StyleSheet.create({
  card: { borderRadius: 12, backgroundColor: colors.surface, paddingTop: 12, paddingHorizontal: 14, paddingBottom: 14 },
  headerRow: { flexDirection: 'row', alignItems: 'center', justifyContent: 'space-between', minHeight: 20 },
  header: { fontFamily: fonts.medium, fontSize: 12, lineHeight: 18, color: colors.textSub },
  title: { marginTop: 4, fontFamily: fonts.semibold, fontSize: 16, lineHeight: 23, color: colors.text },
  // 왼쪽 막대는 질문이 여러 줄이어도 글 전체 높이를 따르도록 왼쪽 테두리로 그린다.
  question: { marginTop: 6, paddingLeft: 8, borderLeftWidth: 2, borderLeftColor: colors.gray300, fontFamily: fonts.medium, fontSize: 14, lineHeight: 21, color: colors.text },
  description: { marginTop: 10, fontFamily: fonts.regular, fontSize: 14, lineHeight: 22, color: colors.textSub },
});
