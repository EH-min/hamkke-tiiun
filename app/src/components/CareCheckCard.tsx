import { Alert, Linking, Pressable, Text, View } from 'react-native';
import { colors, fonts } from '@/config/theme';
import type { CareView } from '@/hooks/useCarePlan';
import { formatMonthDay } from '@/services/kst';

export function CareCheckCard({ care }: { care: CareView }) {
  const check = care.plan?.check;
  if (!check || care.plan?.source !== 'care_graph') return null;
  return (
    <View style={{ backgroundColor: colors.surface, padding: 16, borderRadius: 12, gap: 8 }}>
      <Text accessibilityRole="header" style={{ fontFamily: fonts.semibold, fontSize: 16, lineHeight: 23, color: colors.text }}>
        {check.title}
      </Text>
      <Text style={{ fontFamily: fonts.regular, fontSize: 14, lineHeight: 21, color: colors.gray700 }}>{check.reason}</Text>
      {check.items.map(({ fact_id, text, state, done_date }) => (
        <Text
          key={fact_id}
          style={{ fontFamily: fonts.medium, fontSize: 14, lineHeight: 21, color: state === 'done' ? colors.gray700 : colors.text }}
        >
          {state === 'done' ? '✓ ' : '· '}
          {text}
          {state === 'done' && done_date ? ' · ' + formatMonthDay(done_date) + '에 했어요' : ''}
        </Text>
      ))}
      {check.source_url.startsWith('https://') && (
        <Pressable
          accessibilityRole="link"
          style={{ minHeight: 44, justifyContent: 'center' }}
          onPress={() => Linking.openURL(check.source_url).catch(() => Alert.alert('출처를 열지 못했어요'))}
        >
          <Text style={{ color: colors.green800, fontFamily: fonts.semibold }}>출처 보기 ↗</Text>
        </Pressable>
      )}
    </View>
  );
}
