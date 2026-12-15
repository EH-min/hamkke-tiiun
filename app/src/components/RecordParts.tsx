import { useState } from 'react';
import { ActivityIndicator, Image, Modal, Pressable, ScrollView, StyleSheet, Text, View, type ViewStyle } from 'react-native';
import { colors, fonts } from '@/config/theme';
import type { Progress, RetakeReason } from '@/types/enums';
import type { Photo } from '@/types/record';
import { Chevron, Icon } from './Icon';

// S7 기록 쓰기 화면의 부품들 (Figma S7). 상태별 화면은 app/record/[id].tsx가 조립한다.

// 제외된 사진(usable=false)의 이유 표시
const EXCLUDED: Record<string, { label: string; verb: string; noun: string }> = {
  BLURRY: { label: '흐림', verb: '흐려서', noun: '흐린' },
  TOO_DARK: { label: '어두움', verb: '어두워서', noun: '어두운' },
  TOO_BRIGHT: { label: '밝음', verb: '너무 밝아서', noun: '밝은' },
};
const excluded = (reason?: RetakeReason) => EXCLUDED[reason ?? ''] ?? { label: '제외', verb: '맞지 않아서', noun: '제외한' };

/** 사진 가로 목록. 대표 사진에 배지, 제외된 사진은 흐리게 + 이유. */
export function PhotoStrip({
  photos,
  urls,
  height,
  cover,
  coverLabel,
  onSelect,
}: {
  photos: Photo[];
  urls: Record<string, string>;
  height: number;
  /** usable 사진만 남긴 배열 기준 대표 사진 인덱스 (04-api.md) */
  cover?: number;
  coverLabel?: string;
  /** 사진을 눌러 대표 사진을 바꾼다(제외된 사진은 누를 수 없다). 넘기면 대표 사진에 초록 테두리가 생긴다. 값은 usable 기준 인덱스. */
  onSelect?: (usableIndex: number) => void;
}) {
  return (
    <ScrollView horizontal showsHorizontalScrollIndicator={false} contentContainerStyle={styles.strip} style={{ flexGrow: 0 }}>
      {photos.map((p, i) => {
        const out = p.usable === false;
        const usableIndex = photos.slice(0, i).filter((q) => q.usable !== false).length; // usable 사진만 센 순서
        const isCover = !out && usableIndex === cover;
        // 시안: 대표 182×116, 나머지 120×116
        const label = out ? `${excluded(p.reason).label} · 제외` : isCover ? coverLabel : undefined;
        const selectable = !!onSelect && !out;
        return (
          <Pressable
            key={p.photo_id}
            disabled={!selectable}
            onPress={() => onSelect?.(usableIndex)}
            accessibilityRole={selectable ? 'button' : undefined}
            accessibilityLabel={selectable ? `사진 ${i + 1}${isCover ? ', 대표 사진' : ', 대표 사진으로 바꾸기'}` : undefined}
            accessibilityState={selectable ? { selected: isCover } : undefined}
            style={[styles.photo, { height, width: Math.round(height * (isCover ? 1.57 : 1.03)) }, !!onSelect && isCover && styles.photoCover]}
          >
            {urls[p.path] ? <Image source={{ uri: urls[p.path] }} style={StyleSheet.absoluteFill} blurRadius={out ? 14 : 0} accessibilityIgnoresInvertColors /> : null}
            {!!label && (
              <View style={styles.badge}>
                <Text style={styles.badgeText}>{label}</Text>
              </View>
            )}
          </Pressable>
        );
      })}
    </ScrollView>
  );
}

/** 제외된 사진 안내 배너 (C 상태). 제외된 사진이 없으면 null. */
export function ExcludedBanner({ photos }: { photos: Photo[] }) {
  const out = photos.filter((p) => p.usable === false);
  if (out.length === 0) return null;
  const e = excluded(out[0].reason);
  return (
    <View style={styles.banner}>
      <Text style={styles.bannerText}>{`사진 ${out.length}장이 ${e.verb} 빼고 썼어요.\n${e.noun} 사진은 저장되지 않아요.`}</Text>
    </View>
  );
}

/** 분석 단계 (A 상태): 완료 / 진행 중 / 대기. free면 가운데 단계 이름이 달라진다. */
export function ProgressSteps({ progress, free }: { progress: Progress; free: boolean }) {
  const labels = ['사진이 잘 찍혔는지 확인', free ? '사진 속 모습 읽기' : '성장 단계와 달라진 점 찾기', '일기 쓰고 스스로 검토하기'];
  const now = { checking: 0, reading: 1, writing: 2 }[progress];
  return (
    <View style={styles.steps}>
      {labels.map((label, i) => {
        const state = i < now ? 'done' : i === now ? 'run' : 'wait';
        return (
          <View key={label} style={styles.stepRow}>
            {state === 'done' ? (
              <View style={styles.doneMark}>
                <Icon name="analysis-done" size={16} />
              </View>
            ) : state === 'run' ? (
              <ActivityIndicator size={20} color={colors.text} />
            ) : (
              <Icon name="analysis-wait" size={20} />
            )}
            <Text style={[styles.stepLabel, state === 'run' && styles.stepLabelRun]}>{label}</Text>
            <Text style={[styles.stepState, state === 'run' && { color: colors.green700 }]}>{{ done: '완료', run: '진행 중', wait: '대기' }[state]}</Text>
          </View>
        );
      })}
    </View>
  );
}

/** 지난번과 비교 카드 (B·C 상태, change가 있을 때만) */
export function CompareCard({
  prevUrl,
  thisUrl,
  label,
  text,
  collapsible,
  prevCaption,
  thisCaption,
}: {
  prevUrl: string;
  thisUrl?: string;
  label: string;
  text: string;
  /** S7: 접힌 한 줄로 시작하고 누르면 두 사진을 크게 나란히 펼친다 (02-ux.md S7 배치) */
  collapsible?: boolean;
  prevCaption?: string;
  thisCaption?: string;
}) {
  const [broken, setBroken] = useState(false); // 이전 사진이 지워졌거나 못 불러오면 카드 전체를 숨긴다
  const [open, setOpen] = useState(false);
  if (broken) return null;
  if (collapsible) {
    return (
      <View style={styles.fold}>
        <Pressable
          onPress={() => setOpen((v) => !v)}
          accessibilityRole="button"
          accessibilityState={{ expanded: open }}
          accessibilityLabel={`${label}, ${open ? '접기' : '펼쳐서 사진 나란히 보기'}`}
          style={styles.foldHead}
        >
          <Text style={styles.foldLabel}>{label}</Text>
          <View style={{ transform: [{ rotate: open ? '-90deg' : '90deg' }] }}>
            <Chevron size={16} />
          </View>
        </Pressable>
        {open && (
          <View style={styles.foldBody}>
            <View style={styles.foldPhotos}>
              <View style={styles.foldCol}>
                <Image source={{ uri: prevUrl }} style={styles.foldPhoto} onError={() => setBroken(true)} accessibilityIgnoresInvertColors />
                {!!prevCaption && <Text style={styles.foldCaption}>{prevCaption}</Text>}
              </View>
              <View style={styles.foldCol}>
                {thisUrl ? <Image source={{ uri: thisUrl }} style={styles.foldPhoto} accessibilityIgnoresInvertColors /> : <View style={styles.foldPhoto} />}
                {!!thisCaption && <Text style={styles.foldCaption}>{thisCaption}</Text>}
              </View>
            </View>
            <Text style={styles.foldText}>{text}</Text>
          </View>
        )}
      </View>
    );
  }
  return (
    <View style={styles.compare}>
      <View style={styles.compareThumbs}>
        <Image source={{ uri: prevUrl }} style={styles.thumb} onError={() => setBroken(true)} accessibilityIgnoresInvertColors />
        <Text style={styles.arrow}>→</Text>
        {thisUrl ? <Image source={{ uri: thisUrl }} style={styles.thumb} accessibilityIgnoresInvertColors /> : <View style={styles.thumb} />}
      </View>
      <View style={styles.compareTexts}>
        <Text style={styles.compareLabel}>{label}</Text>
        <Text style={styles.compareText}>{text}</Text>
      </View>
    </View>
  );
}

/** 살펴볼 점 (care_note가 있을 때만). 겁주지 않게 경고 색·아이콘은 쓰지 않는다 (02-ux.md). */
export function CareCard({ text }: { text: string }) {
  return (
    <View style={styles.care}>
      <Text style={styles.careLine}>
        <Text style={{ color: colors.sunText }}>살펴볼 점  </Text>
        {text}
      </Text>
      <Text style={styles.careSub}>물통 물 높이와 조명이 켜져 있는지 한번 확인해 보세요.</Text>
    </View>
  );
}

/** 보조 버튼 두 개를 나란히 둘 때 쓰는 버튼. 공통 버튼은 좌우 여백이 18이라 좁은 칸에서 글자가 접힌다. */
export function ActionButton({ label, onPress, disabled }: { label: string; onPress: () => void; disabled?: boolean }) {
  return (
    <Pressable
      onPress={onPress}
      disabled={disabled}
      accessibilityRole="button"
      accessibilityState={{ disabled: !!disabled }}
      style={[styles.action, disabled && styles.actionOff]}
    >
      <Text style={[styles.actionText, disabled && { color: colors.textSub }]}>
        {label}
      </Text>
    </Pressable>
  );
}

/** 아래에서 올라오는 시트. 바깥을 누르면 닫힌다. */
export function BottomSheet({ visible, onClose, children, dim = 0.44, bottom = 26 }: { visible: boolean; onClose: () => void; children: React.ReactNode; dim?: number; bottom?: number }) {
  return (
    <Modal visible={visible} transparent animationType="fade" onRequestClose={onClose} statusBarTranslucent>
      <Pressable style={[styles.dim, { backgroundColor: `rgba(20,31,26,${dim})` }]} onPress={onClose} accessibilityLabel="닫기">
        <Pressable style={[styles.sheet, { paddingBottom: bottom }]} onPress={() => {}}>
          <View style={styles.handleBox}>
            <View style={styles.handle} />
          </View>
          {/* 좁은 화면에서 후보가 많아도 시트가 화면 밖으로 넘치지 않게 높이를 제한하고 안에서 스크롤한다 */}
          <ScrollView style={{ flexShrink: 1 }} contentContainerStyle={{ gap: 8 }} showsVerticalScrollIndicator={false}>
            {children}
          </ScrollView>
        </Pressable>
      </Pressable>
    </Modal>
  );
}

export function SheetTitle({ title, onClose }: { title: string; onClose?: () => void }) {
  return (
    <View style={styles.sheetTitleRow}>
      <Text style={styles.sheetTitle} accessibilityRole="header">
        {title}
      </Text>
      {onClose && (
        <Pressable onPress={onClose} accessibilityRole="button" accessibilityLabel="닫기" style={styles.sheetClose}>
          <Icon name="close-sm" size={24} />
        </Pressable>
      )}
    </View>
  );
}

const row: ViewStyle = { flexDirection: 'row', alignItems: 'center' };
const styles = StyleSheet.create({
  strip: { gap: 10 },
  photo: { borderRadius: 12, backgroundColor: colors.surface, overflow: 'hidden' },
  photoCover: { borderWidth: 2, borderColor: colors.green700 },
  badge: { position: 'absolute', left: 8, bottom: 7, borderRadius: 6, backgroundColor: 'rgba(15,20,18,0.82)', paddingHorizontal: 7, paddingVertical: 4 },
  badgeText: { fontFamily: fonts.semibold, fontSize: 11, lineHeight: 16, color: colors.raised },
  banner: { borderRadius: 12, backgroundColor: colors.sunBg, paddingHorizontal: 12, paddingVertical: 9 },
  bannerText: { fontFamily: fonts.medium, fontSize: 13, lineHeight: 19, color: colors.sunText },

  steps: { paddingTop: 4, gap: 4 },
  stepRow: { ...row, minHeight: 34, gap: 8 },
  doneMark: { width: 20, height: 20, borderRadius: 10, backgroundColor: colors.primarySoft, alignItems: 'center', justifyContent: 'center' },
  stepLabel: { flex: 1, fontFamily: fonts.regular, fontSize: 14, lineHeight: 20, color: colors.text },
  stepLabelRun: { fontFamily: fonts.semibold, color: colors.green700 },
  stepState: { fontFamily: fonts.medium, fontSize: 12, lineHeight: 16, color: colors.textSub },

  compare: { ...row, minHeight: 60, gap: 10, padding: 8, borderRadius: 12, backgroundColor: colors.primarySoft },
  compareThumbs: { ...row, gap: 4 },
  thumb: { width: 44, height: 44, borderRadius: 8, backgroundColor: colors.surface },
  arrow: { fontFamily: fonts.regular, fontSize: 12, color: colors.textSub },
  compareTexts: { flex: 1, gap: 2 },
  compareLabel: { fontFamily: fonts.regular, fontSize: 12, color: colors.textSub },
  compareText: { fontFamily: fonts.semibold, fontSize: 14, color: colors.text },
  fold: { borderRadius: 12, borderWidth: 1, borderColor: colors.line, overflow: 'hidden' },
  foldHead: { ...row, minHeight: 48, paddingHorizontal: 14, justifyContent: 'space-between' },
  foldLabel: { fontFamily: fonts.semibold, fontSize: 14, lineHeight: 20, color: colors.text },
  foldBody: { paddingHorizontal: 12, paddingBottom: 12, gap: 8 },
  foldPhotos: { flexDirection: 'row', gap: 8 },
  foldCol: { flex: 1, gap: 4 },
  foldPhoto: { width: '100%', aspectRatio: 4 / 3, borderRadius: 8, backgroundColor: colors.surface },
  foldCaption: { fontFamily: fonts.medium, fontSize: 12, lineHeight: 17, color: colors.textSub, textAlign: 'center' },
  foldText: { fontFamily: fonts.regular, fontSize: 13, lineHeight: 19, color: colors.textSub },

  care: { borderRadius: 12, backgroundColor: colors.sunBg, paddingHorizontal: 12, paddingVertical: 8, gap: 2 },
  careLine: { fontFamily: fonts.semibold, fontSize: 13, color: colors.text },
  careSub: { fontFamily: fonts.regular, fontSize: 12, color: colors.textSub },

  action: { flex: 1, minHeight: 52, paddingVertical: 8, borderRadius: 14, borderWidth: 1, borderColor: colors.gray500, backgroundColor: colors.raised, paddingHorizontal: 12, alignItems: 'center', justifyContent: 'center' },
  actionOff: { borderWidth: 0, backgroundColor: colors.surface },
  actionText: { textAlign: 'center', fontFamily: fonts.semibold, fontSize: 16, lineHeight: 22, color: colors.text },

  dim: { flex: 1, justifyContent: 'flex-end' },
  sheet: { maxHeight: '90%', backgroundColor: colors.raised, borderTopLeftRadius: 24, borderTopRightRadius: 24, paddingTop: 12, paddingHorizontal: 24, gap: 8 },
  handleBox: { height: 14, alignItems: 'center', justifyContent: 'center' },
  handle: { width: 30, height: 3, borderRadius: 1.5, backgroundColor: colors.line },
  sheetTitleRow: { ...row, minHeight: 49, justifyContent: 'space-between' },
  sheetTitle: { flex: 1, fontFamily: fonts.bold, fontSize: 23, lineHeight: 33, color: colors.text },
  sheetClose: { width: 44, height: 44, alignItems: 'center', justifyContent: 'center' },
});
