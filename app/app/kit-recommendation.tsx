import { useRouter } from 'expo-router';
import { useState } from 'react';
import { Pressable, ScrollView, StyleSheet, Text, View } from 'react-native';
import { SafeAreaView } from 'react-native-safe-area-context';
import { AppBar } from '@/components/AppBar';
import { Button } from '@/components/Button';
import { colors, fonts } from '@/config/theme';
import { useAuth } from '@/hooks/useAuth';
import { useRun } from '@/hooks/useRun';
import { useUser } from '@/hooks/useUser';
import { recommendKit } from '@/services/api';
import { KITS, plantTypeLabel } from '@/services/kits';
import type { KitRecommendationRequest, KitRecommendationResponse } from '@/types/api';

type Answers = KitRecommendationRequest;

export default function KitRecommendationScreen() {
  const router = useRouter();
  const { user } = useAuth();
  const { user: profile } = useUser(user?.uid);
  const [answers, setAnswers] = useState<Partial<Answers>>({});
  const [result, setResult] = useState<KitRecommendationResponse>();
  const { busy, error, run } = useRun();
  const recommendations = (result?.recommendations ?? []).flatMap(({ kit_id, reason }) => {
    const kit = KITS.find((candidate) => candidate.kit_id === kit_id);
    return kit ? [{ kit, reason }] : [];
  });
  const { plant_type, activity, support } = answers;

  function submit() {
    if (!user || !plant_type || !activity || !support) return;
    run(async () => setResult(await recommendKit({ plant_type, activity, support }, user.uid)));
  }

  return (
    <SafeAreaView style={styles.safe}>
      <AppBar title="다음 키트 추천" variant="detail" onBack={() => router.back()} />
      <ScrollView contentContainerStyle={styles.content}>
        {recommendations.length > 0 ? (
          <>
            {recommendations.map(({ kit, reason }) => (
              <View key={kit.kit_id} style={styles.card}>
                <Text style={styles.category}>{plantTypeLabel(kit.plant_type)}</Text>
                <Text style={styles.title}>{kit.plant_name}</Text>
                <Text style={styles.body}>{reason}</Text>
                {profile && !profile.active_cultivation_id && (
                  <Button label={`${kit.plant_name}(으)로 재배 시작`} onPress={() => router.push({
                    pathname: '/start',
                    params: { recommendedKit: kit.kit_id },
                  })} />
                )}
              </View>
            ))}
            <Button label="답변 다시 고르기" variant="secondary" onPress={() => setResult(undefined)} />
          </>
        ) : (
          <>
            <Text style={styles.title}>다음엔 무엇을 키워 볼까요?</Text>
            <Text style={styles.body}>답변과 지금까지 저장한 재배 기록을 참고해 키트를 최대 3개 추천해요.</Text>
            <Question<Answers['plant_type']>
              title="어떤 식물이 자라는 걸 보고 싶어요?"
              options={{ leafy: '잎채소', herb: '허브', flower: '꽃', fruiting: '열매', any: '아직 모르겠어요' }}
              selected={plant_type}
              disabled={busy}
              onSelect={(value) => setAnswers((current) => ({ ...current, plant_type: value }))}
            />
            <Question<Answers['activity']>
              title="아이와 무엇을 해 보고 싶어요?"
              options={{ taste: '같이 맛보기', smell: '향 맡아 보기', photograph: '사진으로 남기기' }}
              selected={activity}
              disabled={busy}
              onSelect={(value) => setAnswers((current) => ({ ...current, activity: value }))}
            />
            <Question<Answers['support']>
              title="지지대를 세우는 관리도 해 볼까요?"
              options={{ simple: '지지대 없이 기르고 싶어요', flexible: '지지대를 세워도 좋아요' }}
              selected={support}
              disabled={busy}
              onSelect={(value) => setAnswers((current) => ({ ...current, support: value }))}
            />
            {error && <Text style={styles.error} accessibilityLiveRegion="polite">{error}</Text>}
            <Button
              label="키트 추천받기"
              loadingLabel="키트를 고르는 중…"
              loading={busy}
              disabled={!plant_type || !activity || !support}
              onPress={submit}
            />
          </>
        )}
      </ScrollView>
    </SafeAreaView>
  );
}

function Question<Value extends string>({ title, options, selected, disabled, onSelect }: {
  title: string;
  options: Record<Value, string>;
  selected?: Value;
  disabled: boolean;
  onSelect: (value: Value) => void;
}) {
  return (
    <View style={styles.question}>
      <Text style={styles.questionTitle}>{title}</Text>
      <View style={styles.options}>
        {(Object.keys(options) as Value[]).map((value) => (
          <Pressable
            key={value}
            accessibilityRole="radio"
            accessibilityState={{ checked: selected === value, disabled }}
            disabled={disabled}
            onPress={() => onSelect(value)}
            style={[styles.option, selected === value && styles.selected]}
          >
            <Text style={styles.optionText}>{options[value]}</Text>
          </Pressable>
        ))}
      </View>
    </View>
  );
}

const styles = StyleSheet.create({
  safe: { flex: 1, backgroundColor: colors.raised },
  content: { padding: 24, gap: 16 },
  title: { color: colors.text, fontFamily: fonts.bold, fontSize: 25 },
  body: { color: colors.textSub, fontFamily: fonts.regular, fontSize: 16, lineHeight: 24 },
  question: { gap: 10, marginVertical: 4 },
  questionTitle: { color: colors.text, fontFamily: fonts.semibold, fontSize: 17 },
  options: { flexDirection: 'row', flexWrap: 'wrap', gap: 8 },
  option: { minHeight: 44, justifyContent: 'center', paddingHorizontal: 12, borderRadius: 12, borderWidth: 1, borderColor: colors.line },
  selected: { borderColor: colors.green700, backgroundColor: colors.surface },
  optionText: { color: colors.text, fontFamily: fonts.medium, fontSize: 15 },
  card: { padding: 20, gap: 8, borderRadius: 16, backgroundColor: colors.surface },
  category: { color: colors.green800, fontFamily: fonts.semibold, fontSize: 15 },
  error: { color: colors.tomatoText, fontFamily: fonts.medium },
});
