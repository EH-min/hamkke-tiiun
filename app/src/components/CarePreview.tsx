import { useState } from 'react';
import { ScrollView, View, Text, Switch } from 'react-native';
import { SafeAreaView } from 'react-native-safe-area-context';
import { mockPlans } from '@/services/careMock';
import { useCarePlan } from '@/hooks/useCarePlan';
import { stepImage } from '@/services/stepImages';
import { stepNumber } from '@/services/cultivation';
import { CareTaskCard } from './CareTaskCard';
import { CareSnackbar, CareLink } from './CareStatusList';
import { CareCheckCard } from './CareCheckCard';
import { CareQuestionCard } from './CareQuestionCard';
import { ActivityCard } from './ActivityCard';
import { colors } from '@/config/theme';

const scenes = [
  'user_a_thinning_due',
  'user_b_waiting',
  ...Object.keys(mockPlans).filter((k) => !['user_a_thinning_due', 'user_b_waiting'].includes(k)),
  'offline',
];
export function CarePreview() {
  const [index, select] = useState(0);
  const [fail, toggle] = useState(false);
  const name = scenes[index];
  const care = useCarePlan('mock', name, '2026-12-14', fail);
  const plan = care.plan;
  const step = plan?.step ?? 'sprout';
  return (
    <SafeAreaView style={{ flex: 1, backgroundColor: colors.raised }}>
      <View style={{ flexDirection: 'row', alignItems: 'center', justifyContent: 'space-around' }}>
        <CareLink label="이전" onPress={() => select((index + scenes.length - 1) % scenes.length)} />
        <Text>Mock · plan_error</Text>
        <Switch accessibilityLabel="계획 오류" value={fail} onValueChange={toggle} />
        <CareLink label="다음" onPress={() => select((index + 1) % scenes.length)} />
      </View>
      <ScrollView key={care.key} contentContainerStyle={{ paddingHorizontal: 24, paddingBottom: 100, gap: 15 }}>
        <Text>{name}</Text>
        <CareTaskCard
          care={care}
          image={stepImage(step, 'leafy')}
          plantName="청치마상추"
          day={(plan?.days_grown ?? 14) + 1}
          progress={stepNumber(step)}
          stepName={{ plant: '씨앗 심기', wait: '싹 기다리기', sprout: '새싹 만나기', leaf: '잎 키우기', harvest: '수확하기' }[step]}
          headline="새싹 만나기"
          guide="새싹의 모양과 색을 살펴봐요."
        />
        <CareQuestionCard care={care} />
        <CareCheckCard care={care} />
        {plan && !care.overlays.length && <ActivityCard question={plan.today.child_question} />}
      </ScrollView>
      <CareSnackbar care={care} />
    </SafeAreaView>
  );
}
