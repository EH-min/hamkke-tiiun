import { Pressable, Text, View } from 'react-native';
import { SvgXml } from 'react-native-svg';
import { colors, fonts } from '@/config/theme';
import type { CareView } from '@/hooks/useCarePlan';
import type { CareAnswer } from '@/types/enums';
import { CareLink } from './CareStatusList';
import { keepWords } from '@/services/careRecords';

// 비교 그림: 오른쪽 막대의 레벨 업 스티커(테두리만, 색 없음)에서 나온 점선과 식물 꼭대기 높이
const plant = (touch: boolean) => {
  const top = touch ? 15 : 25;
  return `<svg viewBox="0 0 72 48" fill="none"><rect x="12" y="38" width="40" height="7" rx="2.5" fill="${colors.gray300}"/><path d="M60 6V45" stroke="${colors.gray500}" stroke-width="2" stroke-linecap="round"/><rect x="55.5" y="12" width="9" height="7" rx="1.8" fill="#fff" stroke="${colors.gray700}" stroke-width="1.4"/><path d="M8 15.5H54" stroke="${colors.gray500}" stroke-width="1.3" stroke-dasharray="3 3"/><path d="M32 38V${top + 3}" stroke="${colors.green700}" stroke-width="2" stroke-linecap="round"/><path d="M32 ${top + 9}c-6-1-9-5-9-9 5 0 8 3 9 9Z" fill="${colors.green700}"/><path d="M32 ${top + 6}c6-1 9-5 9-9-5 0-8 3-9 9Z" fill="#2f9a52"/><path d="M32 ${top + 3}c-1.5-3-1-6 0-8 1 2 1.5 5 0 8Z" fill="${colors.green700}"/>${touch ? `<circle cx="32" cy="15.5" r="2.4" stroke="${colors.green700}" stroke-width="1.3"/>` : ''}</svg>`;
};

export function CareQuestionCard({ care }: { care: CareView }) {
  const q = care.plan?.question;
  if (
    !q ||
    care.plan?.source !== 'care_graph' ||
    care.overlays.some((e) => e.entry_key === q.question_key || e.entry_key === care.plan?.today.task_key)
  )
    return null;
  const answer = (value: CareAnswer) => care.act({ action: 'answer', entry_key: q.question_key, answer: value });
  const has = (value: CareAnswer) => q.options.some((o) => o.answer === value);

  // 연장 막대 높이 질문 (02-ux.md S4 2026-12-15). 답 값(yes/no/unsure)은 그대로, 보이는 이름만 바꾼다.
  // 9cm 기준·설치 방법은 오늘 할 일의 [방법 보기] 시트에 접어 두고 여기서는 반복하지 않는다. 수확 확인 날에는 묻지 않는다.
  if (q.question_type === 'extension_height') {
    if (care.plan.today.task_type === 'harvest_check') return null;
    const option = (value: CareAnswer, label: string, touch: boolean) =>
      has(value) && (
        <Pressable
          onPress={() => answer(value)}
          disabled={!!care.pending}
          accessibilityRole="button"
          accessibilityLabel={label}
          accessibilityState={{ disabled: !!care.pending }}
          style={({ pressed }) => ({ flexGrow: 1, flexBasis: 110, minHeight: 52, borderWidth: 1, borderColor: colors.gray500, borderRadius: 14, backgroundColor: pressed ? colors.surface : colors.raised, paddingVertical: 10, paddingHorizontal: 8, alignItems: 'center', gap: 6, opacity: care.pending ? 0.5 : 1 })}
        >
          <SvgXml xml={plant(touch)} width={72} height={48} />
          <Text style={{ fontFamily: fonts.semibold, fontSize: 15, lineHeight: 21, color: colors.text }}>{label}</Text>
        </Pressable>
      );
    return (
      <View style={{ backgroundColor: colors.surface, padding: 16, borderRadius: 12 }}>
        <Text style={{ fontFamily: fonts.semibold, fontSize: 14, lineHeight: 20, color: colors.green800 }}>연장 막대 확인</Text>
        <Text accessibilityRole="header" style={{ marginTop: 4, fontFamily: fonts.semibold, fontSize: 17, lineHeight: 24, color: colors.text }} accessibilityLabel="조명을 높여 줄 때가 됐을까요?">
          {keepWords('조명을 높여 줄 때가 됐을까요?')}
        </Text>
        <Text style={{ marginTop: 4, fontFamily: fonts.regular, fontSize: 14, lineHeight: 21, color: colors.gray700 }} accessibilityLabel="가장 높은 잎이 레벨 업 스티커에 닿았는지 확인해 주세요.">
          {keepWords('가장 높은 잎이 레벨 업 스티커에 닿았는지 확인해 주세요.')}
        </Text>
        <View style={{ marginTop: 12, flexDirection: 'row', flexWrap: 'wrap', gap: 8 }}>
          {option('yes', '닿았어요', true)}
          {option('no', '아직이에요', false)}
        </View>
        {has('unsure') && (
          <View style={{ alignSelf: 'center', marginTop: 2 }}>
            <CareLink label="잘 모르겠어요" disabled={!!care.pending} onPress={() => answer('unsure')} />
          </View>
        )}
      </View>
    );
  }

  return (
    <View style={{ backgroundColor: colors.surface, padding: 16, borderRadius: 12, gap: 6 }}>
      <Text accessibilityRole="header" style={{ fontFamily: fonts.semibold, color: colors.text, fontSize: 16, lineHeight: 23 }}>
        {q.text}
      </Text>
      <View style={{ flexDirection: 'row', flexWrap: 'wrap', columnGap: 18 }}>
        {q.options.map(({ answer: value, label }) => (
          <CareLink key={value} label={label} disabled={!!care.pending} onPress={() => answer(value)} />
        ))}
      </View>
    </View>
  );
}
