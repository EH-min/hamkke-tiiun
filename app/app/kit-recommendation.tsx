import { useRouter } from 'expo-router';
import { useRef, useState } from 'react';
import { ActivityIndicator, Image, Pressable, ScrollView, StyleSheet, Text, View } from 'react-native';
import { SafeAreaView } from 'react-native-safe-area-context';
import { AppBar } from '@/components/AppBar';
import { Button } from '@/components/Button';
import { Chevron } from '@/components/Icon';
import { BottomSheet } from '@/components/RecordParts';
import { colors, fonts } from '@/config/theme';
import { useAuth } from '@/hooks/useAuth';
import { useUser } from '@/hooks/useUser';
import { acknowledgeKitRecommendation, ApiError, recommendKits } from '@/services/api';
import { kitImage, KITS } from '@/services/kits';
import type { KitRecommendationRequest, RecommendActivity, RecommendedKit, RecommendPlantType, RecommendSupport } from '@/types/api';

// 다음 키트 추천 (Figma "다음 키트 추천 · 안내 · 질문 · 결과 · 심은 날", 04-api.md `POST /kit-recommendations`).
// 질문 3개 → [추천 보기] → 결과 최대 3개 → [이 키트 선택]이 재배 시작 화면(심은 날 단계)에 그 키트를 미리 골라 둔다.
// 안내 확인은 처음 한 번만 필요하다: 서버가 403 KIT_RECOMMENDATION_ACK_REQUIRED로 알려 주면 그때 안내 시트를 보여 주고, 확인하면 같은 답으로 다시 요청한다.
// TODO(docs): 질문 문구와 선택지 이름은 Figma 시안 그대로이고 02-ux.md에는 아직 없다. 재배 중 안내 문구("지금 재배를 마치면…")도 시안에 없다.
const NOTICE = '답변, 후보 키트 정보, 재배 기록의 성장 단계·활동 요약을 Vertex AI에 보내 다음 키트를 추천해요. 사진, 일기 본문, 이름은 보내지 않아요.'; // 04-api.md의 안내 문구 그대로
const MAX_REASON_LINES = 3;

const PLANT_TYPES: { value: RecommendPlantType; label: string }[] = [
  { value: 'leafy', label: '잎채소' },
  { value: 'herb', label: '허브' },
  { value: 'flower', label: '꽃' },
  { value: 'fruiting', label: '열매' },
  { value: 'any', label: '상관없음' },
];
const ACTIVITIES: { value: RecommendActivity; label: string }[] = [
  { value: 'taste', label: '맛보기' },
  { value: 'smell', label: '향 맡기' },
  { value: 'photograph', label: '사진 찍기' },
];
const SUPPORTS: { value: RecommendSupport; label: string }[] = [
  { value: 'simple', label: '간단한 게 좋아요' },
  { value: 'flexible', label: '괜찮아요' },
];

type Step = 'questions' | 'loading' | 'result' | 'error' | 'limit';

export default function KitRecommendation() {
  const router = useRouter();
  // 재배가 진행 중이면 추천만 보여 준다: 새 재배는 지금 재배를 마친 뒤에 시작할 수 있어서(서버 ACTIVE_EXISTS) [이 키트 선택]을 숨긴다.
  const { user } = useAuth();
  const uid = user?.uid;
  const { loading: profileLoading, user: profile } = useUser(user?.uid);
  const hasActive = !!profile?.active_cultivation_id;
  // 진행 중인 재배가 없다고 확인된 때만 새 재배(/start)로 보낸다. 프로필을 읽는 중이거나 읽지 못했으면 시작 버튼을 보여 주지 않는다.
  const canStart = !profileLoading && !!profile && !hasActive;
  const [plantType, setPlantType] = useState<RecommendPlantType | null>(null);
  const [activity, setActivity] = useState<RecommendActivity | null>(null);
  const [support, setSupport] = useState<RecommendSupport | null>(null);
  const [step, setStep] = useState<Step>('questions');
  const [results, setResults] = useState<RecommendedKit[]>([]);
  const [notice, setNotice] = useState(false);
  const [ackBusy, setAckBusy] = useState(false);
  const [ackError, setAckError] = useState<string | null>(null);
  const running = useRef(false); // 버튼을 빠르게 두 번 눌러도 추천 요청(하루 한도 차감)이 한 번만 가게 한다

  const answers: KitRecommendationRequest | null = plantType && activity && support ? { plant_type: plantType, activity, support } : null;
  const back = () => (router.canGoBack() ? router.back() : router.replace('/'));

  async function fetchRecommendations() {
    if (!answers || !uid || running.current) return;
    running.current = true;
    setStep('loading');
    try {
      const res = await recommendKits(answers, uid); // 답변을 받은 계정과 요청을 보내는 계정이 같을 때만 보낸다
      // 카탈로그에 없는 키트는 고를 수 없으니 뺀다(서버가 카탈로그 안에서만 고르지만, 앱 카탈로그와 어긋나도 깨지지 않게)
      const known = res.recommendations.filter((r) => KITS.some((k) => k.kit_id === r.kit_id));
      if (known.length === 0) throw new ApiError('EMPTY', 0, 'no known kit');
      setResults(known);
      setStep('result');
    } catch (e) {
      const code = e instanceof ApiError ? e.code : '';
      if (code === 'ACCOUNT_CHANGED') back(); // 그 사이 로그인한 계정이 바뀌었으면 이전 계정의 답변으로 요청하지 않고 나간다
      else if (code === 'KIT_RECOMMENDATION_ACK_REQUIRED') {
        setStep('questions');
        setAckError(null);
        setNotice(true);
      } else if (code === 'KIT_RECOMMENDATION_LIMIT_REACHED') setStep('limit');
      else setStep('error');
    } finally {
      running.current = false;
    }
  }

  async function confirmNotice() {
    if (ackBusy || !uid) return;
    setAckBusy(true);
    setAckError(null);
    try {
      await acknowledgeKitRecommendation(uid);
      setNotice(false);
      setAckBusy(false);
      await fetchRecommendations();
    } catch (e) {
      const code = e instanceof ApiError ? e.code : '';
      if (code === 'ACCOUNT_CHANGED') {
        back();
        return;
      }
      setAckError(code === 'NETWORK' ? '인터넷 연결을 확인하고 다시 시도해 주세요.' : '안내를 확인하지 못했어요. 잠시 뒤 다시 시도해 주세요.');
      setAckBusy(false);
    }
  }

  // replace로 보낸다: push하면 재배 시작이 끝나 /start가 닫힐 때 이 추천 화면이 다시 열린다.
  const select = (kitId: string) => router.replace({ pathname: '/start', params: { kit: kitId } });

  if (step === 'loading') {
    return (
      <Frame onBack={back}>
        <View style={styles.center}>
          <ActivityIndicator color={colors.text} />
          <Text style={styles.centerTitle}>가족에게 어울리는 키트를 고르고 있어요</Text>
          <Text style={styles.centerSub}>답변과 지난 재배 기록을 살펴보고 있어요.</Text>
        </View>
      </Frame>
    );
  }
  if (step === 'error') {
    return (
      <Frame onBack={back} footer={<Button label="다시 시도" onPress={fetchRecommendations} />}>
        <View style={styles.center}>
          <Text style={styles.centerTitle}>추천을 불러오지 못했어요</Text>
          <Text style={styles.centerSub}>잠시 뒤 다시 시도해 주세요.</Text>
        </View>
      </Frame>
    );
  }
  if (step === 'limit') {
    return (
      <Frame onBack={back} footer={canStart ? <Button label="직접 키트 고르기" onPress={() => router.replace('/start')} /> : <Button label="돌아가기" variant="secondary" onPress={back} />}>
        <View style={styles.center}>
          <Text style={styles.centerTitle}>오늘 추천은 모두 받았어요</Text>
          <Text style={styles.centerSub}>{canStart ? '내일 다시 추천받을 수 있어요. 지금은 키트를 직접 고를 수 있어요.' : '내일 다시 추천받을 수 있어요.'}</Text>
        </View>
      </Frame>
    );
  }
  if (step === 'result') {
    return (
      <Frame onBack={back}>
        <ScrollView contentContainerStyle={styles.body} showsVerticalScrollIndicator={false}>
          <View style={{ gap: 4 }}>
            <Text style={styles.title}>다음에 키워 볼 키트</Text>
            <Text style={styles.sub}>지난 재배 기록과 고른 답변을 바탕으로 골랐어요.</Text>
          </View>
          {results.map((r) => {
            const kit = KITS.find((k) => k.kit_id === r.kit_id)!;
            const photo = kitImage(r.kit_id);
            return (
              <View key={r.kit_id} style={styles.card}>
                <View style={styles.cardTop}>
                  {photo ? <Image source={photo} style={styles.photo} accessibilityIgnoresInvertColors /> : <View style={[styles.photo, { backgroundColor: colors.surface }]} />}
                  <View style={{ flex: 1, gap: 3 }}>
                    <Text style={styles.kitName}>{kit.plant_name}</Text>
                    <Text style={styles.reason} numberOfLines={MAX_REASON_LINES}>
                      {r.reason}
                    </Text>
                  </View>
                </View>
                {canStart && (
                  <Pressable onPress={() => select(r.kit_id)} accessibilityRole="button" accessibilityLabel={`${kit.plant_name} 선택`} style={styles.pick}>
                    <Text style={styles.pickText}>이 키트 선택</Text>
                    <Chevron size={16} />
                  </Pressable>
                )}
              </View>
            );
          })}
          {hasActive && <Text style={styles.sub}>지금 재배를 마치면 이 키트로 새 재배를 시작할 수 있어요.</Text>}
          <Pressable onPress={() => setStep('questions')} accessibilityRole="button" style={styles.again}>
            <Text style={styles.pickText}>답변 바꾸기</Text>
            <Chevron size={16} />
          </Pressable>
        </ScrollView>
      </Frame>
    );
  }

  return (
    <Frame onBack={back} footer={<Button label="추천 보기" disabled={!answers} onPress={fetchRecommendations} />}>
      <ScrollView contentContainerStyle={[styles.body, { gap: 24 }]} showsVerticalScrollIndicator={false}>
        <Text style={styles.title}>다음에는 무엇을 키워 볼까요?</Text>
        <Question label="어떤 작물을 키우고 싶어요?" options={PLANT_TYPES} value={plantType} onChange={setPlantType} />
        <Question label="아이와 무엇을 해 보고 싶어요?" options={ACTIVITIES} value={activity} onChange={setActivity} />
        <Question label="지지대는 어때요?" options={SUPPORTS} value={support} onChange={setSupport} />
      </ScrollView>

      <BottomSheet visible={notice} onClose={() => !ackBusy && setNotice(false)} bottom={24}>
        <Text style={styles.noticeTitle} accessibilityRole="header">
          AI가 다음 키트를 골라줘요
        </Text>
        <Text style={styles.noticeBody}>{NOTICE}</Text>
        {!!ackError && <Text style={styles.error}>{ackError}</Text>}
        <View style={styles.noticeButtons}>
          <View style={{ flex: 112 }}>
            <Button label="취소" variant="secondary" disabled={ackBusy} onPress={() => setNotice(false)} />
          </View>
          <View style={{ flex: 190 }}>
            <Button label="확인하고 계속" loading={ackBusy} loadingLabel="확인하는 중…" onPress={confirmNotice} />
          </View>
        </View>
      </BottomSheet>
    </Frame>
  );
}

function Question<T extends string>({ label, options, value, onChange }: { label: string; options: { value: T; label: string }[]; value: T | null; onChange: (v: T) => void }) {
  return (
    <View style={{ gap: 10 }} accessibilityRole="radiogroup">
      <Text style={styles.question}>{label}</Text>
      <View style={styles.choices}>
        {options.map((o) => {
          const on = value === o.value;
          return (
            <Pressable key={o.value} onPress={() => onChange(o.value)} accessibilityRole="radio" accessibilityState={{ selected: on, checked: on }} style={[styles.choice, on && styles.choiceOn]}>
              <Text style={[styles.choiceText, on && styles.choiceTextOn]}>{o.label}</Text>
            </Pressable>
          );
        })}
      </View>
    </View>
  );
}

function Frame({ children, footer, onBack }: { children: React.ReactNode; footer?: React.ReactNode; onBack: () => void }) {
  return (
    <SafeAreaView style={styles.safe} edges={['top', 'bottom']}>
      <AppBar title="다음 키트 추천" variant="detail" onBack={onBack} />
      <View style={{ flex: 1 }}>{children}</View>
      {footer && <View style={styles.footer}>{footer}</View>}
    </SafeAreaView>
  );
}

const styles = StyleSheet.create({
  safe: { flex: 1, backgroundColor: colors.raised },
  body: { paddingHorizontal: 24, paddingTop: 16, paddingBottom: 24, gap: 14 },
  title: { fontFamily: fonts.bold, fontSize: 24, lineHeight: 32, color: colors.text },
  sub: { fontFamily: fonts.regular, fontSize: 13, lineHeight: 19, color: colors.textSub },
  question: { fontFamily: fonts.semibold, fontSize: 15, lineHeight: 22, color: colors.text },
  choices: { flexDirection: 'row', flexWrap: 'wrap', gap: 8 },
  choice: { height: 46, paddingHorizontal: 16, borderRadius: 8, borderWidth: 1, borderColor: colors.line, backgroundColor: colors.raised, alignItems: 'center', justifyContent: 'center' },
  choiceOn: { borderColor: colors.green700, backgroundColor: colors.surface },
  choiceText: { fontFamily: fonts.medium, fontSize: 14, lineHeight: 20, color: colors.text },
  choiceTextOn: { fontFamily: fonts.bold, color: colors.green800 },
  footer: { paddingHorizontal: 24, paddingTop: 10, paddingBottom: 10, borderTopWidth: 1, borderTopColor: colors.line },
  center: { flex: 1, paddingHorizontal: 24, alignItems: 'center', justifyContent: 'center', gap: 12 },
  centerTitle: { fontFamily: fonts.bold, fontSize: 22, lineHeight: 30, color: colors.text, textAlign: 'center' },
  centerSub: { fontFamily: fonts.regular, fontSize: 14, lineHeight: 21, color: colors.textSub, textAlign: 'center' },
  card: { borderRadius: 10, borderWidth: 1, borderColor: colors.line, backgroundColor: colors.raised, padding: 12, gap: 10 },
  cardTop: { flexDirection: 'row', gap: 12 },
  photo: { width: 64, height: 64, borderRadius: 8 },
  kitName: { fontFamily: fonts.bold, fontSize: 16, lineHeight: 23, color: colors.text },
  reason: { fontFamily: fonts.regular, fontSize: 12, lineHeight: 18, color: colors.textSub },
  pick: { minHeight: 36, flexDirection: 'row', alignItems: 'center', gap: 2, alignSelf: 'flex-start' },
  again: { minHeight: 44, flexDirection: 'row', alignItems: 'center', gap: 2, alignSelf: 'flex-start' },
  pickText: { fontFamily: fonts.bold, fontSize: 13, lineHeight: 19, color: colors.green800 },
  noticeTitle: { marginTop: 8, fontFamily: fonts.bold, fontSize: 21, lineHeight: 30, color: colors.text },
  noticeBody: { fontFamily: fonts.regular, fontSize: 14, lineHeight: 22, color: colors.textSub },
  noticeButtons: { flexDirection: 'row', gap: 10, marginTop: 8 },
  error: { fontFamily: fonts.regular, fontSize: 13, lineHeight: 19, color: colors.tomatoText },
});
