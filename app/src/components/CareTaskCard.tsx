import { useState } from 'react';
import { MethodSheet } from './MethodSheet';
import { CareStatusList, CareLink } from './CareStatusList';
import type { CareView } from '@/hooks/useCarePlan';
import { Image, Pressable, StyleSheet, Text, View, type ImageSourcePropType } from 'react-native';
import { colors, fonts } from '@/config/theme';
import { Button } from './Button';
import { Chevron } from './Icon';
import { keepWords } from '@/services/careRecords';

// S4 홈 ① 재배 정보 + 오늘의 재배 가이드 (한 카드, 02-ux.md S4, 피그마 11-01 최종 개선안).
// 윗줄: 단계 그림 · 식물 이름 · N일째 · ⋮ / 아랫줄: 단계 이름 · 진행 점 5개 · [로드맵 보기 ›]
// 가이드: 큰 제목 + 본문 + 강조 버튼 하나 + "다음에 할 일".
type Props = {
  image: ImageSourcePropType;
  plantName: string;
  day: number; // 심은 날이 1일째
  progress: number; // 1~5
  stepName: string;
  headline: string;
  guide: string;
  care: CareView;
  onCapture?: () => void;
  onRoadmap?: () => void;
  onMenu?: () => void;
};

export function CareTaskCard({ image, plantName, day, progress, stepName, headline, guide, care, onCapture, onRoadmap, onMenu }: Props) {
  const [open, setOpen] = useState(false);
  const task = care.plan?.today;
  const entry = care.overlays.find((e) => e.entry_key === task?.task_key);
  const method = task?.method;
  const label = task?.method_title;
  const message = entry?.state === 'done' ? '✓ 기록했어요' : entry?.state === 'snoozed' ? '내일 다시 알려 드릴게요' : '되돌렸어요';
  const busy = !!care.pending;
  if (care.ended) return null;

  return (
    <View>
      <View style={styles.head}>
        <View style={styles.iconBox}>
          <Image source={image} style={styles.iconImage} accessibilityIgnoresInvertColors />
        </View>
        <Text style={styles.name}>
          {plantName}
        </Text>
        <Text style={styles.day}>{`${day}일째`}</Text>
        <View style={{ flex: 1 }} />
        {onMenu && (
          <Pressable onPress={onMenu} accessibilityRole="button" accessibilityLabel="재배 옵션" style={styles.menu}>
            <View style={styles.dot} />
            <View style={styles.dot} />
            <View style={styles.dot} />
          </Pressable>
        )}
      </View>

      <View style={styles.stepRow}>
        <Text style={styles.stepName}>{stepName}</Text>
        <View style={styles.dots} accessible accessibilityLabel={`진행 ${progress}/5`}>
          {[1, 2, 3, 4, 5].map((n) => (
            <View key={n} style={[styles.progressDot, n < progress && styles.dotDone, n === progress && styles.dotNow]} />
          ))}
        </View>
        <View style={{ flex: 1 }} />
        {onRoadmap && (
          <Pressable onPress={onRoadmap} accessibilityRole="link" accessibilityLabel="로드맵 보기" style={styles.link}>
            <Text style={styles.linkText}>로드맵 보기</Text>
            <Chevron />
          </Pressable>
        )}
      </View>

      {!care.ready ? (
        <View
          accessible
          accessibilityLabel="오늘 할 일 불러오는 중"
          style={{ marginTop: 12, height: 126, backgroundColor: colors.surface, borderRadius: 8 }}
        />
      ) : (
        <View style={styles.task}>
          <Text style={styles.caption}>오늘 할 일</Text>
          <Text style={styles.headline} accessibilityRole="header" accessibilityLabel={entry ? message : (task?.headline ?? headline)}>
            {keepWords(entry ? message : (task?.headline ?? headline))}
          </Text>
          {!entry && <Text style={styles.guide}>{task?.guide ?? guide}</Text>}
          {!entry && !!task?.reason && <Text style={styles.reason}>왜 오늘인가요? · {task.reason}</Text>}
          {care.plan?.source === 'care_graph' ? (
            <>
              {!entry && (
                <View style={styles.button}>
                  {task?.can_complete ? (
                    <>
                      <View style={{ flexDirection: 'row', flexWrap: 'wrap', gap: 8 }}>
                        <View style={{ flexGrow: 1, minWidth: 110 }}>
                          <Button
                            label="했어요"
                            disabled={busy}
                            loading={care.pending?.entry_key === task.task_key && care.pending.action === 'done'}
                            onPress={() => care.act({ action: 'done', entry_key: task.task_key })}
                          />
                        </View>
                        <View style={{ flexGrow: 1, minWidth: 130 }}>
                          <Button
                            variant="secondary"
                            label="내일 할게요"
                            disabled={busy}
                            loading={care.pending?.action === 'snooze'}
                            onPress={() => care.act({ action: 'snooze', entry_key: task.task_key })}
                          />
                        </View>
                      </View>
                      {method && label && <CareLink label={label + ' 보기'} onPress={() => setOpen(true)} />}
                    </>
                  ) : method && label ? (
                    <Button label={label + ' 보기'} onPress={() => setOpen(true)} />
                  ) : (
                    onCapture && <Button label="오늘의 모습 기록하기" onPress={onCapture} />
                  )}
                  {method && label && <MethodSheet visible={open} title={label} method={method} onClose={() => setOpen(false)} />}
                </View>
              )}
            </>
          ) : (
            <Text style={styles.reason}>관리 기록을 불러오지 못해 기본 안내를 보여 드려요</Text>
          )}
        </View>
      )}
      {care.ready && care.plan?.source === 'care_graph' && <CareStatusList care={care} />}
    </View>
  );
}

const styles = StyleSheet.create({
  task: { backgroundColor: colors.warm, borderRadius: 12, padding: 16, marginTop: 8 },
  caption: { fontFamily: fonts.semibold, fontSize: 14, lineHeight: 20, color: colors.green800 },
  head: { flexDirection: 'row', alignItems: 'center', gap: 8 },
  iconBox: { width: 36, height: 36, borderRadius: 18, backgroundColor: colors.warm, alignItems: 'center', justifyContent: 'center' },
  iconImage: { width: 26, height: 26 },
  name: { flexShrink: 1, fontFamily: fonts.bold, fontSize: 18, lineHeight: 24, color: colors.text },
  day: { fontFamily: fonts.medium, fontSize: 13, lineHeight: 19, color: colors.green800 },
  menu: { width: 48, height: 48, marginRight: -12, alignItems: 'center', justifyContent: 'center', gap: 3 },
  dot: { width: 3.5, height: 3.5, borderRadius: 2, backgroundColor: colors.text },
  stepRow: { flexWrap: 'wrap', flexDirection: 'row', alignItems: 'center', columnGap: 8 },
  stepName: { fontFamily: fonts.medium, fontSize: 13, lineHeight: 19, color: colors.text },
  dots: { flexDirection: 'row', alignItems: 'center', gap: 7 },
  progressDot: { width: 7, height: 7, borderRadius: 3.5, borderWidth: 1, borderColor: colors.gray500 },
  dotDone: { backgroundColor: colors.green800, borderColor: colors.green800 },
  dotNow: { width: 10, height: 10, borderRadius: 5, backgroundColor: colors.green800, borderColor: colors.green800 },
  link: { minHeight: 44, flexDirection: 'row', alignItems: 'center', gap: 2 },
  linkText: { fontFamily: fonts.semibold, fontSize: 13, lineHeight: 19, color: colors.green800 },
  headline: { marginTop: 4, fontFamily: fonts.bold, fontSize: 22, lineHeight: 30, color: colors.text },
  guide: { marginTop: 6, fontFamily: fonts.regular, fontSize: 15, lineHeight: 23, color: colors.text },
  button: { marginTop: 14 },
  reason: { marginTop: 6, fontFamily: fonts.regular, fontSize: 14, lineHeight: 21, color: colors.gray700 },
});
