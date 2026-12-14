import { Text, View } from 'react-native';
import { colors, fonts } from '@/config/theme';
import type { CareView } from '@/hooks/useCarePlan';
import { CareLink } from './CareStatusList';

export function CareQuestionCard({ care }: { care: CareView }) {
  const q = care.plan?.question;
  if (
    !q ||
    care.plan?.source !== 'care_graph' ||
    care.overlays.some((e) => e.entry_key === q.question_key || e.entry_key === care.plan?.today.task_key)
  )
    return null;
  return (
    <View style={{ backgroundColor: colors.primarySoft, padding: 14, borderRadius: 12, gap: 6 }}>
      <Text accessibilityRole="header" style={{ fontFamily: fonts.semibold, color: colors.text, fontSize: 16, lineHeight: 23 }}>
        {q.text}
      </Text>
      <View style={{ flexDirection: 'row', flexWrap: 'wrap', columnGap: 18 }}>
        {q.options.map(({ answer, label }) => (
          <CareLink
            key={answer}
            label={label}
            disabled={!!care.pending}
            onPress={() => care.act({ action: 'answer', entry_key: q.question_key, answer })}
          />
        ))}
      </View>
    </View>
  );
}
