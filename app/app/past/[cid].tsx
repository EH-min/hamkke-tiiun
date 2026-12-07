import { useLocalSearchParams, useRouter } from 'expo-router';
import { ActivityIndicator, ScrollView, StyleSheet, Text, View } from 'react-native';
import { SafeAreaView } from 'react-native-safe-area-context';
import { AppBar } from '@/components/AppBar';
import { Button } from '@/components/Button';
import { ListRow } from '@/components/ListRow';
import { colors, fonts } from '@/config/theme';
import { useAuth } from '@/hooks/useAuth';
import { useCultivation } from '@/hooks/useCultivation';
import { usePhotoUrls } from '@/hooks/usePhotoUrls';
import { useSavedRecordsState } from '@/hooks/useSavedRecords';
import { finishedAt, stepTitle } from '@/services/cultivation';
import { formatDateDay, formatMonthDay } from '@/services/kst';
import { coverPath } from '@/services/records';
import type { CultivationDoc } from '@/types/cultivation';
import type { RecordDoc } from '@/types/record';

// S8 지난 재배 기록 (Figma "S8 지난 재배 기록 · 청치마상추"): 수확 없이 끝낸 재배는 앨범이 없어서, 저장한 기록을 날짜별로 보여 준다.
// 행을 누르면 기록 상세(S9)로 간다.
// TODO(docs): 시안의 지난 재배 일기(S9)는 읽기 전용이다. 지금은 평소 기록 상세(S9)를 그대로 열어 수정·삭제도 할 수 있다. 읽기 전용으로 할지 기획 확인이 필요하다.
// TODO(docs): 02-ux.md에 S8(지난 재배 기록)이 없다. 화면 설명을 추가해야 한다.
export default function PastRecords() {
  const router = useRouter();
  const { cid } = useLocalSearchParams<{ cid: string }>();
  const { user } = useAuth();
  const { loading, cultivation, failed, reload } = useCultivation(user?.uid, cid);
  const { records, loading: recordsLoading, failed: recordsFailed, reload: reloadRecords } = useSavedRecordsState(user?.uid, cid);
  const leave = () => (router.canGoBack() ? router.back() : router.replace('/'));

  const photos = (records ?? []).map((r) => coverPath(r.data));
  const urls = usePhotoUrls(photos.filter((p): p is string => !!p));

  return (
    <SafeAreaView style={styles.safe} edges={['top', 'bottom']}>
      <AppBar title="지난 재배 기록" variant="detail" onBack={leave} />
      {loading || recordsLoading ? (
        <ActivityIndicator color={colors.text} style={{ marginTop: 40 }} />
      ) : !cultivation || failed || recordsFailed || !records ? (
        <View style={styles.body}>
          <Text style={styles.sub}>{failed || recordsFailed ? '기록을 불러오지 못했어요.' : '재배를 찾을 수 없어요.'}</Text>
          {(failed || recordsFailed) && <Button label="다시 불러오기" variant="secondary" onPress={() => (failed ? reload() : reloadRecords())} />}
        </View>
      ) : (
        <ScrollView contentContainerStyle={styles.body}>
          <Head cultivation={cultivation} count={records.length} />
          <View style={styles.divider} />
          {records.length === 0 ? (
            <Text style={styles.sub}>아직 남긴 기록이 없어요.</Text>
          ) : (
            groupByDate(records).map((g) => (
              <View key={g.date} style={styles.group}>
                <Text style={styles.date}>{formatDateDay(g.date)}</Text>
                {g.items.map((r) => {
                  const photo = coverPath(r.data);
                  return (
                    <ListRow
                      key={r.id}
                      title={r.data.final_text?.trim() || '일기'}
                      subtitle={[formatMonthDay(r.data.record_date), r.data.kind === 'free' ? '✿ 자유 기록' : r.data.step && stepTitle(cultivation, r.data.step)].filter(Boolean).join(' · ')}
                      image={photo && urls[photo] ? { uri: urls[photo] } : null}
                      onPress={() => router.push({ pathname: '/record/detail/[id]', params: { id: r.id } })}
                    />
                  );
                })}
              </View>
            ))
          )}
        </ScrollView>
      )}
    </SafeAreaView>
  );
}

function Head({ cultivation, count }: { cultivation: CultivationDoc; count: number }) {
  return (
    <View style={{ gap: 6 }}>
      <Text style={styles.name}>{cultivation.plant_name}</Text>
      <Text style={styles.period}>{`${formatMonthDay(cultivation.planted_at)} ~ ${formatMonthDay(finishedAt(cultivation))} · 기록 ${count}개`}</Text>
    </View>
  );
}

// 날짜 내림차순(최근 날짜가 위), 같은 날은 저장한 순서(만든 시각)대로 묶는다.
function groupByDate(records: { id: string; data: RecordDoc }[]) {
  const sorted = [...records].sort((a, b) => b.data.record_date.localeCompare(a.data.record_date) || b.data.created_at.toMillis() - a.data.created_at.toMillis());
  const groups: { date: string; items: typeof sorted }[] = [];
  for (const r of sorted) {
    const last = groups[groups.length - 1];
    if (last && last.date === r.data.record_date) last.items.push(r);
    else groups.push({ date: r.data.record_date, items: [r] });
  }
  return groups;
}

const styles = StyleSheet.create({
  safe: { flex: 1, backgroundColor: colors.raised },
  body: { paddingHorizontal: 24, paddingTop: 20, paddingBottom: 24, gap: 14 },
  name: { fontFamily: fonts.bold, fontSize: 28, lineHeight: 36, color: colors.text },
  period: { fontFamily: fonts.medium, fontSize: 13, lineHeight: 19, color: colors.textSub },
  divider: { height: 1, backgroundColor: colors.line },
  group: { gap: 4 },
  date: { fontFamily: fonts.bold, fontSize: 17, lineHeight: 26, color: colors.text },
  sub: { fontFamily: fonts.regular, fontSize: 14, lineHeight: 20, color: colors.textSub },
});
